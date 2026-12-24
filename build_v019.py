"""Add Debian systemd support to the verified v0.17 boot image."""

import json
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT / "build/v0.19"
OUT = ROOT / "output/v0.19"


def build():
    ref = WORK / "reference"
    for path in (ref, OUT):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.17.json").read_text())
    original = ROOT / "output/v0.17/dullahan-v0.17-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.17 boot image")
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

    def put(name, data):
        if not name.endswith(".awk"):
            sp.run(["sh", "-n"], input=data, check=True)
        files[name] = file(name, data)

    launch = files["lib/v010-launch"].data
    marker = (
        b"# Drop mount/raw-device/ptrace powers before running the service environment."
    )
    launch = replace(
        launch, marker, (ROOT / "server/systemd-launch").read_bytes() + marker
    )
    put("lib/v010-launch", launch)
    control = files["lib/v010-control"].data
    control = replace(control, b"echo body=v0.17", b"echo body=v0.19")
    control = replace(
        control,
        b"        busybox setsid /bin/busybox unshare -mpf ",
        b"""        ns=-mpf
        if busybox grep -qx '# dullahan-systemd-v1' "$kit/enter"; then ns=-mpfu; fi
        busybox setsid /bin/busybox unshare "$ns" """,
    )
    # Linux ARM64 SIGRTMIN+3 requests halt.target inside systemd.
    control = replace(
        control,
        b'kill -TERM "${proc##*/}" 2>/dev/null || :',
        b"""if [ "$(cat "$proc/comm" 2>/dev/null)" = systemd ]; then
                    kill -37 "${proc##*/}" 2>/dev/null || :
                else
                    kill -TERM "${proc##*/}" 2>/dev/null || :
                fi""",
    )
    put("lib/v010-control", control)
    pack(
        WORK,
        OUT,
        original,
        manifest,
        ref,
        args,
        files,
        "v0.19 RH3 Debian systemd development image, see docs/v0.19.md",
    )


if __name__ == "__main__":
    build()
