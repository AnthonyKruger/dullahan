package main

import (
	"embed"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"os"
	"regexp"
	"strings"
	"time"

	"golang.org/x/net/netutil"
)

//go:embed web/index.html web/console.css web/console.js web/theme.js web/*.woff2 web/OFL.txt web/licenses.txt
var site embed.FS

var serverName = regexp.MustCompile("^[a-z]([a-z0-9-]{0,30}[a-z0-9])?$")

type webConfig struct {
	Server, Interface string
	HTTP              bool
	Owner             [32]byte
}

type webConsole struct {
	server, host string
	stats        dashboard
}

func (c *webConsole) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	h := w.Header()
	h.Set("Cache-Control", "no-store")
	h.Set("X-Content-Type-Options", "nosniff")
	h.Set("Referrer-Policy", "no-referrer")
	h.Set("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
	h.Set("Cross-Origin-Resource-Policy", "same-origin")
	h.Set("X-Frame-Options", "DENY")
	h.Set("Permissions-Policy", "camera=(), microphone=(), geolocation=(), usb=()")
	h.Set("Cross-Origin-Opener-Policy", "same-origin")
	host := c.host
	if a, ok := r.Context().Value(http.LocalAddrContextKey).(*net.TCPAddr); ok && a.Port == 80 {
		host = a.IP.String()
	}
	if r.Host != host && r.Host != host+":80" || r.URL.RawQuery != "" ||
		(r.Header.Get("Origin") != "" && r.Header.Get("Origin") != "http://"+r.Host) {
		w.WriteHeader(http.StatusForbidden)
		return
	}
	if r.Method != http.MethodGet {
		h.Set("Allow", "GET")
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}
	if r.ContentLength != 0 || len(r.TransferEncoding) != 0 || r.URL.RawPath != "" || r.URL.ForceQuery {
		w.WriteHeader(http.StatusBadRequest)
		return
	}
	if r.Header.Get("Sec-Fetch-Site") == "cross-site" && r.URL.Path == "/api/overview" {
		w.WriteHeader(http.StatusForbidden)
		return
	}
	path := r.URL.Path
	mime := map[string]string{"/": "text/html; charset=utf-8", "/console.js": "text/javascript", "/theme.js": "text/javascript", "/console.css": "text/css",
		"/Zen-Medium.woff2": "font/woff2", "/Zen-Bold.woff2": "font/woff2", "/OFL.txt": "text/plain; charset=utf-8",
		"/licenses.txt": "text/plain; charset=utf-8"}[path]
	if mime != "" {
		if path == "/" {
			path = "/index.html"
		}
		data, err := site.ReadFile("web" + path)
		if err != nil || len(data) == 0 {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		if mime == "font/woff2" {
			h.Set("Cache-Control", "private, max-age=86400")
		}
		h.Set("Content-Type", mime)
		w.Write(data)
		return
	}
	if path != "/api/overview" {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	h.Set("Content-Type", "application/json")
	c.stats.respond(w, c.server)
}

// This process runs with a private unprivileged UID, a pre-bound listener
// and read-only input from the manager. It cannot dispatch manager actions.
func serveConsole() error {
	if os.Geteuid() == 0 || !strings.Contains(readText("/proc/self/status"), "NoNewPrivs:\t1\n") {
		return errors.New("refusing privileged console")
	}
	groups, err := os.Getgroups()
	if err != nil || len(groups) > 0 {
		return errors.New("unexpected console groups")
	}
	var cfg webConfig
	dec := json.NewDecoder(os.Stdin)
	if err := dec.Decode(&cfg); err != nil {
		return err
	}
	if !cfg.HTTP || !serverName.MatchString(cfg.Server) {
		return errors.New("invalid dashboard configuration")
	}
	fd := os.NewFile(3, "http")
	listener, err := net.FileListener(fd)
	fd.Close()
	if err != nil {
		return err
	}
	c := &webConsole{server: cfg.Server, host: listener.Addr().(*net.TCPAddr).IP.String()}
	c.stats.Interface = cfg.Interface
	srv := http.Server{Handler: c, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 20 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 4096}
	if _, err := os.Stdout.Write([]byte{1}); err != nil {
		return err
	}
	go func() {
		defer srv.Close()
		var prev counters
		for {
			var rows webSample
			if dec.Decode(&rows) != nil {
				return
			}
			c.stats.collect(&prev, rows)
		}
	}()
	return srv.Serve(netutil.LimitListener(listener, 32))
}
