package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"os"
	"os/exec"
	"regexp"
	"syscall"
	"time"
)

// Only the USB-installed manager selects releases. Pending trials live in
// tmpfs and are consumed before exec. systemd restarts the USB selector on
// any exit, including a crash before the candidate opens its SSH listener.
const (
	activeFile  = state + "manager-active"
	pendingFile = keys + "pending"
	confirmFile = keys + "confirm"
	liveFile    = keys + "live"
	maxManager  = 12 << 20
	trialWindow = 60 * time.Second
)

var digestPattern = regexp.MustCompile("^[a-f0-9]{64}$")
var releasePattern = regexp.MustCompile(`^[0-9]+(\.[0-9]+)+-[0-9]+$`)

type release struct {
	Version string `json:"version"`
	Digest  string `json:"digest"`
	Enter   string `json:"enter"`
	ID      string `json:"id"`
	Base    string `json:"base"`
	Slot    string `json:"slot"`
}

func hash(data []byte) string { return fmt.Sprintf("%x", sha256.Sum256(data)) }

func (r release) valid() bool {
	return len(r.Version) <= 64 && releasePattern.MatchString(r.Version) && digestPattern.MatchString(r.Digest) && digestPattern.MatchString(r.ID) && digestPattern.MatchString(r.Enter) && digestPattern.MatchString(r.Base) && (r.Slot == "a" || r.Slot == "b")
}
func readRelease(path string) (release, error) {
	var r release
	data, err := os.ReadFile(path)
	if err != nil {
		return r, err
	}
	if json.Unmarshal(data, &r) != nil || !r.valid() {
		return release{}, errors.New("invalid manager selection")
	}
	return r, nil
}

func baseRelease() (release, error) {
	var r release
	owner, err := ownerID()
	if err != nil {
		return r, err
	}
	enter, err := os.ReadFile(keys + "enter")
	if err != nil {
		return r, err
	}
	data, err := os.ReadFile(keys + "manager")
	if err != nil {
		return r, err
	}
	r.Digest = hash(data)
	r.Enter = hash(enter)
	r.Base = hash([]byte(fmt.Sprintf("%x:%s:%s", owner, r.Enter, r.Digest)))
	r.Version = managerVersion
	return r, nil
}

func (r release) path() string { return state + "manager-" + r.Slot }

func selectManager() error {
	base, err := baseRelease()
	if err != nil {
		return err
	}
	selected, err := readRelease(activeFile)
	if err != nil || selected.Base != base.Base {
		selected = base
	}
	pending, err := readRelease(pendingFile)
	trial := err == nil && pending.Base == base.Base && pending.Slot != selected.Slot
	if !os.IsNotExist(err) {
		if err = os.Remove(pendingFile); err != nil {
			return err
		}
	}
	if trial {
		selected = pending
	}
	if selected.Slot != "" {
		data, err := os.ReadFile(selected.path())
		if err != nil || hash(data) != selected.Digest {
			log.Print("manager slot unreadable, using USB manager")
			selected = base
			trial = false
		} else {
			// Remove the previous live file before copying to bound /run usage.
			if err = os.Remove(liveFile); err != nil && !os.IsNotExist(err) {
				return err
			}
			if err = os.WriteFile(liveFile, data, 0700); err != nil {
				return err
			}
		}
	}
	raw, _ := json.Marshal(selected)
	if err = os.Setenv("DULLAHAN_RELEASE", string(raw)); err != nil {
		return err
	}
	if selected.Slot == "" {
		return nil
	}
	if !trial {
		return syscall.Exec(liveFile, os.Args, os.Environ())
	}
	if err = os.Remove(confirmFile); err != nil && !os.IsNotExist(err) {
		return err
	}
	cmd := exec.Command(liveFile, os.Args[1:]...)
	cmd.Stdout, cmd.Stderr = os.Stdout, os.Stderr
	if err = cmd.Start(); err != nil {
		return err
	}
	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()
	timeout := time.NewTimer(trialWindow)
	defer timeout.Stop()
	tick := time.NewTicker(250 * time.Millisecond)
	defer tick.Stop()
	for {
		select {
		case <-done:
			return errors.New("trial manager exited before confirmation")
		case <-timeout.C:
			cmd.Process.Kill()
			return errors.New("manager confirmation expired, reverting")
		case <-tick.C:
			confirmation, err := os.ReadFile(confirmFile)
			if err != nil || string(confirmation) != selected.ID {
				continue
			}
			if err = writeState(activeFile, raw); err != nil {
				return err
			}
			if err = syncState(); err != nil {
				return err
			}
			tick.Stop()
			// The trial is now the normal manager until the next service restart.
			<-done
			os.Exit(0)
		}
	}
}

func runningRelease() (release, bool, error) {
	var r release
	if json.Unmarshal([]byte(os.Getenv("DULLAHAN_RELEASE")), &r) != nil || r.Version != managerVersion {
		return r, false, errors.New("wireless updates require a compatible systemd USB manager")
	}
	if r.Slot == "" {
		return r, false, nil
	}
	active, err := readRelease(activeFile)
	return r, err != nil || active != r, nil
}

func updateAction(req request) (string, error) {
	r, trial, err := runningRelease()
	if err != nil {
		return "", err
	}
	if req.Action == "update-confirm" {
		if !trial || req.Name != r.ID {
			return "", errors.New("no matching trial")
		}
		return "confirming", os.WriteFile(confirmFile, []byte(r.ID), 0600)
	}
	data, _ := json.Marshal(struct {
		release
		Trial bool `json:"trial"`
	}{r, trial})
	return string(data), nil
}

// Only the paired SSH admin may authorize a release. The Head checks the
// OpenPGP signature and exact package contents before this bounded transfer.
func (m *manager) receiveUpdate(in io.Reader) error {
	if !m.jobs.TryLock() {
		return errors.New("manager busy")
	}
	restart := false
	defer func() {
		if !restart {
			m.jobs.Unlock()
		}
	}()
	current, trial, err := runningRelease()
	if err != nil {
		return err
	}
	if trial {
		return errors.New("trial already running")
	}
	if !releasePattern.MatchString(current.Version) {
		return errors.New("wireless updates require a numbered manager release; install one over USB")
	}
	data, err := io.ReadAll(io.LimitReader(in, maxManager+1025))
	if err != nil {
		return err
	}
	header, binary, ok := bytes.Cut(data, []byte("\n"))
	var next release
	if !ok || len(header) > 1024 || len(binary) == 0 || len(binary) > maxManager || json.Unmarshal(header, &next) != nil {
		return errors.New("invalid update framing")
	}
	next.Slot = "a"
	if current.Slot == "a" {
		next.Slot = "b"
	}
	if !next.valid() || next.Base != current.Base || next.Enter != current.Enter || next.ID == current.ID || hash(binary) != next.Digest {
		return errors.New("manager digest, identity or launcher mismatch")
	}
	if exec.Command("dpkg", "--compare-versions", next.Version, "gt", current.Version).Run() != nil {
		return errors.New("a newer manager version is required")
	}
	if err = writeState(next.path(), binary); err != nil {
		return err
	}
	if err = syncState(); err != nil {
		return err
	}
	raw, _ := json.Marshal(next)
	if err = os.WriteFile(pendingFile, raw, 0600); err != nil {
		return err
	}
	log.Printf("staged manager %s sha256=%s", next.Version, next.Digest)
	restart = true
	time.AfterFunc(time.Second, func() { syscall.Kill(os.Getpid(), syscall.SIGTERM) })
	return nil
}
