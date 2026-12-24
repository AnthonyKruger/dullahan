"""Summarize an interrupted Body soak without exposing LAN addresses or inferring uptime."""

import argparse
import csv
import json
from datetime import UTC, datetime
from pathlib import Path


def summarize(folder, now, interval=30):
    state = json.loads((folder / "status.json").read_text())
    if state.get("state") == "ready":
        return {"coverage": "not started", "rows": 0}
    end = datetime.fromisoformat(state["scheduled_end_utc"])
    start = datetime.fromisoformat(state["started_utc"])
    if not 0 < interval <= 3600 or start >= end:
        raise ValueError("Invalid sampling window")
    unknown = changes = telemetry_misses = both = 0
    last = None
    last_uptime = None
    misses = run = longest = gaps = rows = resets = 0
    with (folder / "samples.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            stamp = datetime.fromisoformat(row["utc"])
            if stamp < start or (last and stamp <= last):
                raise ValueError("Samples out of order")
            delta = (stamp - (last or start)).total_seconds()
            if delta > interval * 1.5:
                gaps += 1
                run = 0
            last = stamp
            if row["body_uptime_s"]:
                uptime = int(row["body_uptime_s"])
                if last_uptime is not None and uptime < last_uptime:
                    resets += 1
                last_uptime = uptime
            rows += 1
            if "discovery" in row and row["discovery"] not in (
                "verified",
                "rediscovered",
            ):
                unknown += 1
                run = 0
                continue
            changes += row.get("discovery") == "rediscovered"
            telemetry_misses += not row["body_uptime_s"]
            if row["nginx_ok"] == "1":
                run = 0
            else:
                both += "dashboard_http" in row and row["dashboard_http"] != "200"
                misses += 1
                run += 1
                longest = max(longest, run)

    tail = max(0, (min(now, end) - (last or start)).total_seconds())
    status = (
        "incomplete"
        if not last
        or gaps
        or unknown
        or tail > interval * 1.5
        or rows != state["samples"]
        else "observed"
        if now >= end
        else "in progress"
    )
    return {
        "coverage": status,
        "rows": rows,
        "observer_starts": state.get("starts"),
        "discovery_unknown": unknown,
        "rediscoveries": changes,
        "missed_http_samples": misses,
        "missing_telemetry_samples": telemetry_misses,
        "both_http_failed": both,
        "longest_failure_run_samples": longest,
        "observed_uptime_resets": resets,
        "internal_gaps": gaps,
        "unobserved_tail_seconds": int(tail),
        "last_sample": last.isoformat() if last else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()
    report = summarize(args.folder, datetime.now(UTC), args.interval)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["coverage"] == "observed" else 1)
