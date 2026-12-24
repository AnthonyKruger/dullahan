"""Print a small allowlisted diagnostic snapshot from the current paired Body."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import head_identity
import management
import ownership
import parse
import serverctl
import wireless


def summary(result, manager):
    stats, _ = parse.dashboard(result["output"])
    version = manager["version"]
    kernel = stats["kernel"]
    if (
        not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){1,2}-[0-9]{1,5}", version)
        or type(manager["trial"]) is not bool
    ):
        raise ValueError("Unsupported manager")
    base = re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,4}(?:$|[-+])", kernel)
    used = [stats["disk"], stats["memory"]]
    if not all(0 <= n <= 100 for n in used):
        raise ValueError("Invalid usage")
    return {
        "manager": version,
        "trial": manager["trial"],
        "kernel": base[0].rstrip("+-") if base else "unknown",
        "disk_used_percent": round(used[0]),
        "memory_used_percent": round(used[1]),
        "lan_dashboard": result.get("dashboard_active") is True,
        "failed_services": sum(s["state"] == "failed" for s in result["services"]),
    }


def collect():
    ownership.select()
    client = serverctl.Client(wireless.paired_profile(head_identity.PROFILE.name))

    def read(action):
        # Use the pinned address. Never send MOVE or print raw replies.
        data = management.request(client, {"action": action, "name": ""}, 10)
        if data.get("error"):
            raise ValueError("Body unavailable")
        return data

    return summary(read("dashboard"), json.loads(read("update-status")["output"]))


if __name__ == "__main__":
    try:
        print(json.dumps(collect(), indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, ArithmeticError, IndexError):
        sys.exit(
            "Cannot collect a verified snapshot. Check the pairing, connection and manager."
        )
