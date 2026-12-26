"""Build the RH3 v0.29 boot B candidate from the pinned v0.22 image."""

import argparse
import json
import re
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT / "build/v0.29"
OUT = ROOT / "output/v0.29"


def harden(files, unpacker, pin):
    def script(name, data):
        sp.run(["sh", "-n"], input=data, check=True)
        files[name] = file(name, data)

    def section(data, first, last, replacement):
        start = data.index(first)
        end = data.index(last, start)
        return replace(data, data[start:end], replacement)

    # The newroot is populated during the existing handoff. Do not change
    # the storage gate, auto-unlock protocol, system image or recovery.
    files["lib/server-unpack"] = file("lib/server-unpack", unpacker)
    script(
        "bin/upper",
        files["bin/upper"].data
        + b"""
busybox cp /lib/server-unpack /newroot/bin/server-unpack
busybox chmod 700 /newroot/bin/server-unpack
busybox cmp /lib/server-unpack /newroot/bin/server-unpack
""",
    )
    control = files["lib/v010-control"].data
    control = replace(control, b"echo body=v0.22", b"echo body=v0.29")
    control = replace(
        control,
        b'busybox tar xpf "$tmp/bundle" -C "$tmp"',
        b'/bin/server-unpack "$1" "$tmp" || exit 1',
    )
    control = replace(
        control,
        b"validate() {\n",
        b'validate() {\n    [ -d "$1" ] && [ ! -L "$1" ] || exit 1\n',
    )
    control = section(
        control,
        b"# Sourced only by server-control",
        b'case "$1" in\n    move-head)',
        (ROOT / "server/roam").read_bytes(),
    )
    control = replace(
        control,
        b'            [ -f /run/wifi/managed ] && [ "$owner" = "$(cat /run/paired-head)" ]\n',
        b'            [ -f /run/wifi/managed ] && [ "$owner" = "$(cat /run/paired-head)" ] || exit 1\n',
    )
    script("lib/v010-control", control)
    launch = files["lib/v010-launch"].data
    guards = (ROOT / "server/launch").read_bytes()
    script(
        "lib/v010-launch",
        section(
            launch,
            b'[ ! -L "$state" ]',
            b"# The selected kit",
            guards[
                guards.index(b'[ ! -L "$state" ]') : guards.index(b"# The selected kit")
            ],
        ),
    )
    install = files["lib/v010-install"].data
    install = replace(
        install,
        b'[ ! -e "$state" ] && [ ! -L "$state" ]\n',
        b'[ ! -e "$state" ] && [ ! -L "$state" ] || exit 1\n',
    )
    # Only the pinned Debian tar may reach BusyBox. Never trust an uploaded
    # digest as the authority, even if the sender is the paired Head.
    install = replace(
        install,
        b'[ "${#2}" = 64 ]',
        b'[ "$2" = "' + pin + b'" ] || exit 1\n[ -f "$1" ] && [ ! -L "$1" ] || exit 1',
    )
    script("lib/v010-install", install)
    # Preserve the later frequency-selection changes in the inherited image.
    wifi = (ROOT / "wifi/wifi").read_bytes()
    start = b'    case "$pass"'
    end = b"    unset pass"
    script(
        "lib/v08-run-wifi-wifi",
        section(
            files["lib/v08-run-wifi-wifi"].data,
            start,
            end,
            wifi[wifi.index(start) : wifi.index(end)],
        ),
    )


def build(zig):
    ref = WORK / "reference"
    for path in (ref, OUT):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.22.json").read_text())
    original = ROOT / "output/v0.22/dullahan-v0.22-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.22 boot image")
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
    match = re.fullmatch(
        rb"([a-f0-9]{64})  debian[.]tar\n",
        (ROOT / "docs/releases/debian-arm64.sha256").read_bytes(),
    )
    if not match:
        raise ValueError("Invalid Debian rootfs pin")
    helper = WORK / "server-unpack"
    sp.run(
        [
            zig,
            "cc",
            "-target",
            "aarch64-linux-musl",
            "-static",
            "-Oz",
            "-s",
            "-Wall",
            "-Wextra",
            "-Werror",
            ROOT / "server/usb/unpack.c",
            "-o",
            helper,
        ],
        check=True,
    )
    harden(files, helper.read_bytes(), match[1])
    manifest["debian_sha256"] = match[1].decode("ascii")
    pack(
        WORK,
        OUT,
        original,
        manifest,
        ref,
        args,
        files,
        "v0.29 development candidate with pinned Debian install and fixed USB kit layout",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zig", default="zig")
    build(parser.parse_args().zig)
