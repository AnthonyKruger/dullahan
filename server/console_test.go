package main

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
)

func TestWebBoundary(t *testing.T) {
	const origin = "http://192.168.1.4"
	c := webConsole{server: "atlas", host: "192.168.1.4"}
	c.stats.collect(&counters{}, webSample{})
	call := func(method, path, from, body string, code int) string {
		t.Helper()
		req := httptest.NewRequest(method, origin+path, strings.NewReader(body))
		req.Header.Set("Origin", from)
		req.Header.Set("Content-Type", "application/json")
		if path == "/foreign-host" {
			req.Host = "atlas.local"
			req.URL.Path = "/api/overview"
		}
		w := httptest.NewRecorder()
		c.ServeHTTP(w, req)
		cache := "no-store"
		if strings.HasSuffix(path, ".woff2") {
			cache = "private, max-age=86400"
		}
		if w.Code != code || w.Header().Get("Cache-Control") != cache {
			t.Fatalf("%s %s: %d wanted %d", method, path, w.Code, code)
		}
		return w.Body.String()
	}
	for _, asset := range []string{"/", "/console.js", "/theme.js", "/console.css", "/Zen-Medium.woff2", "/Zen-Bold.woff2", "/OFL.txt"} {
		if len(call("GET", asset, "", "", 200)) < 100 {
			t.Fatal("missing asset", asset)
		}
	}
	notices := call("GET", "/licenses.txt", "", "", 200)
	for _, text := range []string{"GNU GENERAL PUBLIC LICENSE", "The Go Authors", "Keith Rarick", "SIL OPEN FONT LICENSE"} {
		if !strings.Contains(notices, text) {
			t.Errorf("missing notice %q", text)
		}
	}
	call("GET", "/api/overview", "", "unexpected", 400)
	call("GET", "/api/overview?", "", "", 400)
	call("GET", "/api/%6fverview", "", "", 400)
	req := httptest.NewRequest("GET", origin+"/api/overview", nil)
	req.Header.Set("Sec-Fetch-Site", "cross-site")
	w := httptest.NewRecorder()
	c.ServeHTTP(w, req)
	if w.Code != 403 || w.Header().Get("X-Frame-Options") != "DENY" || w.Header().Get("Permissions-Policy") == "" {
		t.Fatal("dashboard boundary")
	}
	call("GET", "/foreign-host", "", "", 403)
	call("GET", "/api/overview?foo", "", "", 403)
	call("GET", "/api/overview", "http://other", "", 403)
	call("GET", "/api/overview", origin, "", 200)
	for _, path := range []string{"/admin/v1/action", "/api/login", "/api/logout", "/console.json", "/../head.crt"} {
		call("GET", path, "", "", 404)
		call("POST", path, origin, "{}", 405)
	}
	for _, method := range []string{"POST", "PATCH", "PUT", "DELETE", "OPTIONS"} {
		call(method, "/api/overview", origin, "{}", 405)
	}
	out := call("GET", "/api/overview", "", "", 200)
	if !strings.Contains(out, "atlas") || strings.Contains(out, "User") || strings.Contains(out, "Owner") {
		t.Fatal("unexpected overview", out)
	}
	c.stats = dashboard{}
	call("GET", "/api/overview", "", "", 503)
}

func TestLegacyDashboardStaysClosed(t *testing.T) {
	for _, data := range []string{`{"Pending":true}`, `{"Server":"atlas","Key":"old","User":"owner","Certificate":"legacy"}`} {
		var cfg webConfig
		if json.Unmarshal([]byte(data), &cfg) != nil || cfg.HTTP {
			t.Fatal("unexpected LAN access")
		}
	}
}

func TestWebPower(t *testing.T) {
	const text = "now=300 usb=0 disabled=1\nt=299 estimated_percent=87.29\nestimated_percent=87.29 runtime_min=1401\nuptime_s=297\nmtktsbattery mC=28000\n"
	p := readPower(text, 302)
	if *p.Charge != 87.29 || *p.Minutes != 1401 || *p.Temperature != 28 || p.Source != "On battery" {
		t.Fatal(p)
	}
	if readPower(text, 313) != (power{}) {
		t.Fatal("stale readings")
	}
	for _, bad := range []string{strings.Replace(text, "usb=0", "usb=1", 1), strings.Replace(text, "87.29", "80.00", 1), strings.Replace(text, "t=299", "t=314", 1), strings.ReplaceAll(text, "87.29", "NaN")} {
		if readPower(bad, 302).Minutes != nil {
			t.Fatal("misleading estimate")
		}
	}
}

func TestWebChargingStates(t *testing.T) {
	for _, tc := range []struct{ disabled, source string }{
		{"0", "Charging enabled"}, {"1", "Charging paused"}, {"-1", "USB connected"},
	} {
		text := "now=300 usb=1 disabled=" + tc.disabled + "\nt=299 estimated_percent=88.77\nestimated_percent=88.77 runtime_min=1440\n"
		p := readPower(text, 301)
		if p.Source != tc.source || p.Minutes != nil || p.Charge == nil {
			t.Fatalf("USB %s: %+v", tc.disabled, p)
		}
	}
}

func TestApplicationPort(t *testing.T) {
	for _, value := range []string{"tcp/80", "udp/68", "tcp/2222", "udp/2223", "udp/42222", "tcp/0", "udp/65536", "tcp/+8080", "icmp/8080", "tcp/8080 -j ACCEPT"} {
		if _, _, err := applicationPort(value); err == nil {
			t.Fatalf("accepted %q", value)
		}
	}
	for _, protocol := range []string{"tcp", "udp"} {
		port, got, err := applicationPort(protocol + "/8080")
		if err != nil || port != 8080 || got != protocol {
			t.Fatal(port, got, err)
		}
	}
}

func TestFailedRestoreDoesNotOfferSetup(t *testing.T) {
	var m manager
	m.web.restoreFailed = true
	for _, action := range []string{"web-status", "web-enable"} {
		output, err := m.run(request{Action: action})
		if output != "" || err == nil || !strings.Contains(err.Error(), "web-disable") {
			t.Fatalf("failed restore accepted %s: %q %v", action, output, err)
		}
	}
}

func TestWebWorkerSeparateExecutable(t *testing.T) {
	dir := t.TempDir()
	manager, worker := dir+"/manager", dir+"/worker"
	if err := os.WriteFile(manager, []byte("binary"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := stageWebWorker(manager, worker, os.Getgid()); err != nil {
		t.Fatal(err)
	}
	before, err := os.Stat(manager)
	if err != nil {
		t.Fatal(err)
	}
	after, err := os.Stat(worker)
	if err != nil {
		t.Fatal(err)
	}
	if os.SameFile(before, after) || before.Mode().Perm() != 0700 || after.Mode().Perm() != 0510 {
		t.Fatalf("unexpected executable permissions: %v %v", before, after)
	}
	if data, err := os.ReadFile(worker); err != nil || string(data) != "binary" {
		t.Fatal("worker copy mismatch", err)
	}
	if err := stageWebWorker(manager, worker, os.Getgid()); !os.IsExist(err) {
		t.Fatal("replaced existing worker", err)
	}
}
