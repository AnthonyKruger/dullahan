"""Build the v0.30 boot B candidate. Keep recovery A and the token format intact."""

import json
import shlex
import subprocess

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries


def retry_policy():
    # Use the original uptime, boot ID and delay schedule for both checks.
    # check_delay runs before requesting secrets. reserve checks again and
    # commits the attempt before any credential test can return a result.
    return (
        (b"reserve() {", b"check_delay() {"),
        (b"    count=$1\n", b'    count=$1\n}\nreserve() {\n    check_delay "$1"\n'),
    )


def accounting(files):
    def patch(name, *changes):
        data = files[name].data
        for old, new in changes:
            data = replace(data, old, new)
        subprocess.run(["sh", "-n"], input=data, check=True)
        files[name] = file(name, data)

    for name in ("lib/authority", "lib/v08-lib-authority"):
        patch(name, *retry_policy())

    for name in ("bin/usb-shell", "lib/v08-bin-usb-shell"):
        patch(
            name,
            (b"        reserve recovery ;;", b"        channel=recovery ;;"),
            (b"        reserve auth ;;", b"        channel=auth ;;"),
            (b"        echo KEY", b'        check_delay "$channel"\n        echo KEY'),
            (
                b"            rotate\n",
                b"            reserve recovery\n            rotate\n",
            ),
            (
                b'        verify_slot "$bank"',
                b'        reserve auth\n        verify_slot "$bank"',
            ),
            (
                b'        retire "$((2-bank))" ;;',
                b'        retire "$((2-bank))"\n        auth="0 0 -"\n        save ;;',
            ),
            (b"\nauth='0 0 -'\nsave\n", b"\n"),
        )

    # Status and control commands neither consume nor erase failed guesses.
    for name in ("lib/v010-usb-gate", "lib/v08-lib-network-gate"):
        patch(name, (b"        auth='0 0 -'\n        save\n", b""))

    # Keep WAIT before TLS. An incomplete handshake is not a password guess.
    patch(
        "lib/auto",
        (b"    reserve auth\n", b"    check_delay auth\n"),
        (b'    verify_slot "$bank"', b'    reserve auth\n    verify_slot "$bank"'),
    )
    patch("lib/v010-control", (b"echo body=v0.29", b"echo body=v0.30"))


def verify_policies(files):
    # Boot B installs a different authority after switch_root. Both must
    # have the same timing and durable reservation logic.
    policies = []
    for name in ("lib/authority", "lib/v08-lib-authority"):
        script = files[name].data
        start = script.index(b"check_delay() {")
        end = script.index(b"verify_slot() {", start)
        policies.append(script[start:end])
    if (
        policies[0] != policies[1]
        or b'reserve() {\n    check_delay "$1"' not in policies[0]
    ):
        raise ValueError("USB retry policies disagree across the server handoff")


def build():
    work = ROOT / "build/v0.30"
    ref = work / "reference"
    out = ROOT / "output/v0.30"
    for folder in (ref, out):
        folder.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.29.json").read_text())
    original = ROOT / "output/v0.29/dullahan-v0.29-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.29 boot image")
    args = shlex.split(
        run_aosp(
            "unpack_bootimg.py",
            "--boot_img",
            original,
            "--out",
            ref,
            "--format",
            "mkbootimg",
            text=True,
            capture_output=True,
        ).stdout
    )
    files = {entry.name: entry for entry in unpack_entries(ref / "ramdisk")}
    accounting(files)
    verify_policies(files)
    pack(
        work,
        out,
        original,
        manifest,
        ref,
        args,
        files,
        "v0.30 development candidate with USB credential attempt accounting",
    )


if __name__ == "__main__":
    build()
