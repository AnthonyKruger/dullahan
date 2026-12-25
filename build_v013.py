"""Layer an opt-in 5 GHz profile and read-only gauge reporting onto v0.12."""

import json
import shlex
import subprocess as sp

from build_v07 import ROOT, digest, file, pack, replace, run_aosp, unpack_entries

WORK = ROOT / "build/v0.13"
OUT = ROOT / "output/v0.13"


def radio(data):
    for old, new in (
        ("d=/run/wifi\n", "d=/run/wifi\n. /lib/bands\n"),
        ('busybox awk -f "$d/list.awk"', '''busybox awk -v allowed=" $frequencies " -f /lib/channels.awk'''),
        ("list) scan;", '''list)
        if [ "${2:-}" = 5 ]; then frequencies=$five; echo band=5; fi
        scan;'''),
        ("No compatible 2.4 GHz WPA2 networks found.", "No compatible WPA2 networks on this band."),
        ("read -r hex key extra", "read -r hex key extra\n    select_band"),
        ("printf ' scan_freq=2412 2417 2422 2427 2432 2437 2442 2447 2452 2457 2462\\n}\\n'",
         '''printf ' scan_freq=%s\\n freq_list=%s\\n}\\n' "$frequencies" "$frequencies"'''),
        ("        echo 'Requesting IPv4 lease...'", """        on_band || { disconnect; echo 'Unexpected Wi-Fi frequency.'; exit 1; }
        echo 'Requesting IPv4 lease...'"""),
    ):
        data = replace(data, old.encode(), new.encode())
    return data


def policy(data):
    # The signed SSID field carries the band. The manager compares the
    # entire field, so a different band also requires a fresh server-on.
    for old, new in (
        ("valid_ssid() {", 'valid_ssid() {\n    set -- "${1#5-}"'),
        ("/bin/wifi list ;;", '/bin/wifi list "$arg" ;;'),
        ("    wifi-list)\n", """    wifi-list)
        [ -f "$d/paused" ] || [ ! -f "$file" ] || { echo 'Run wifi disconnect first.'; exit 1; }
"""),
        ("        ssid=$arg", """        [ -f "$d/paused" ] || [ ! -f "$file" ] || { echo 'Run wifi disconnect first.'; exit 1; }
        ssid=$arg"""),
        ("        join_saved\n        persist_profile", """        /bin/server-control server-off
        join_saved
        busybox rm -f "$d/previous"
        case "$ssid" in
            5-*) if [ -f "$file" ]; then
                busybox cp "$file" "$d/previous.tmp"
                busybox chmod 600 "$d/previous.tmp"
                busybox mv "$d/previous.tmp" "$d/previous"
            fi ;;
        esac
        persist_profile"""),
        ("    forget|revoke)", """    wifi-undo)
        [ -f "$d/paused" ] && [ ! -e "$d/enabled" ] || { echo 'Run wifi disconnect first.'; exit 1; }
        file=$d/previous
        profile || exit 1
        file=$dir/profile
        /bin/server-control server-off
        persist_profile
        busybox rm -f "$d/previous" "$d/retry"
        if [ "$roam" = d9- ]; then echo discovery=on; fi
        echo 'Previous profile restored. Run usb reconnect.' ;;
    forget|revoke)"""),
        ('"$file" "$dir/.pending" "$d/retry"', '"$file" "$dir/.pending" "$d/retry" "$d/previous" "$d/previous.tmp"'),
        ('    echo "profile=', '''    if [ -f "$d/previous" ]; then echo wifi_undo=yes; fi
    echo "profile='''),
    ):
        data = replace(data, old.encode(), new.encode())
    return data


HEALTH = b'''health)
        /run/hwd status
        read -r up rest </proc/uptime
        offline=0
        if [ "$(cat /sys/class/power_supply/usb/online)" = 0 ]; then offline=1; fi
        if [ -s /run/gauge.history ]; then
            busybox awk -v now="${up%.*}" -v offline="$offline" -f /lib/estimate.awk /run/gauge.history
        else echo 'estimated_percent=unknown runtime_min=unknown'; fi ;;'''


def build():
    ref = WORK / "reference"
    for path in (ref, OUT):
        path.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((ROOT / "docs/releases/v0.12.json").read_text())
    original = ROOT / "output/v0.12/dullahan-v0.12-rh3-boot.img"
    if digest(original) != manifest["artifacts"][original.name]["sha256"]:
        raise ValueError("Unexpected v0.12 boot image")
    args = shlex.split(run_aosp("unpack_bootimg.py", "--boot_img", original, "--out", ref,
                                "--format", "mkbootimg", text=True, capture_output=True).stdout)
    files = {entry.name: entry for entry in unpack_entries(ref / "ramdisk")}

    def put(name, data):
        if not name.endswith(".awk"):
            sp.run(["sh", "-n"], input=data, check=True)
        files[name] = file(name, data)

    upper = files["bin/upper"].data
    for name, source in (("bands", "wifi/bands"), ("channels.awk", "wifi/list.awk"),
                         ("estimate.awk", "hwd/estimate.awk")):
        put("lib/" + name, (ROOT / source).read_bytes())
        upper += f"""
busybox cp /lib/{name} /newroot/lib/{name}
busybox chmod 600 /newroot/lib/{name}
busybox cmp /lib/{name} /newroot/lib/{name}
""".encode()
    for name in ("snapshot", "status"):
        put("lib/v013-" + name, (ROOT / "ssh" / name).read_bytes())
        upper += f"""
busybox cp /lib/v013-{name} /newroot/run/ssh-{name}.new
busybox chmod 700 /newroot/run/ssh-{name}.new
busybox mv /newroot/run/ssh-{name}.new /newroot/run/ssh-{name}
busybox cmp /lib/v013-{name} /newroot/run/ssh-{name}
""".encode()
    put("bin/upper", upper)
    for name, transform in (("lib/v08-bin-network", policy), ("lib/v08-run-wifi-wifi", radio)):
        put(name, transform(files[name].data))
    for name, old, new in (
        ("lib/v08-lib-network-gate", b"wifi|wifi-list|", b"wifi|wifi-undo|wifi-list|"),
        ("lib/v08-bin-usb-shell", b"health) /run/hwd status ;;", HEALTH),
        ("lib/v010-control", b"echo body=v0.12", b"echo body=v0.13"),
    ):
        put(name, replace(files[name].data, old, new))
    pack(WORK, OUT, original, manifest, ref, args, files,
         "v0.13 RH3 dual-band development image, see docs/build.md")


if __name__ == "__main__":
    build()
