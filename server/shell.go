package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"os/user"
	"strconv"
	"syscall"
	"time"

	"github.com/creack/pty"
	"golang.org/x/crypto/ssh"
)

// Keep listeners on the selected interface when DHCP changes its address.
// The boot gate holds traffic during outages and subnet changes.
func listenLAN(iface string, port int) (net.Listener, error) {
	lc := net.ListenConfig{Control: func(_, _ string, raw syscall.RawConn) error {
		var setErr error
		if err := raw.Control(func(fd uintptr) {
			setErr = syscall.SetsockoptString(int(fd), syscall.SOL_SOCKET, syscall.SO_BINDTODEVICE, iface)
		}); err != nil {
			return err
		}
		return setErr
	}}
	return lc.Listen(context.Background(), "tcp4", ":"+strconv.Itoa(port))
}

func sshConfig(dir string) (*ssh.ServerConfig, error) {
	roles := map[string]ssh.PublicKey{}
	for role, file := range map[string]string{"steward": "head.pub", "admin": "admin.pub"} {
		data, err := os.ReadFile(dir + file)
		if err != nil {
			return nil, err
		}
		key, _, options, rest, err := ssh.ParseAuthorizedKey(data)
		if err != nil || len(options) != 0 || len(bytes.TrimSpace(rest)) != 0 || key.Type() != ssh.KeyAlgoED25519 {
			return nil, errors.New("invalid SSH identity")
		}
		roles[role] = key
	}
	if bytes.Equal(roles["admin"].Marshal(), roles["steward"].Marshal()) {
		return nil, errors.New("separate SSH keys required")
	}
	private, err := os.ReadFile(dir + "host")
	if err != nil {
		return nil, err
	}
	signer, err := ssh.ParsePrivateKey(private)
	if err != nil {
		return nil, err
	}
	cfg := &ssh.ServerConfig{MaxAuthTries: 3, PublicKeyCallback: func(c ssh.ConnMetadata, k ssh.PublicKey) (*ssh.Permissions, error) {
		role := c.User()
		expected := roles[role]
		if role == "debian" && os.Getenv("DULLAHAN_SYSTEMD") == "1" {
			expected = roles["admin"]
		}
		if expected == nil || !bytes.Equal(k.Marshal(), expected.Marshal()) {
			return nil, errors.New("unknown key")
		}
		return &ssh.Permissions{Extensions: map[string]string{"role": c.User()}}, nil
	}}
	cfg.AddHostKey(signer)
	return cfg, nil
}

// Each connection admits one session and one bounded JSON request. No
// shell, environment, forwarding or arbitrary exec on the admin identity.
func (m *manager) adminSession(conn net.Conn, ch ssh.Channel, rs <-chan *ssh.Request) {
	defer ch.Close()
	for req := range rs {
		var sub struct{ Name string }
		if req.Type != "subsystem" || ssh.Unmarshal(req.Payload, &sub) != nil || (sub.Name != "dullahan-admin" && sub.Name != "dullahan-update") {
			req.Reply(false, nil)
			continue
		}
		if req.Reply(true, nil) != nil {
			return
		}
		go ssh.DiscardRequests(rs)
		var result reply
		if sub.Name == "dullahan-update" {
			conn.SetDeadline(time.Now().Add(2 * time.Minute))
			if err := m.receiveUpdate(ch); err != nil {
				result.Error = err.Error()
			} else {
				result.Output = "staged"
			}
		} else {
			data, err := io.ReadAll(io.LimitReader(ch, 65537))
			if err != nil {
				return
			}
			r, err := decodeAction(data)
			if err != nil {
				return
			}
			conn.SetDeadline(time.Time{})
			result = m.dispatch(r)
		}
		conn.SetDeadline(time.Now().Add(15 * time.Second))
		if json.NewEncoder(ch).Encode(result) != nil {
			return
		}
		ch.SendRequest("exit-status", false, ssh.Marshal(struct{ Code uint32 }{0}))
		ch.CloseWrite()
		return
	}
}

func (m *manager) serveSSH(listener net.Listener, cfg *ssh.ServerConfig) error {
	slots := make(chan struct{}, 16)
	shells := make(chan struct{}, 4)
	for {
		conn, err := listener.Accept()
		if err != nil {
			return err
		}
		select {
		case slots <- struct{}{}:
		default:
			conn.Close()
			continue
		}
		go func() {
			defer func() { conn.Close(); <-slots }()
			conn.SetDeadline(time.Now().Add(15 * time.Second))
			c, channels, reqs, err := ssh.NewServerConn(conn, cfg)
			if err != nil {
				return
			}
			defer c.Close()
			go ssh.DiscardRequests(reqs)
			for channel := range channels {
				if channel.ChannelType() != "session" {
					channel.Reject(ssh.UnknownChannelType, "sessions only")
					continue
				}
				ch, requests, err := channel.Accept()
				if err != nil {
					return
				}
				if c.Permissions.Extensions["role"] == "admin" {
					m.adminSession(conn, ch, requests)
				} else {
					select {
					case shells <- struct{}{}:
						defer func() { <-shells }()
					default:
						return
					}
					conn.SetDeadline(time.Time{})
					session(ch, requests, c.Permissions.Extensions["role"] == "debian")
				}
				// OpenSSH sends its own channel close and transport disconnect
				// after reading the result. Closing TCP first can turn a successful
				// action into exit 255. Drain the mux without accepting more work.
				if conn.SetDeadline(time.Now().Add(5*time.Second)) != nil {
					return
				}
				// An early session error may leave requests queued and the
				// mux blocked even after the socket deadline expires.
				go ssh.DiscardRequests(requests)
				timer := time.NewTimer(5 * time.Second)
				defer timer.Stop()
				for {
					select {
					case <-timer.C:
						return
					case extra, ok := <-channels:
						if !ok || extra.Reject(ssh.Prohibited, "session complete") != nil {
							return
						}
					}
				}
			}
		}()
	}
}
func session(ch ssh.Channel, rs <-chan *ssh.Request, admin bool) {
	defer ch.Close()
	name, home := "steward", "/home/steward"
	var cred *syscall.Credential
	if admin {
		name, home = "root", "/root"
		cred = &syscall.Credential{}
	} else {
		var err error
		cred, err = credential(name)
		if err != nil {
			return
		}
	}
	hasPTY := false
	size := &pty.Winsize{Rows: 24, Cols: 80}
	for r := range rs {
		var cmd *exec.Cmd
		switch r.Type {
		case "pty-req":
			var p struct {
				Term             string
				Cols, Rows, W, H uint32
				Modes            string
			}
			ok := ssh.Unmarshal(r.Payload, &p) == nil
			if ok {
				hasPTY = true
				size.Rows = uint16(p.Rows)
				size.Cols = uint16(p.Cols)
			}
			r.Reply(ok, nil)
			continue
		case "shell":
			if admin && !hasPTY {
				r.Reply(false, nil)
				continue
			}
			cmd = exec.Command("/bin/bash", "-l")
		case "subsystem":
			var s struct{ Name string }
			if admin || ssh.Unmarshal(r.Payload, &s) != nil || s.Name != "sftp" {
				r.Reply(false, nil)
				continue
			}
			cmd = exec.Command("/usr/lib/openssh/sftp-server", "-u", "077")
		default:
			r.Reply(false, nil)
			continue
		}
		cmd.Dir = home
		cmd.Env = []string{"HOME=" + home, "USER=" + name, "LOGNAME=" + name, "TERM=xterm-256color", "PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C.UTF-8"}
		cmd.SysProcAttr = &syscall.SysProcAttr{Credential: cred, Pdeathsig: syscall.SIGKILL}
		if r.Type == "shell" {
			tty, err := pty.StartWithSize(cmd, size)
			if err != nil {
				r.Reply(false, nil)
				return
			}
			defer tty.Close()
			r.Reply(true, nil)
			go func() {
				for req := range rs {
					var win struct{ Cols, Rows, W, H uint32 }
					if req.Type == "window-change" && ssh.Unmarshal(req.Payload, &win) == nil {
						pty.Setsize(tty, &pty.Winsize{Rows: uint16(win.Rows), Cols: uint16(win.Cols)})
					}
				}
				cmd.Process.Signal(syscall.SIGHUP)
			}()
			go io.Copy(tty, ch)
			io.Copy(ch, tty)
		} else {
			cmd.Stdin = ch
			cmd.Stdout = ch
			cmd.Stderr = ch.Stderr()
			if cmd.Start() != nil {
				r.Reply(false, nil)
				return
			}
			r.Reply(true, nil)
			go ssh.DiscardRequests(rs)
		}
		code := uint32(0)
		if cmd.Wait() != nil {
			code = 1
		}
		ch.SendRequest("exit-status", false, ssh.Marshal(struct{ Code uint32 }{code}))
		return
	}
}

func credential(name string) (*syscall.Credential, error) {
	u, err := user.Lookup(name)
	if err != nil {
		return nil, err
	}
	uid, e1 := strconv.ParseUint(u.Uid, 10, 32)
	gid, e2 := strconv.ParseUint(u.Gid, 10, 32)
	if e1 != nil || e2 != nil || uid < 1000 || gid < 1000 || uid >= 21000 || gid >= 21000 {
		return nil, errors.New("use a dedicated unprivileged user")
	}
	return &syscall.Credential{Uid: uint32(uid), Gid: uint32(gid)}, nil
}
