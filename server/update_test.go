package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func TestRejectUpdateBeforeStaging(t *testing.T) {
	original := managerVersion
	defer func() { managerVersion = original }()
	managerVersion = "0.23-1"
	current := release{Version: managerVersion, Base: hash([]byte("base")), Enter: hash([]byte("enter"))}
	raw, _ := json.Marshal(current)
	t.Setenv("DULLAHAN_RELEASE", string(raw))
	candidate := release{Version: "0.23-2", Base: current.Base, Enter: current.Enter, Digest: hash([]byte("manager")), ID: hash([]byte("trial"))}
	m := &manager{}
	for name, change := range map[string]func(*release){
		"wrong payload":               func(r *release) { r.Digest = hash(nil) },
		"different launcher":          func(r *release) { r.Enter = hash(nil) },
		"different owner or baseline": func(r *release) { r.Base = hash(nil) },
		"invalid trial":               func(r *release) { r.ID = "../other" },
		"invalid version":             func(r *release) { r.Version = "--help" },
	} {
		t.Run(name, func(t *testing.T) {
			r := candidate
			change(&r)
			header, _ := json.Marshal(r)
			err := m.receiveUpdate(bytes.NewReader(append(header, []byte("\nmanager")...)))
			if err == nil || !strings.Contains(err.Error(), "mismatch") {
				t.Fatalf("unexpected result: %v", err)
			}
		})
	}
	if _, err := updateAction(request{Action: "update-confirm", Name: candidate.ID}); err == nil {
		t.Fatal("confirmed outside a trial")
	}
}

func TestDevelopmentManagerRejectsWirelessUpdate(t *testing.T) {
	original := managerVersion
	defer func() { managerVersion = original }()
	managerVersion = "development"
	t.Setenv("DULLAHAN_RELEASE", `{"version":"development"}`)
	m := &manager{}
	input := strings.NewReader("ignored")
	if err := m.receiveUpdate(input); err == nil || !strings.Contains(err.Error(), "numbered") || input.Len() != 7 {
		t.Fatalf("expected refusal before reading payload: %v", err)
	}
}
