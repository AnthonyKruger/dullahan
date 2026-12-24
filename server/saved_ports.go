package main

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"slices"
	"strings"
)

const portState = state + "ports.json"
const portStateLimit = 64 * 1024

type savedPorts map[string][]string

func loadPorts(path string) (savedPorts, error) {
	f, err := os.Open(path)
	if os.IsNotExist(err) {
		return savedPorts{}, nil
	}
	if err != nil {
		return nil, err
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, portStateLimit+1))
	if err != nil {
		return nil, err
	}
	var rules savedPorts
	if len(data) > portStateLimit || json.Unmarshal(data, &rules) != nil || rules == nil {
		return nil, errors.New("invalid remembered port rules")
	}
	for scope, list := range rules {
		for _, rule := range list {
			if _, _, err := applicationPort(rule); err != nil {
				return nil, fmt.Errorf("invalid remembered port rule: %w", err)
			}
		}
		slices.Sort(list)
		rules[scope] = slices.Compact(list)
	}
	return rules, nil
}

// Use the boot environment's approved Wi-Fi name, the current IPv4 subnet
// and the paired admin key. Address changes inside that subnet keep the scope.
func (m *manager) wifiPortScope() string {
	if m.iface == "" || m.network == "" {
		return ""
	}
	raw, err := os.ReadFile(keys + "wifi")
	if err != nil {
		return ""
	}
	ssid := strings.TrimSpace(string(raw))
	if value, err := hex.DecodeString(ssid); err != nil || len(value) < 1 || len(value) > 32 {
		return ""
	}
	owner, err := ownerID()
	if err != nil {
		return ""
	}
	return fmt.Sprintf("%x/%s/%s", owner, ssid, m.network)
}

func (m *manager) restorePorts() error {
	if m.portScope == "" {
		return nil
	}
	rules, err := loadPorts(portState)
	if err != nil {
		return err
	}
	var result error
	for _, rule := range rules[m.portScope] {
		port, protocol, _ := applicationPort(rule)
		if err := m.firewall(port, protocol, true); err != nil {
			result = errors.Join(result, fmt.Errorf("%s: %w", rule, err))
		}
	}
	return result
}

func (m *manager) changePort(r request) (string, error) {
	port, protocol, err := applicationPort(r.Name)
	if err != nil {
		return "", err
	}
	if r.Action == "firewall-open" || (r.Action == "firewall-close" && m.portScope == "") {
		return "", m.firewall(port, protocol, r.Action == "firewall-open")
	}
	if m.portScope == "" {
		return "", errors.New("remembering ports requires the v0.21 boot image and paired Wi-Fi")
	}
	remember := r.Action == "firewall-remember"
	rules, err := loadPorts(portState)
	if err != nil {
		if !remember {
			err = errors.Join(err, m.firewall(port, protocol, false))
		}
		return "", err
	}
	list := rules[m.portScope]
	i := slices.Index(list, r.Name)
	opened := false
	if remember {
		opened, err = m.setPort(port, protocol, true)
		if err != nil {
			return "", err
		}
		if i < 0 {
			list = append(list, r.Name)
		}
	} else if i >= 0 {
		list = slices.Delete(list, i, i+1)
	}
	if (remember && i < 0) || (!remember && i >= 0) {
		if len(list) == 0 {
			delete(rules, m.portScope)
		} else {
			rules[m.portScope] = list
		}
		data, err := json.Marshal(rules)
		if err == nil && len(data) > portStateLimit {
			err = errors.New("remembered port rules are full")
		}
		if err == nil {
			err = writeState(portState, data)
		}
		if err == nil {
			err = syncState()
		}
		if err != nil {
			if !remember || opened {
				err = errors.Join(err, m.firewall(port, protocol, false))
			}
			return "", fmt.Errorf("could not save remembered port rules: %w", err)
		}
	}
	if !remember {
		return "", m.firewall(port, protocol, false)
	}
	return "", nil
}
