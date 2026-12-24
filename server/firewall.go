package main

import (
	"fmt"
	"os/exec"
	"strconv"
	"strings"
)

func applicationPort(value string) (int, string, error) {
	protocol, raw, ok := strings.Cut(value, "/")
	port, err := strconv.Atoi(raw)
	if !ok || (protocol != "tcp" && protocol != "udp") || err != nil ||
		port < 1 || port > 65535 || strconv.Itoa(port) != raw {
		return 0, "", fmt.Errorf("use tcp/PORT or udp/PORT with a port from 1 to 65535")
	}
	switch port {
	case 67, 68, 80, 2222, 2223, 5353, 8443, 9443, 42222:
		return 0, "", fmt.Errorf("port %d is reserved for Dullahan or network management", port)
	}
	return port, protocol, nil
}

func (m *manager) firewall(port int, protocol string, on bool) error {
	_, err := m.setPort(port, protocol, on)
	return err
}

func (m *manager) setPort(port int, protocol string, on bool) (bool, error) {
	args := []string{"DULL_SERVICES", "-i", m.iface, "-s", m.network, "-p", protocol, "--dport", strconv.Itoa(port), "-j", "ACCEPT"}
	fw := func(op string) (string, error) {
		return command(append([]string{"iptables-legacy", "-w", "5", op}, args...)...)
	}
	for {
		out, err := fw("-C")
		if err != nil {
			e, ok := err.(*exec.ExitError)
			if !ok || e.ExitCode() != 1 {
				return false, fmt.Errorf("check firewall rule: %w %s", err, out)
			}
			if !on {
				return false, nil
			}
			out, err = fw("-A")
		} else {
			if on {
				return false, nil
			}
			out, err = fw("-D")
		}
		if err != nil {
			return false, fmt.Errorf("change firewall rule: %w %s", err, out)
		}
		if on {
			return true, nil
		}
	}
}
