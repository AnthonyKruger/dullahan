"""Build SSH management and signed LAN address recovery."""

import json
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT / "build/v0.17"
OUT = ROOT / "output/v0.17"


def build():
    ref = WORK / "reference"
    for path in (ref, OUT):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.14.json").read_text())
    original = ROOT / "output/v0.14/dullahan-v0.14-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.14 boot image")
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

    # Retain the old kit format for local rollback only.
    control = files["lib/v010-control"].data
    control = replace(control, b"echo body=v0.14", b"echo body=v0.17")
    control = replace(
        control,
        b"    for file in manager enter host head.pub body.key body.crt head.crt; do",
        b"""    required="body.key body.crt head.crt"
    if [ -e "$1/admin.pub" ]; then required=admin.pub; fi
    for file in manager enter host head.pub $required; do""",
    )
    start = control.index(b"        # Keep the enrolled signer")
    end = control.index(b'            busybox cp "$kit/$file"', start)
    control = (
        control[:start]
        + b"""        if [ -f "$kit/admin.pub" ]; then
            busybox cmp "$kit/admin.pub" "$tmp/kit/admin.pub" || exit 1
        fi
        for file in head.pub host; do
"""
        + control[end:]
    )
    control = replace(
        control,
        b'    validate "$tmp/kit"\n    for slot',
        b'    [ -s "$tmp/kit/admin.pub" ] || exit 1\n    validate "$tmp/kit"\n    for slot',
    )
    control = replace(
        control,
        b'            cert=$(busybox sha256sum "$kit/head.crt")',
        b"""            identity=head.crt
            if [ -s "$kit/admin.pub" ]; then identity=admin.pub; echo transport=ssh; fi
            cert=$(busybox sha256sum "$kit/$identity")""",
    )
    start = control.index(b"    server-web-check)")
    end = control.index(b"    server-rollback)", start)
    control = (
        control[:start]
        + b"""    move-head)
        lock
        move_head "$2" "$3" ;;
"""
        + control[end:]
    )
    control = replace(
        control,
        b'case "$1" in\n    move-head)',
        (ROOT / "server/roam").read_bytes() + b'case "$1" in\n    move-head)',
    )
    # Keep old boot sources reproducible. Replace the v0.14 lifecycle arm.
    control = (
        control[: control.index(b"    server-off|pause|")]
        + (ROOT / "server/lifecycle").read_bytes()
    )
    control = replace(
        control,
        b"stop() {\n    if alive; then",
        b"""stop() {
    if [ -e "$runtime/runner" ] && fw -L DULL_SERVICES -n >/dev/null 2>&1; then
        fw -F DULL_SERVICES || return 1
    fi
    if alive; then""",
    )
    put("lib/v010-control", control)
    launch = replace(
        files["lib/v010-launch"].data,
        b"for file in manager head.crt body.crt body.key host head.pub; do",
        b"""required="head.crt body.crt body.key"
if [ -s "$kit/admin.pub" ]; then required=admin.pub; fi
for file in manager $required host head.pub; do""",
    )
    put("lib/v010-launch", launch)
    put("lib/v010-usb-gate", (ROOT / "server/usb-gate").read_bytes())
    roaming = replace(
        files["lib/v09-lib-roaming"].data,
        b"    if listening &&",
        b'    /bin/server-control move-head "$1" "$ip" || exit 1\n    if listening &&',
    )
    put("lib/v09-lib-roaming", roaming)
    pack(
        WORK,
        OUT,
        original,
        manifest,
        ref,
        args,
        files,
        "v0.17 RH3 development image, SSH management and LAN recovery, see docs/v0.17.md",
    )


if __name__ == "__main__":
    build()
