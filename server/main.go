// Dullahan post-unlock server manager. Runs in the Debian mount and PID namespaces.
package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"os/exec"
	"os/signal"
	"regexp"
	"strings"
	"sync"
	"syscall"
	"time"
)

const state = "/var/lib/dullahan/"
const keys = "/run/dullahan/"

var account = regexp.MustCompile("^[a-z][a-z0-9_-]{0,30}$")
var pkg = regexp.MustCompile("^[a-z0-9][a-z0-9+.-]{0,120}[a-z0-9]$")
var term = regexp.MustCompile("^[a-z0-9][a-z0-9-]{0,60}$")

// Service accepts the null field sent by pre-v0.20 Heads.
type request struct {
	Action  string    `json:"action"`
	Name    string    `json:"name,omitempty"`
	Service *struct{} `json:"service,omitempty"`
}
type reply struct {
	CanRemember     bool         `json:"can_remember,omitempty"`
	RememberedPorts []string     `json:"remembered_ports,omitempty"`
	PortWarning     string       `json:"port_warning,omitempty"`
	DashboardActive bool         `json:"dashboard_active,omitempty"`
	Output          string       `json:"output,omitempty"`
	Error           string       `json:"error,omitempty"`
	Services        []unitStatus `json:"services,omitempty"`
}
type tail struct {
	sync.Mutex
	data []byte
}

func (b *tail) Write(p []byte) (int, error) {
	b.Lock()
	defer b.Unlock()
	b.data = append(b.data, p...)
	if len(b.data) > 128*1024 {
		b.data = b.data[len(b.data)-128*1024:]
	}
	return len(p), nil
}
func (b *tail) String() string { b.Lock(); defer b.Unlock(); return string(b.data) }

func command(args ...string) (string, error) {
	return timedCommand(20*time.Minute, args...)
}

func readCommand(args ...string) (string, error) {
	return timedCommand(8*time.Second, args...)
}

func timedCommand(timeout time.Duration, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, args[0], args[1:]...)
	// A stalled helper may have left output pipes open in a descendant.
	cmd.WaitDelay = time.Second
	cmd.Env = []string{"PATH=/usr/sbin:/usr/bin:/sbin:/bin", "HOME=/root", "LC_ALL=C.UTF-8", "DEBIAN_FRONTEND=noninteractive", "TERM=dumb"}
	var out tail
	cmd.Stdout = &out
	cmd.Stderr = &out
	err := cmd.Run()
	return out.String(), err
}

func packageCommand(r request) ([]string, error) {
	apt := []string{"apt-get", "-q", "-o", "Dpkg::Use-Pty=0", "-o", "DPkg::Lock::Timeout=30"}
	switch r.Action {
	case "installed":
		return []string{"dpkg-query", "-W", "-f=${binary:Package}\t${Version}\t${db:Status-Status}\\n"}, nil
	case "updates":
		return append(apt, "-s", "upgrade"), nil
	case "upgrade":
		return append(apt, "-y", "upgrade"), nil
	case "update", "clean":
		return append(apt, r.Action), nil
	case "repair":
		return append(apt, "-y", "--fix-broken", "install"), nil
	case "configure":
		return []string{"dpkg", "--configure", "-a"}, nil
	case "holds":
		return []string{"apt-mark", "showhold"}, nil
	case "repositories":
		return []string{"apt-cache", "policy"}, nil
	case "history":
		return []string{"tail", "-n", "300", "/var/log/apt/history.log"}, nil
	case "search":
		if term.MatchString(r.Name) {
			return []string{"apt-cache", "search", "--names-only", r.Name}, nil
		}
	}
	if pkg.MatchString(r.Name) {
		switch r.Action {
		case "show":
			return []string{"apt-cache", "show", r.Name}, nil
		case "hold", "unhold":
			return []string{"apt-mark", r.Action, r.Name}, nil
		case "install", "remove":
			return append(apt, "-y", r.Action, r.Name), nil
		case "plan-install", "plan-remove":
			return append(apt, "-s", strings.TrimPrefix(r.Action, "plan-"), r.Name), nil
		}
	}
	return nil, errors.New("unknown action or invalid package name")
}

type manager struct {
	web webHost

	jobs               sync.Mutex
	network            string
	iface              string
	portScope          string
	portRestoreWarning string
}

func (m *manager) run(r request) (string, error) {
	name := r.Name
	switch r.Action {
	case "update-status", "update-confirm":
		return updateAction(r)
	case "web-enable", "web-status", "web-disable":
		return m.configureWeb(r)
	case "dashboard":
		return snapshot(), nil
	case "processes":
		return readCommand("ps", "-eo", "pid,user,pcpu,rss,etime,comm", "--sort=-rss")
	case "storage":
		return readCommand("df", "-hT")
	case "network":
		return readCommand("ip", "-s", "address")
	case "sockets":
		return readCommand("ss", "-tunap")
	case "firewall":
		return readCommand("iptables-legacy", "-w", "5", "-L", "DULL_SERVICES", "-v", "-n")
	case "users":
		return readCommand("getent", "passwd")
	case "groups":
		return readCommand("getent", "group")
	case "logs":
		return readCommand("tail", "-n", "250", state+"audit")
	case "services":
		return "", nil
	}
	if !m.jobs.TryLock() {
		return "", errors.New("another administrative operation is running")
	}
	defer m.jobs.Unlock()
	switch r.Action {
	case "create-user", "create-group":
		if !account.MatchString(name) || name == "dullahan-web" {
			return "", errors.New("invalid account name")
		}
		if r.Action == "create-group" {
			return command("groupadd", name)
		}
		return command("useradd", "-m", "-s", "/bin/bash", name)
	case "firewall-open", "firewall-close", "firewall-remember":
		return m.changePort(r)
	}
	args, err := packageCommand(r)
	if err != nil {
		return "", err
	}
	return command(args...)
}
func snapshot() string {
	var out strings.Builder
	for _, file := range []string{"uptime", "loadavg", "stat", "meminfo", "net/dev", "version", "self/status", "cgroups", "swaps"} {
		raw, _ := os.ReadFile("/proc/" + file)
		fmt.Fprintf(&out, "\n[%s]\n", file)
		for _, line := range strings.Split(string(raw), "\n") {
			if file == "stat" && !strings.HasPrefix(line, "cpu ") {
				continue
			}
			if file == "self/status" && !strings.HasPrefix(line, "Cap") && !strings.HasPrefix(line, "Seccomp") {
				continue
			}
			if file == "meminfo" && !strings.HasPrefix(line, "Mem") && !strings.HasPrefix(line, "Swap") {
				continue
			}
			fmt.Fprintln(&out, line)
		}
	}
	var s syscall.Statfs_t
	if syscall.Statfs("/", &s) == nil {
		fmt.Fprintf(&out, "\n[disk]\n%d %d\n", s.Blocks*uint64(s.Bsize), s.Bavail*uint64(s.Bsize))
	}
	return out.String()
}
func decodeAction(data []byte) (request, error) {
	var r request
	dec := json.NewDecoder(bytes.NewReader(data))
	dec.DisallowUnknownFields()
	if len(data) > 65536 || dec.Decode(&r) != nil || r.Action == "" || dec.Decode(new(any)) != io.EOF {
		return request{}, errors.New("invalid admin request")
	}
	return r, nil
}

func (m *manager) dispatch(r request) reply {
	output, err := m.run(r)
	result := reply{Output: output}
	if r.Action == "firewall" && m.portScope != "" {
		rules, loadErr := loadPorts(portState)
		if loadErr != nil {
			result.PortWarning = loadErr.Error()
		} else {
			result.PortWarning = m.portRestoreWarning
			result.CanRemember = true
			result.RememberedPorts = rules[m.portScope]
		}
	}
	if r.Action == "services" || r.Action == "dashboard" {
		var listErr error
		result.Services, listErr = systemServices()
		if r.Action == "services" {
			err = listErr
		}
	}
	if r.Action == "dashboard" {
		m.web.Lock()
		result.DashboardActive = m.web.process != nil
		m.web.Unlock()
	}
	if err != nil {
		result.Error = err.Error()
	}
	if r.Action != "dashboard" {
		log.Printf("action=%q name=%q error=%q", r.Action, r.Name, result.Error)
	}
	return result
}

var managerVersion = "development"

func main() {
	if len(os.Args) == 2 && os.Args[1] == "--version" {
		fmt.Println(managerVersion)
		return
	}
	if len(os.Args) == 2 && os.Args[1] == "--web" {
		if serveConsole() != nil {
			os.Exit(1)
		}
		return
	}
	if len(os.Args) != 3 {
		log.Fatal("usage: manager INTERFACE HEAD_IPV4")
	}
	if os.Getenv("DULLAHAN_SYSTEMD") == "1" && os.Getenv("DULLAHAN_RELEASE") == "" {
		if err := selectManager(); err != nil {
			log.Fatal(err)
		}
	}
	iface, err := net.InterfaceByName(os.Args[1])
	if err != nil {
		log.Fatal(err)
	}
	head := net.ParseIP(os.Args[2]).To4()
	if head == nil || !head.IsPrivate() {
		log.Fatal("private Head IPv4 required")
	}
	addrs, err := iface.Addrs()
	if err != nil {
		log.Fatal(err)
	}
	m := &manager{iface: iface.Name}
	var bind string
	for _, a := range addrs {
		n, ok := a.(*net.IPNet)
		if ok && n.IP.To4() != nil && n.IP.IsPrivate() && n.Contains(head) && !n.IP.Equal(head) {
			bind = n.IP.String()
			m.network = (&net.IPNet{IP: n.IP.Mask(n.Mask), Mask: n.Mask}).String()
			break
		}
	}
	if bind == "" {
		log.Fatal("Head must be on directly connected LAN")
	}
	cfg, err := sshConfig(keys)
	if err != nil {
		log.Fatal(err)
	}
	listener, err := listenLAN(m.iface, 2223)
	if err != nil {
		log.Fatal(err)
	}
	audit := &rolling{path: state + "audit"}
	defer audit.close()
	log.SetOutput(audit)
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	m.portScope = m.wifiPortScope()
	if err := m.restorePorts(); err != nil {
		m.portRestoreWarning = "Some remembered ports could not be restored. Check Activity for details."
		log.Printf("restore remembered ports: %v", err)
	}
	if err := m.restoreWeb(); err != nil {
		log.Printf("console offline: %v", err)
	}
	go func() { <-ctx.Done(); listener.Close() }()
	fmt.Println("Manager ready on", bind+":2223")
	err = m.serveSSH(listener, cfg)
	m.web.Lock()
	m.web.closing = true
	m.web.stop()
	m.web.Unlock()
	if !errors.Is(err, net.ErrClosed) {
		log.Fatal(err)
	}
}
