"""Signed HTTPS release delivery over paired admin SSH."""

import hashlib
import http.client
import json
import re
import secrets
import subprocess
import tempfile
import time
from pathlib import Path

import manager_package

HOST = "updates.dullahanlinux.com"
TAG = re.compile(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){1,2}-[1-9][0-9]*")


def download(tag, folder):
    if (
        len(tag) > 64
        or not TAG.fullmatch(tag)
        or tag in {"v0.22-3", "v0.23-2"}
        or tag.endswith("-99")
    ):
        raise ValueError("Expected an eligible stable release tag")
    name = f"dullahan-body_{tag[1:]}_arm64.deb"
    for asset, limit in ((name, 32 << 20), (name + ".sig", 64 << 10)):
        connection = http.client.HTTPSConnection(HOST, timeout=30)
        try:
            connection.request("GET", f"/releases/{tag}/{asset}")
            with connection.getresponse() as response:
                length = int(response.getheader("Content-Length", "0"))
                if response.status != 200 or not 0 < length <= limit:
                    raise ValueError(
                        f"Invalid update response for {asset} (HTTP {response.status})"
                    )
                data = response.read(length + 1)
                if len(data) != length:
                    raise ValueError("Incomplete or oversized update")
                (folder / asset).write_bytes(data)
        finally:
            connection.close()
    return folder / name


def status(client):
    result = client.request("update-status", timeout=5)
    if result.get("error"):
        raise ValueError(
            "Install a wireless-capable manager over paired USB first. "
            + result["error"]
        )
    record = json.loads(result["output"])
    if not isinstance(record, dict) or type(record.get("trial")) is not bool:
        raise ValueError("Invalid manager trial status")
    return record


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stage(client, version, files):
    current = status(client)
    if current["trial"]:
        raise ValueError("A manager trial is already running")
    if digest(files["enter"]) != current["enter"]:
        raise ValueError("Launcher changed. Use a paired USB update.")
    candidate = {
        "version": version,
        "digest": digest(files["manager"]),
        "enter": current["enter"],
        "base": current["base"],
        "id": secrets.token_hex(32),
    }
    payload = json.dumps(candidate).encode() + b"\n" + files["manager"]
    result = subprocess.run(
        client.ssh_args("admin") + ["dullahan-update"],
        input=payload,
        capture_output=True,
        check=False,
        timeout=130,
    )
    if result.returncode:
        raise ConnectionError(
            "Upload not acknowledged. An unconfirmed trial will revert automatically."
        )
    reply = json.loads(result.stdout)
    if reply.get("output") != "staged":
        raise ValueError(reply.get("error", "Update rejected"))
    return candidate


def confirm(client, candidate):
    deadline = time.monotonic() + 85
    sent = False
    seen = False
    while time.monotonic() < deadline:
        time.sleep(1)
        try:
            current = status(client)
            if current["id"] != candidate["id"]:
                if seen:
                    raise ValueError(
                        "Trial ended without activation. Running " + current["version"]
                    )
                continue
            seen = True
            if any(current[k] != v for k, v in candidate.items()):
                raise ValueError(
                    "Unexpected running manager. Withholding confirmation."
                )
            if not current["trial"]:
                if not sent:
                    raise ValueError(
                        "Manager reports activation before Head confirmation. "
                        "Verify the installed manager over paired USB."
                    )
                return
            if not sent:
                health = client.request("dashboard", timeout=8)
                if health.get("error") or not re.search(
                    r"(?m)^\[uptime\]\n[0-9]+\.[0-9]+ ", health.get("output", "")
                ):
                    raise ValueError(
                        "Dashboard health check failed. Withholding confirmation."
                    )
                sent = True
                result = client.request("update-confirm", candidate["id"], timeout=5)
                if result.get("error"):
                    raise ValueError(result["error"])
        except (ConnectionError, TimeoutError):
            continue
    raise TimeoutError(
        "Activation not verified. Check server update-status. Unconfirmed trials revert automatically."
    )


def update(client, tag, package, keyring, fingerprint):
    if not keyring or not fingerprint:
        raise ValueError("A trusted release keyring and fingerprint are required")
    with tempfile.TemporaryDirectory() as folder:
        path = package or download(tag, Path(folder))
        version, files, checksum = manager_package.read(
            path, release_keyring=keyring, release_fingerprint=fingerprint
        )
    if tag and tag != "v" + version:
        raise ValueError("Signed manager does not match the requested tag")
    print(f"Verified Body manager {version} (SHA-256 {checksum})", flush=True)
    candidate = stage(client, version, files)
    print("Waiting for the trial manager over paired SSH...", flush=True)
    confirm(client, candidate)
    print(f"Body manager {version} confirmed.")


def paired_profile(name):
    """Resolve a previously paired Body without changing the global USB owner."""
    import head_identity as head
    import ownership
    import serverctl

    if not re.fullmatch(r"head-[a-f0-9]{24}", name):
        raise ValueError("Expected the full local profile ID from server profiles")
    owner, server = ownership.ROOT / name, serverctl.HOME / name
    for directory in (ownership.ROOT, serverctl.HOME, owner, server):
        head.check(directory, True)
    pending = ownership.ROOT / "pending"
    if pending.is_symlink() or pending.exists():
        head.check(pending)
        if name == pending.read_text():
            raise ValueError("Pending pairing cannot be selected")
    for path in (
        owner / "client",
        owner / "client.pub",
        server / "admin",
        server / "known_hosts",
        server / "head.pub",
        server / "endpoint.json",
    ):
        head.check(path)
    head.read_pin(owner)
    link = server / "head"
    if (
        not link.is_symlink()
        or link.readlink() != owner / "client"
        or (owner / "client.pub").read_bytes() != (server / "head.pub").read_bytes()
    ):
        raise ValueError("Mismatched Body profile")
    return server


def show_profiles():
    import head_identity as head
    import ownership
    import serverctl

    ownership.private_terminal()
    if not serverctl.HOME.exists():
        print("No paired servers")
        return
    head.check(serverctl.HOME, True)
    head.check(ownership.ROOT, True)
    current = ownership.ROOT / "current"
    selected = None
    if current.exists():
        head.check(current)
        selected = current.read_text()
    found = 0
    for path in sorted(serverctl.HOME.glob("head-*")):
        try:
            paired_profile(path.name)
        except (OSError, ValueError):
            continue
        print(path.name, "(current)" if selected == path.name else "")
        found += 1
    if not found:
        print("No complete paired server profiles")


def command(args):
    import head_identity as head
    import ownership
    import serverctl

    ownership.private_terminal()
    if args.profile is not None:
        if args.target != "update-status":
            raise ValueError("Named profiles are read-only")
        client = serverctl.Client(paired_profile(args.profile))
    else:
        ownership.select()
        client = serverctl.Client(serverctl.HOME / head.PROFILE.name)
    if args.target == "update-status":
        info = status(client)
        mode = "trial" if info["trial"] else "confirmed"
        print(f"Body manager {info['version']} ({mode}), SHA-256 {info['digest']}")
        return
    update(
        client,
        args.release_tag,
        args.manager_package,
        args.release_keyring,
        args.release_fingerprint,
    )
