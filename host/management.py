"""One JSON action per pinned SSH subsystem session."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

import head_identity as head


def publish(profile, name, data):
    with tempfile.NamedTemporaryFile(dir=profile, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    Path(f.name).replace(profile / name)


def admin_public(profile):
    """Generate once on the Head. Derive the public file from the private key."""
    head.check(profile, True)
    key = profile / "admin"
    saved = profile / "admin.pub"
    if not os.path.lexists(key):
        if os.path.lexists(saved):
            raise ValueError(
                "Missing admin private key. Restore the paired Head profile."
            )
        with tempfile.TemporaryDirectory(dir=profile) as work:
            private = Path(work) / "admin"
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-C",
                    "",
                    "-f",
                    private,
                ],
                check=True,
            )
            os.link(private, key)
    head.check(key)
    public = subprocess.check_output(
        ["ssh-keygen", "-y", "-P", "", "-f", key], timeout=5
    ).strip()
    head.fingerprint(public)
    if public.split()[1] == (profile / "head.pub").read_bytes().split()[1]:
        raise ValueError("Admin and steward keys must differ")
    if os.path.lexists(saved) and saved.read_bytes().strip() != public:
        raise ValueError("Admin key mismatch. Restore the paired Head profile.")
    publish(profile, "admin.pub", public + b"\n")
    return public + b"\n"


def request(client, payload, timeout, address=None, source=None):
    key = client.profile / "admin"
    if not key.exists():
        raise ValueError("Update the paired Body and manager to v0.17 over USB first.")
    head.check(key)
    args = client.ssh_args("admin", address=address, source=source)
    try:
        result = subprocess.run(
            args + ["dullahan-admin"],
            input=json.dumps(payload).encode(),
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(
            "SSH admin request timed out. Check Activity before retrying changes."
        ) from exc
    if result.returncode:
        raise ConnectionError(
            "SSH management unavailable. Check the paired keys, network and server status."
        )
    response = json.loads(result.stdout)
    if not isinstance(response, dict):
        raise ConnectionError("Invalid SSH management response")
    return response
