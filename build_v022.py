"""Build the RH3 charge recheck image from the tested v0.21 boot image."""

import argparse
import json
import shlex
import subprocess

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT / "build/v0.22"
OUT = ROOT / "output/v0.22"


def build(zig):
    reference = WORK / "reference"
    for directory in (reference, OUT):
        directory.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.21.json").read_text())
    original = ROOT / "output/v0.21/dullahan-v0.21-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.21 boot image")
    args = shlex.split(
        run_aosp(
            "unpack_bootimg.py",
            "--boot_img",
            original,
            "--out",
            reference,
            "--format",
            "mkbootimg",
            text=True,
            capture_output=True,
        ).stdout
    )
    files = {entry.name: entry for entry in unpack_entries(reference / "ramdisk")}
    controller = WORK / "charge"
    subprocess.run(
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
            ROOT / "hwd/charge.c",
            "-o",
            controller,
        ],
        check=True,
    )
    if "run/charge" not in files:
        raise ValueError("v0.21 ramdisk lacks the charge controller")
    files["run/charge"] = file("run/charge", controller.read_bytes())
    name = "lib/v010-control"
    control = replace(files[name].data, b"echo body=v0.21", b"echo body=v0.22")
    subprocess.run(["sh", "-n"], input=control, check=True)
    files[name] = file(name, control)
    pack(
        WORK,
        OUT,
        original,
        manifest,
        reference,
        args,
        files,
        "v0.22 RH3 development image with the charging recheck, see docs/build.md",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zig", default="zig")
    build(parser.parse_args().zig)
