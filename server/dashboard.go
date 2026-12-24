package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

type serviceCounts struct {
	Running, Loaded int
}
type power struct {
	Charge      *float64
	Minutes     *int
	Temperature *float64
	Source      string
}

func readPower(data string, now int64) power {
	rows := map[string]map[string]string{}
	for line := range strings.SplitSeq(data, "\n") {
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		kind, _, _ := strings.Cut(fields[0], "=")
		row := map[string]string{}
		for _, field := range fields {
			if k, v, ok := strings.Cut(field, "="); ok {
				row[k] = v
			}
		}
		rows[kind] = row
	}
	fresh := func(kind string) bool {
		t, e := strconv.ParseInt(rows[kind][kind], 10, 64)
		return e == nil && t >= 0 && t <= now && now-t <= 12
	}
	var p power
	if fresh("uptime_s") {
		if t, e := strconv.Atoi(rows["mtktsbattery"]["mC"]); e == nil && t >= -40000 && t <= 90000 {
			temp := float64(t) / 1000
			p.Temperature = &temp
		}
	}
	if fresh("now") {
		switch rows["now"]["usb"] {
		case "0":
			p.Source = "On battery"
		case "1":
			p.Source = "USB connected"
			switch rows["now"]["disabled"] {
			case "1":
				p.Source = "Charging paused"
			case "0":
				p.Source = "Charging enabled"
			}
		}
	}
	percent := rows["t"]["estimated_percent"]
	if v, e := strconv.ParseFloat(percent, 64); fresh("t") && e == nil && v >= 0 && v <= 100 {
		p.Charge = &v
		estimate := rows["estimated_percent"]
		if n, e := strconv.Atoi(estimate["runtime_min"]); e == nil && n >= 0 && n < 1000000 && estimate["estimated_percent"] == percent && p.Source == "On battery" {
			p.Minutes = &n
		}
	}
	return p
}

type webSample struct {
	Services *serviceCounts
	Power    power
}

type counters struct {
	at                  time.Time
	total, idle, rx, tx uint64
}
type point struct {
	Time            int64
	CPU             *float64
	Memory, Storage float64
	Down, Up        float64
	Power           power
}
type dashboard struct {
	sync.Mutex
	sampled   time.Time
	Uptime    int64
	RAM, Disk uint64
	Interface string `json:"-"`
	Services  *serviceCounts
	History   []point
}

func readText(file string) string {
	data, _ := os.ReadFile(file)
	return string(data)
}

func (d *dashboard) collect(prev *counters, sample webSample) {
	now := time.Now()
	cur := counters{at: now}
	pt := point{Time: now.Unix()}
	var up float64
	fmt.Sscan(readText("/proc/uptime"), &up)
	pt.Power = sample.Power
	var total, available uint64
	for line := range strings.SplitSeq(readText("/proc/meminfo"), "\n") {
		if strings.HasPrefix(line, "MemTotal:") {
			fmt.Sscanf(line, "MemTotal: %d", &total)
		}
		if strings.HasPrefix(line, "MemAvailable:") {
			fmt.Sscanf(line, "MemAvailable: %d", &available)
		}
	}
	if total > 0 && total >= available {
		pt.Memory = 100 * float64(total-available) / float64(total)
	}
	var fs syscall.Statfs_t
	if syscall.Statfs("/", &fs) == nil && fs.Blocks > 0 {
		pt.Storage = 100 * float64(fs.Blocks-fs.Bavail) / float64(fs.Blocks)
	}
	cpu, _, _ := strings.Cut(readText("/proc/stat"), "\n")
	fields := strings.Fields(cpu)
	if len(fields) >= 9 {
		for i, s := range fields[1:9] {
			v, _ := strconv.ParseUint(s, 10, 64)
			cur.total += v
			if i == 3 || i == 4 {
				cur.idle += v
			}
		}
	}
	if !prev.at.IsZero() && cur.total > prev.total && cur.idle >= prev.idle && cur.idle-prev.idle <= cur.total-prev.total {
		busy := 100 * (1 - float64(cur.idle-prev.idle)/float64(cur.total-prev.total))
		pt.CPU = &busy
	}
	for line := range strings.SplitSeq(readText("/proc/net/dev"), "\n") {
		name, stats, ok := strings.Cut(line, ":")
		if !ok || strings.TrimSpace(name) != d.Interface {
			continue
		}
		s := strings.Fields(stats)
		if len(s) < 9 {
			continue
		}
		cur.rx, _ = strconv.ParseUint(s[0], 10, 64)
		cur.tx, _ = strconv.ParseUint(s[8], 10, 64)
		if seconds := now.Sub(prev.at).Seconds(); !prev.at.IsZero() && seconds > 0 && cur.rx >= prev.rx && cur.tx >= prev.tx {
			pt.Down = float64(cur.rx-prev.rx) / seconds
			pt.Up = float64(cur.tx-prev.tx) / seconds
		}
	}
	*prev = cur
	d.Lock()
	defer d.Unlock()
	d.sampled = now
	d.Uptime = int64(up)
	d.RAM = total * 1024
	d.Disk = fs.Blocks * uint64(fs.Bsize)
	d.Services = sample.Services
	d.History = append(d.History, pt)
	for len(d.History) > 360 || d.History[0].Time < pt.Time-1800 {
		d.History = d.History[1:]
	}
}
func (d *dashboard) respond(w http.ResponseWriter, server string) {
	d.Lock()
	if time.Since(d.sampled) > 15*time.Second {
		d.Unlock()
		w.WriteHeader(503)
		return
	}
	data, err := json.Marshal(struct {
		Server string
		*dashboard
	}{server, d})
	d.Unlock()
	if err != nil {
		w.WriteHeader(500)
		return
	}
	w.Write(data)
}
