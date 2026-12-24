"""Build the v0.12 boot image from the pinned v0.11 boot B image."""

import json
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT / "build/v0.12"
OUT = ROOT / "output/v0.12"


def build():
    ref = WORK / "reference"
    for path in (ref, OUT):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.11.json").read_text())
    original = ROOT / "output/v0.11/dullahan-v0.11-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.11 boot image")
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
        sp.run(["sh", "-n"], input=data, check=True)
        files[name] = file(name, data)

    for source in ("control", "launch", "usb-gate"):
        put("lib/v010-" + source, (ROOT / "server" / source).read_bytes())

    # Only a failed automatic sample is transient. Explicit shutdown,
    # disconnect, forget and owner revocation still tear down services.
    policy = "lib/v08-bin-network"
    put(
        policy,
        replace(
            files[policy].data,
            b"if ! address; then\n        /bin/server-control pause",
            b"if ! address; then\n        /bin/server-control isolate",
        ),
    )
    pack(
        WORK,
        OUT,
        original,
        manifest,
        ref,
        args,
        files,
        "v0.12 development server, see docs/v0.12.md for the RH3 trial",
    )


if __name__ == "__main__":
    build()
