package main

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"os"
	"os/exec"
	"os/user"
	"strconv"
	"sync"
	"syscall"
	"time"
)

const webFile = state + "console.json"

type webHost struct {
	sync.Mutex
	process       *os.Process
	done          chan struct{}
	closing       bool
	restoreFailed bool
	guard         *net.TCPListener
}

func syncState() error {
	dir, err := os.Open(state)
	if err != nil {
		return err
	}
	defer dir.Close()
	return dir.Sync()
}

func ownerID() ([32]byte, error) {
	data, err := os.ReadFile(keys + "admin.pub")
	if err != nil {
		return [32]byte{}, err
	}
	return sha256.Sum256(data), nil
}

// Replace a small private state file only after flushing its contents.
func writeState(path string, data []byte) error {
	tmp, err := os.CreateTemp(state, ".pending-")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err = tmp.Write(data); err == nil {
		err = tmp.Sync()
	}
	if e := tmp.Close(); err == nil {
		err = e
	}
	if err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}

// Called exclusively on the pinned Head API. No web client can reach this.
func (m *manager) configureWeb(r request) (string, error) {
	h := &m.web
	h.Lock()
	defer h.Unlock()
	if h.closing {
		return "", errors.New("manager stopping")
	}
	if r.Action == "web-disable" {
		if err := os.Remove(webFile); err != nil && !os.IsNotExist(err) {
			return "", err
		}
		h.stop()
		if h.guard != nil {
			if err := m.firewall(80, "tcp", false); err != nil {
				return "", err
			}
			h.guard.Close()
			h.guard = nil
		}
		h.restoreFailed = false
		return "Dashboard disabled", syncState()
	}
	if h.restoreFailed || h.process == nil && h.guard != nil {
		return "", errors.New("dashboard offline, run web-disable before enabling again")
	}
	if r.Action == "web-status" {
		if h.process != nil {
			return "http-active", nil
		}
		return "disabled", nil
	}
	if h.process != nil {
		return "", errors.New("dashboard already enabled")
	}
	if !serverName.MatchString(r.Name) {
		return "", errors.New("invalid server name")
	}
	owner, err := ownerID()
	if err != nil {
		return "", err
	}
	cfg := webConfig{Server: r.Name, Owner: owner, HTTP: true}
	data, err := json.Marshal(cfg)
	if err != nil {
		return "", err
	}
	if err = m.launchWeb(cfg); err != nil {
		return "", err
	}
	if err = writeState(webFile, data); err != nil {
		h.stop()
		return "", err
	}
	return "Dashboard enabled", syncState()
}

func (m *manager) restoreWeb() error {
	m.web.Lock()
	defer m.web.Unlock()
	data, err := os.ReadFile(webFile)
	if os.IsNotExist(err) {
		return nil
	}
	var cfg webConfig
	if err == nil {
		err = json.Unmarshal(data, &cfg)
	}
	// Older HTTPS configurations and fresh USB install markers never
	// authorize an anonymous LAN listener.
	if err == nil && cfg.HTTP {
		owner, e := ownerID()
		if e != nil || owner != cfg.Owner || !serverName.MatchString(cfg.Server) {
			err = errors.New("dashboard owner or name changed, repeat setup")
		} else {
			err = m.launchWeb(cfg)
		}
	}
	m.web.restoreFailed = err != nil
	return err
}

func (h *webHost) stop() {
	if h.process != nil {
		h.process.Kill()
		<-h.done
		h.process = nil
	}
}

// Give the dashboard group execute access to a separate, root-owned copy.
// The live manager and its private directory keep their original modes.
func stageWebWorker(source, worker string, gid int) (err error) {
	src, err := os.Open(source)
	if err != nil {
		return err
	}
	defer src.Close()
	dst, err := os.OpenFile(worker, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer func() {
		if closeErr := dst.Close(); err == nil {
			err = closeErr
		}
		if err != nil {
			os.Remove(worker)
		}
	}()
	if _, err = io.Copy(dst, src); err != nil {
		return err
	}
	if err = dst.Chown(-1, gid); err != nil {
		return err
	}
	return dst.Chmod(0510)
}

func (m *manager) launchWeb(cfg webConfig) error {
	cfg.Interface = m.iface
	acct, err := user.Lookup("dullahan-web")
	if _, missing := err.(user.UnknownUserError); missing {
		if _, err = command("useradd", "--system", "--user-group", "--no-create-home", "--shell", "/usr/sbin/nologin", "dullahan-web"); err != nil {
			return errors.New("cannot create console account")
		}
		acct, err = user.Lookup("dullahan-web")
	}
	if err != nil {
		return err
	}
	uid, e1 := strconv.Atoi(acct.Uid)
	gid, e2 := strconv.Atoi(acct.Gid)
	if e1 != nil || e2 != nil || uid < 100 || uid >= 1000 || gid < 100 || gid >= 1000 {
		return errors.New("invalid console service account")
	}
	h := &m.web
	ln, err := listenLAN(m.iface, 80)
	if err != nil {
		return err
	}
	listener := ln.(*net.TCPListener)
	keep := false
	defer func() {
		if !keep {
			listener.Close()
		}
	}()
	fd, err := listener.File()
	if err != nil {
		return err
	}
	defer fd.Close()
	const worker = "/run/dullahan-web"
	// Clear a stale copy left by an interrupted launch.
	if err = os.Remove(worker); err != nil && !os.IsNotExist(err) {
		return err
	}
	if err = stageWebWorker("/proc/self/exe", worker, int(gid)); err != nil {
		return err
	}
	defer os.Remove(worker)
	cmd := exec.Command(worker, "--web")
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true, Pdeathsig: syscall.SIGKILL, Credential: &syscall.Credential{Uid: uint32(uid), Gid: uint32(gid)}}
	cmd.ExtraFiles = []*os.File{fd}
	cmd.Dir = "/"
	cmd.Env = []string{"HOME=/", "LANG=C.UTF-8"}
	pipe, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	ready, ack, err := os.Pipe()
	if err != nil {
		pipe.Close()
		return err
	}
	defer ready.Close()
	cmd.Stdout = ack
	if err = cmd.Start(); err != nil {
		ack.Close()
		pipe.Close()
		return err
	}
	ack.Close()
	os.Remove(worker) // exec has completed; the deferred removal retries on error.
	enc := json.NewEncoder(pipe)

	if err = enc.Encode(cfg); err == nil {
		ready.SetReadDeadline(time.Now().Add(10 * time.Second))
		var b [1]byte
		if _, readErr := ready.Read(b[:]); readErr != nil || b[0] != 1 {
			err = errors.New("console did not start")
		} else {
			err = m.firewall(80, "tcp", true)
		}
	}
	if err != nil {
		pipe.Close()
		cmd.Process.Kill()
		cmd.Wait()
		return err
	}
	keep = true
	h.guard = listener
	done := make(chan struct{})
	h.process = cmd.Process
	h.done = done
	go func() {
		cmd.Wait()
		if err := m.firewall(80, "tcp", false); err != nil {
			log.Printf("console firewall cleanup: %v", err)
		} else {
			listener.Close()
		}
		close(done)
		h.Lock()
		if h.process == cmd.Process {
			h.process = nil
			log.Print("console exited")
		}
		h.Unlock()
	}()
	go func() {
		defer pipe.Close()
		tick := time.NewTicker(5 * time.Second)
		defer tick.Stop()
		var counts *serviceCounts
		for {
			if units, err := systemServices(); err == nil {
				counts = &serviceCounts{Loaded: len(units)}
				for _, unit := range units {
					if unit.State == "running" {
						counts.Running++
					}
				}
			}
			var up float64
			fmt.Sscan(readText("/proc/uptime"), &up)
			if enc.Encode(webSample{counts, readPower(readText("/run/console/status"), int64(up))}) != nil {
				return
			}
			select {
			case <-done:
				return
			case <-tick.C:
			}
		}
	}()
	return nil
}
