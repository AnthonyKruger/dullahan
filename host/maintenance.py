"""Explicit Head actions. Keep recovery passwords and USB unlock out of the GUI."""

import json
import subprocess
from pathlib import Path

import recovery
import serverctl
import wireless

ROOT = Path(__file__).resolve().parents[1]
PRIMARY = "FFE05A0A11D5962840FA7C28E921B307060917E0"


def local(value):
    if not value.strip() or not Path(value).expanduser().is_absolute():
        raise ValueError("Choose an absolute path or a path starting with ~/")
    return Path(value).expanduser()


def execute(client, action, raw):
    if not isinstance(client, serverctl.Client):
        if action == "manager-info":
            return "Demo · 0.28-1 · confirmed"
        raise ValueError("Demo mode cannot change a Body or access local files.")
    if action == "manager-info":
        info = wireless.status(client)
        mode = "trial" if info["trial"] else "confirmed"
        return f"{info['version']} · {mode} · SHA-256 {info['digest']}"
    values = json.loads(raw)
    if not isinstance(values, dict):
        raise ValueError("Invalid maintenance request")
    if action == "check-backup":
        return recovery.rehearse(local(values["folder"]))
    if action == "restore-preview":
        return recovery.rehearse(local(values["folder"]), local(values["destination"]))
    if action in ("check-stock", "register-stock"):
        register = action == "register-stock"
        count = recovery.stock(
            local(values["folder"]), client.profile, register=register
        )
        verb = "Registered" if register else "Verified"
        return f"{verb} {count} stock images for this Body. Restore untested."
    # Check the exact profile again before an operation that transfers data.
    if wireless.paired_profile(client.profile.name) != client.profile:
        raise ValueError("Select a fully enrolled Body first.")
    if action == "signed-update":
        key = ROOT / "packaging/repositories/release.gpg"
        if (ROOT / ".packaged").is_file():
            key = Path("/usr/share/keyrings/dullahan.gpg")
        wireless.update(client, None, local(values["package"]), key, PRIMARY)
        return "Signed manager confirmed over paired SSH."
    if action in ("save-backup", "stage-restore"):
        folder = local(values["folder"])
        args = (
            ["pull", "--sha256", values["sha"], values["remote"], folder]
            if action == "save-backup"
            else ["push", folder]
        )
        if action == "stage-restore":
            recovery.rehearse(folder)
        result = subprocess.run(
            [ROOT / "host/workload-backup", "--profile", client.profile, *args],
            capture_output=True,
            check=False,
            timeout=1800,
        )
        if result.returncode:
            raise ValueError(
                "Transfer failed. Check the archive, checksum, profile and destination."
            )
        if action == "stage-restore":
            return "Staged for administrator review: " + result.stdout.decode().strip()
        return "Saved and verified the workload backup."
    raise ValueError("Unknown maintenance command")
