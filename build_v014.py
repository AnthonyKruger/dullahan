"""Build the console telemetry bridge and signed USB approval enrollment."""

import json
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT / "build/v0.14"
OUT = ROOT / "output/v0.14"


def build():
    ref = WORK / "reference"
    for path in (ref, OUT):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.13.json").read_text())
    original = ROOT / "output/v0.13/dullahan-v0.13-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.13 boot image")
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

    # Bind only the existing public fields. Never export the OS /run or /dev.
    launch = replace(
        files["lib/v010-launch"].data,
        b'mkdir -m 700 "$root/run/dullahan"',
        b'''mkdir -m 700 "$root/run/dullahan"
busybox mkdir -p /run/console
busybox chmod 700 /run/console
mkdir -m 700 "$root/run/console"
mount --bind /run/console "$root/run/console"
mount -o remount,bind,ro,noexec,nosuid,nodev /run/console "$root/run/console"''',
    )
    snapshot = replace(
        files["lib/v013-snapshot"].data,
        b"    sleep 5",
        b"""    if [ -d /run/console ]; then
        busybox awk '
            /^(now=|t=|estimated_percent=|uptime_s=|mtktsbattery )/ {
                printf "%s", $1
                for (i=2;i<=NF;i++)
                    if ($i ~ /^(usb|disabled|estimated_percent|runtime_min|mC)=/) printf " %s", $i
                print ""
            }
        ' /run/operator-status >/run/console-status.new &&
        busybox mv /run/console-status.new /run/console/status || :
    fi
    sleep 5""",
    )
    launch = replace(
        launch,
        b'busybox chmod 700 "$root/run/dullahan/manager"',
        b'''if [ -f "$kit/approval.pub" ] && [ ! -L "$kit/approval.pub" ]; then
    busybox cp "$kit/approval.pub" "$root/run/dullahan/approval.pub"
fi
busybox chmod 700 "$root/run/dullahan/manager"''',
    )
    put("lib/v010-launch", launch)
    # The Head includes a fresh locked verifier in the signed install bundle.
    # Only a fresh install writes it. Updates and adoption keep server state.
    install = replace(
        files["lib/v010-install"].data,
        b'    busybox mv "$3" "$pending/kit"',
        b'''    [ -s "$3/console.initial" ] && [ -f "$3/console.initial" ] && [ ! -L "$3/console.initial" ] || exit 1
    login="$pending/root/var/lib/dullahan"
    [ ! -L "$login" ] && [ ! -e "$login/console.json" ] && [ ! -L "$login/console.json" ] || exit 1
    busybox mkdir -p "$login"
    busybox chmod 700 "$login"
    busybox mv "$3/console.initial" "$login/console.json"
    busybox chmod 600 "$login/console.json"
    busybox mv "$3" "$pending/kit"''',
    )
    put("lib/v010-install", install)
    put(
        "lib/v010-usb-gate",
        (ROOT / "server/web-bind").read_bytes() + files["lib/v010-usb-gate"].data,
    )
    put("lib/v013-snapshot", snapshot)
    control = replace(
        files["lib/v010-control"].data, b"echo body=v0.13", b"echo body=v0.14"
    )
    control = replace(
        control,
        b"    server-rollback)",
        b"""    server-web-check)
        lock
        [ ! -e "$base/enabled" ] && [ ! -e "$runtime/runner" ] || exit 1
        select_kit
        if owned "$kit" && [ -e "$kit/approval.pub" ]; then exit 1; fi ;;
    server-rollback)""",
    )
    control = replace(
        control,
        b"        # An upgrade never changes the SSH or TLS pairing.",
        b"""        # Keep the enrolled signer until the Head is replaced.
        if [ -f "$kit/approval.pub" ]; then
            if [ -e "$tmp/kit/approval.pub" ]; then
                busybox cmp "$kit/approval.pub" "$tmp/kit/approval.pub" || exit 1
            fi
            busybox cp "$kit/approval.pub" "$tmp/kit/approval.pub"
        fi
        # An upgrade never changes the SSH or TLS pairing.""",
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
        "v0.14 RH3 development image, read-only console telemetry, see docs/build.md",
    )


if __name__ == "__main__":
    build()
