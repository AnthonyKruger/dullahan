"""Pass the approved Wi-Fi name to Debian without copying its credentials."""

import json
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT / "build/v0.21"
OUT = ROOT / "output/v0.21"


def build():
    ref = WORK / "reference"
    for path in (ref, OUT):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.19.json").read_text())
    original = ROOT / "output/v0.19/dullahan-v0.19-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.19 boot image")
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
    launch = replace(
        files["lib/v010-launch"].data,
        b'busybox cp "$kit/enter" "$root/run/dullahan/"\n',
        b"""busybox cp "$kit/enter" "$root/run/dullahan/"
# Only export a name from the current, paired, approved Wi-Fi profile.
busybox rm -f "$root/run/dullahan/wifi"
if [ -f /run/wifi/managed ] &&
   read -r owner ssid rest </srv/.network/profile &&
   read -r approved_head approved_ssid approved_addr <"$state/enabled" &&
   [ "$owner" = "$(cat /run/paired-head)" ] &&
   [ "$approved_head" = "$head" ] && [ "$approved_ssid" = "$ssid" ]; then
    # The 5 GHz selector prefixes the hex SSID with 5-. That tag sets the
    # channel policy, while the SSID identifies the Wi-Fi network.
    wifi_name=${ssid#5-}
    case "$wifi_name" in ''|*[!0-9a-f]*) ;; *)
        printf '%s\\n' "$wifi_name" >"$root/run/dullahan/wifi"
        busybox chmod 400 "$root/run/dullahan/wifi"
    esac
fi
unset rest
""",
    )
    control = replace(
        files["lib/v010-control"].data, b"echo body=v0.19", b"echo body=v0.21"
    )
    for name, data in (("lib/v010-launch", launch), ("lib/v010-control", control)):
        sp.run(["sh", "-n"], input=data, check=True)
        files[name] = file(name, data)
    pack(
        WORK,
        OUT,
        original,
        manifest,
        ref,
        args,
        files,
        "v0.21 RH3 development image, Wi-Fi-scoped firewall rules, see docs/build.md",
    )


if __name__ == "__main__":
    build()
