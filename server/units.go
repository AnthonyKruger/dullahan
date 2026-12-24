package main

import (
	"context"
	"fmt"
	"os/exec"
	"strings"
	"time"
)

type unitStatus struct {
	Name        string `json:"name"`
	State       string `json:"state"`
	Description string `json:"description"`
}

func systemServices() ([]unitStatus, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/usr/bin/systemctl", "list-units", "--type=service",
		"--all", "--full", "--plain", "--no-legend", "--no-pager")
	var out tail
	cmd.Stdout = &out
	if err := cmd.Run(); err != nil {
		return nil, fmt.Errorf("list systemd service units: %w", err)
	}
	units := []unitStatus{}
	lines := strings.Split(out.String(), "\n")
	if len(out.data) == 128*1024 {
		lines = lines[1:]
	}
	for _, line := range lines {
		fields := strings.Fields(line)
		if len(fields) < 4 || fields[1] != "loaded" || !strings.HasSuffix(fields[0], ".service") {
			continue
		}
		state := fields[2]
		if state == "active" {
			state = fields[3]
		}
		units = append(units, unitStatus{fields[0], state, strings.Join(fields[4:], " ")})
	}
	return units, nil
}
