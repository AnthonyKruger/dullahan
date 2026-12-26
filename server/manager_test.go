package main

import (
	"strings"
	"testing"
	"time"
)

func TestPackageInput(t *testing.T) {
	for _, name := range []string{"-o", "--allow-unauthenticated", "curl-", "/tmp/setup.deb", "pkg;reboot", "a b", "a*", "apt=2"} {
		if _, err := packageCommand(request{Action: "install", Name: name}); err == nil {
			t.Fatal(name)
		}
	}
	for _, name := range []string{"busybox-static", "libstdc++6", "python3.13", "curl"} {
		args, err := packageCommand(request{Action: "plan-install", Name: name})
		if err != nil || !strings.Contains(strings.Join(args, " "), " -s install "+name) {
			t.Fatal(args, err)
		}
	}
}
func TestRejectUnexpectedRequests(t *testing.T) {
	for _, body := range []string{`{"action":"dashboard","shell":"id"}`, `{}{}`, "null", strings.Repeat(" ", 65536) + `{"action":"logs"}`} {
		if _, err := decodeAction([]byte(body)); err == nil {
			t.Fatal("invalid request accepted")
		}
	}
}

func TestRollingLog(t *testing.T) {
	l := rolling{path: t.TempDir() + "/sample"}
	defer l.close()
	for n := 0; n < 4; n++ {
		if _, err := l.Write(make([]byte, 1024*1024)); err != nil {
			t.Fatal(err)
		}
	}
	if l.size != 1024*1024 {
		t.Fatal("rotation failed")
	}
}

func TestTimedCommandStopsSlowHelper(t *testing.T) {
	start := time.Now()
	if _, err := timedCommand(100*time.Millisecond, "sleep", "6"); err == nil || time.Since(start) > 3*time.Second {
		t.Fatalf("slow helper not stopped: %v", err)
	}
	if out, err := readCommand("printf", "done"); err != nil || out != "done" {
		t.Fatalf("subsequent read failed: %s %v", out, err)
	}
}
