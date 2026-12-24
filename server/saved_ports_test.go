package main

import (
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestLoadRememberedPorts(t *testing.T) {
	path := filepath.Join(t.TempDir(), "ports.json")
	rules, err := loadPorts(path)
	if err != nil || len(rules) != 0 {
		t.Fatal(rules, err)
	}
	write := func(data string) {
		t.Helper()
		if err := os.WriteFile(path, []byte(data), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write(`{"head/0123/10.0.2.0/24":["udp/8080","tcp/8080","udp/8080"]}`)
	rules, err = loadPorts(path)
	if err != nil || !slices.Equal(rules["head/0123/10.0.2.0/24"], []string{"tcp/8080", "udp/8080"}) {
		t.Fatal(rules, err)
	}
	for _, invalid := range []string{`{"broken":`, `null`, `{"wifi":["tcp/80"]}`, `{"wifi":["tcp/08080"]}`} {
		write(invalid)
		if rules, err := loadPorts(path); err == nil {
			t.Fatalf("accepted %q as %v", invalid, rules)
		}
	}
}
