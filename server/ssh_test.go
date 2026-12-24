package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"strings"
	"testing"
	"time"

	"golang.org/x/crypto/ssh"
)

func TestAdminSSH(t *testing.T) {
	dir := t.TempDir() + "/"
	for _, name := range []string{"head", "admin", "host", "other"} {
		if err := exec.Command("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", dir+name).Run(); err != nil {
			t.Fatal(err)
		}
	}
	cfg, err := sshConfig(dir)
	if err != nil {
		t.Fatal(err)
	}
	l, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	m := manager{}
	go m.serveSSH(l, cfg)
	run := func(key, user, pin, subsystem, body string, ok bool) []byte {
		t.Helper()
		pub, err := os.ReadFile(dir + pin + ".pub")
		if err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(dir+"known_hosts", append([]byte("dullahan-server "), pub...), 0600); err != nil {
			t.Fatal(err)
		}
		cmd := exec.Command("ssh", "-F", "/dev/null", "-o", "IdentityAgent=none", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes", "-o", "HostKeyAlias=dullahan-server", "-o", "GlobalKnownHostsFile=/dev/null", "-o", "UserKnownHostsFile="+dir+"known_hosts", "-i", dir+key, "-p", strings.Split(l.Addr().String(), ":")[1], "-T", "-s", user+"@127.0.0.1", subsystem)
		cmd.Stdin = bytes.NewBufferString(body)
		out, err := cmd.Output()
		if (err == nil) != ok {
			if exit, ok := err.(*exec.ExitError); ok {
				t.Logf("OpenSSH: %s", exit.Stderr)
			}
			t.Fatalf("expected ok=%v, got %v: %s", ok, err, out)
		}
		return out
	}
	const body = "{\"action\":\"services\"}"
	if !json.Valid(run("admin", "admin", "host", "dullahan-admin", body, true)) {
		t.Fatal("missing JSON response")
	}
	// A client that has consumed the result must still be able to
	// finish its disconnect, but cannot open another session.
	t.Run("disconnect after result", func(t *testing.T) {
		key := func(name string) ssh.Signer {
			data, err := os.ReadFile(dir + name)
			if err != nil {
				t.Fatal(err)
			}
			signer, err := ssh.ParsePrivateKey(data)
			if err != nil {
				t.Fatal(err)
			}
			return signer
		}
		raw, err := net.DialTimeout("tcp", l.Addr().String(), 3*time.Second)
		if err != nil {
			t.Fatal(err)
		}
		defer raw.Close()
		raw.SetDeadline(time.Now().Add(5 * time.Second))
		conn, channels, requests, err := ssh.NewClientConn(raw, l.Addr().String(), &ssh.ClientConfig{
			User: "admin", Auth: []ssh.AuthMethod{ssh.PublicKeys(key("admin"))},
			HostKeyCallback: ssh.FixedHostKey(key("host").PublicKey()),
		})
		if err != nil {
			t.Fatal(err)
		}
		client := ssh.NewClient(conn, channels, requests)
		defer client.Close()
		ch, rs, err := client.OpenChannel("session", nil)
		if err != nil {
			t.Fatal(err)
		}
		if ok, err := ch.SendRequest("subsystem", true, ssh.Marshal(struct{ Name string }{"dullahan-admin"})); err != nil || !ok {
			t.Fatalf("subsystem: %v", err)
		}
		if _, err = io.WriteString(ch, body); err != nil {
			t.Fatal(err)
		}
		if err = ch.CloseWrite(); err != nil {
			t.Fatal(err)
		}
		out, err := io.ReadAll(ch)
		if err != nil || !json.Valid(out) {
			t.Fatalf("reply %q: %v", out, err)
		}
		status := false
		for req := range rs {
			if req.Type == "exit-status" && bytes.Equal(req.Payload, []byte{0, 0, 0, 0}) {
				status = true
			}
		}
		if !status {
			t.Fatal("missing successful exit status")
		}
		_, _, err = client.OpenChannel("session", nil)
		var rejected *ssh.OpenChannelError
		if !errors.As(err, &rejected) || rejected.Reason != ssh.Prohibited {
			t.Fatalf("second session: %v", err)
		}
	})
	run("head", "admin", "host", "dullahan-update", body, false)
	run("head", "steward", "host", "dullahan-update", body, false)
	run("admin", "admin", "other", "dullahan-admin", body, false)
	run("head", "admin", "host", "dullahan-admin", body, false)
	run("admin", "steward", "host", "sftp", body, false)
	run("other", "admin", "host", "dullahan-admin", body, false)
	run("admin", "admin", "host", "sftp", body, false)
	run("admin", "admin", "host", "dullahan-admin", body+body, false)
	pub, _ := os.ReadFile(dir + "head.pub")
	if err = os.WriteFile(dir+"admin.pub", pub, 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = sshConfig(dir); err == nil {
		t.Fatal("shared key accepted")
	}
}
