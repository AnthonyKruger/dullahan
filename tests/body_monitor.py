"""Private RH3 observer. Never unlock, move the SSH allowlist or control services."""

import argparse
import csv
import fcntl
import http.client
import ipaddress
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import discovery
import head_identity as head
import ownership
import serverctl
import wireless

INTERVAL = 30
FIELDS = [
    "utc",
    "discovery",
    "nginx_http",
    "nginx_ok",
    "nginx_ms",
    "nginx_error",
    "dashboard_http",
    "dashboard_ms",
    "dashboard_error",
    "body_uptime_s",
    "battery_pct_est",
    "charge_state",
    "battery_temp_c",
    "sample_age_s",
]


def stamp(t):
    return datetime.fromtimestamp(t, UTC).isoformat()


def locate(owner, previous):
    """Restrict FIND to the paired LAN. Never probe HTTP on an unverified lease."""
    ip = ipaddress.IPv4Address(previous)
    with tempfile.TemporaryDirectory() as tmp:
        pair = discovery.Pair(Path(tmp), owner)
        for local in discovery.interfaces():
            if ip not in local.network:
                continue
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 1)
                sock.bind((str(local.ip), 0))
                for target in (previous, str(local.network.broadcast_address)):
                    try:
                        found = discovery.exchange(
                            sock, local, pair, target, 2, observe_only=True
                        )
                    except OSError:
                        continue
                    if found:
                        return found, str(local.ip)
    return None


def probe_http(address, source, port, path):
    start = time.monotonic()
    conn = http.client.HTTPConnection(
        address, port, timeout=3, source_address=(source, 0)
    )
    try:
        conn.request("GET", path, headers={"Connection": "close"})
        with conn.getresponse() as r:
            raw = r.read(262145)
            if len(raw) > 262144 or (r.length is not None and r.length != 0):
                raise ValueError("Unexpected HTTP length")
            return (
                r.status,
                round((time.monotonic() - start) * 1000),
                raw,
                r.getheader("Server", ""),
                "",
            )
    except (OSError, http.client.HTTPException, ValueError) as exc:
        return None, None, b"", "", type(exc).__name__
    finally:
        conn.close()


def telemetry(raw, now):
    result = json.loads(raw)
    uptime = result["Uptime"]
    sample = result["History"][-1]
    age = now - sample["Time"]
    if type(uptime) is not int or uptime < 0 or not -5 <= age <= 60:
        raise ValueError("Stale or invalid sample")
    power = sample["Power"]
    level, temp, source = power["Charge"], power["Temperature"], power["Source"]
    if source not in (
        "On battery",
        "USB connected",
        "Charging paused",
        "Charging enabled",
        "",
    ):
        raise ValueError("Unknown power state")
    for value, low, high in ((level, 0, 100), (temp, -50, 150)):
        if value is not None and (
            type(value) not in (int, float) or not low <= value <= high
        ):
            raise ValueError("Invalid gauge")
    return {
        "body_uptime_s": uptime,
        "battery_pct_est": level,
        "battery_temp_c": temp,
        "charge_state": source,
        "sample_age_s": round(age, 1),
    }


def sample(owner, previous):
    row = {"utc": stamp(time.time()), "discovery": "no-offer"}
    try:
        found = locate(owner, previous)
    except (OSError, subprocess.SubprocessError) as exc:
        row["discovery"] = type(exc).__name__
        return row, previous
    if not found:
        return row, previous
    address, source = found
    row["discovery"] = "verified" if previous == address else "rediscovered"
    with ThreadPoolExecutor(max_workers=2) as pool:
        web = pool.submit(probe_http, address, source, 8080, "/")
        dashboard = pool.submit(probe_http, address, source, 80, "/api/overview")
        code, ms, _, server, error = web.result()
        row.update(
            nginx_http=code,
            nginx_ok=int(code == 200 and server.split("/")[0] == "nginx"),
            nginx_ms=ms,
            nginx_error=error,
        )
        code, ms, raw, _, error = dashboard.result()
        row.update(dashboard_http=code, dashboard_ms=ms, dashboard_error=error)
        if code == 200:
            try:
                row.update(telemetry(raw, time.time()))
            except (
                KeyError,
                TypeError,
                IndexError,
                ValueError,
                OverflowError,
                RecursionError,
            ):
                row["dashboard_error"] = "invalid-or-stale"
    return row, address


def publish(folder, state):
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as f:
        json.dump(state, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, folder / "status.json")


def initialize(folder, seconds):
    if not INTERVAL <= seconds <= 7 * 86400:
        raise ValueError("Use a window of 30 seconds to seven days")
    ownership.select()
    name = head.PROFILE.name
    wireless.paired_profile(name)
    if not discovery.enabled(head.PROFILE):
        raise ValueError("Signed discovery is disabled")
    folder.mkdir(mode=0o700, parents=True)
    with (folder / "samples.csv").open("x") as f:
        csv.writer(f).writerow(FIELDS)
    publish(
        folder,
        {
            "profile": name,
            "state": "ready",
            "duration": seconds,
            "samples": 0,
            "starts": 0,
        },
    )


def recover(log):
    # A crash may leave a partial line or a complete row ahead of status.json.
    log.seek(0)
    raw = log.read()
    if not raw.endswith("\n"):
        log.seek(raw.rfind("\n") + 1)
        log.truncate()
    log.seek(0)
    reader = csv.DictReader(log)
    if reader.fieldnames != FIELDS:
        raise ValueError("Unexpected monitor log")
    count, last, latest = 0, None, None
    for row in reader:
        ts = datetime.fromisoformat(row["utc"]).timestamp()
        if None in row or None in row.values() or (last is not None and ts <= last):
            raise ValueError("Invalid sample sequence")
        count += 1
        last, latest = ts, row
    return count, last, latest


def run(folder):
    head.check(folder, True)
    head.check(folder / "samples.csv")
    with (folder / "samples.csv").open("a+", encoding="ascii", newline="") as log:
        fcntl.flock(log, fcntl.LOCK_EX | fcntl.LOCK_NB)
        head.check(folder / "status.json")
        state = json.loads((folder / "status.json").read_text())
        count, last, latest = recover(log)
        if count < state["samples"]:
            raise ValueError("Missing durable samples")
        if count > state["samples"]:
            state["last_sample"] = latest
        state.update(samples=count, starts=state["starts"] + 1)
        if "started_utc" not in state:
            start = time.time()
            state.update(
                started_utc=stamp(start),
                scheduled_end_utc=stamp(start + state["duration"]),
            )
        end = datetime.fromisoformat(state["scheduled_end_utc"]).timestamp()
        if time.time() >= end:
            state["state"] = "ended"
            publish(folder, state)
            return
        profile = wireless.paired_profile(state["profile"])
        owner = (profile / "head").resolve(strict=True).parent
        previous = serverctl.Client(profile).address
        state["state"] = "running"
        publish(folder, state)
        writer = csv.DictWriter(log, fieldnames=FIELDS)
        try:
            while time.time() < end:
                now = time.time()
                if last is not None and now < last + INTERVAL:
                    time.sleep(max(0, min(end, last + INTERVAL) - now))
                    continue
                if not discovery.enabled(owner):
                    raise ValueError("Discovery disabled")
                # Per-socket timeouts cannot stop a peer trickling bytes.
                # Let systemd restart a stuck observer before the next tick.
                signal.alarm(INTERVAL - 5)
                try:
                    row, previous = sample(owner, previous)
                finally:
                    signal.alarm(0)
                writer.writerow(row)
                log.flush()
                os.fsync(log.fileno())
                last = datetime.fromisoformat(row["utc"]).timestamp()
                state["samples"] += 1
                state["last_sample"] = row
                publish(folder, state)
        finally:
            state["state"] = "ended" if time.time() >= end else "interrupted"
            publish(folder, state)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("init", "run"))
    p.add_argument("folder", type=Path)
    p.add_argument("--seconds", type=int)
    a = p.parse_args()
    if a.action == "init" and a.seconds:
        initialize(a.folder, a.seconds)
    elif a.action == "run" and a.seconds is None:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        run(a.folder)
    else:
        p.error("Supply --seconds only with init")


if __name__ == "__main__":
    main()
