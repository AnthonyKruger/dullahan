"""Run with the path to a copy of the RH3 battery device tree."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time

dt = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    cmd = root / "proc/mtk_battery_cmd/current_cmd"
    path = cmd.with_name("en_power_path")
    usb = root / "sys/class/power_supply/usb/online"
    history = root / "history"
    exe = root / "gauge"
    subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2",
                    f'-DROOT="{root}"', f'-DDT_ROOT="{dt}"', f'-DHISTORY="{history}"',
                    Path(__file__).with_name("gauge.c"), "-o", exe], check=True)
    for node, value in [(cmd, "0 1"), (path, "1"), (usb, "1")]:
        node.parent.mkdir(parents=True, exist_ok=True)
        node.write_text(value + "\n")

    def check(expected, uv=3900000, ua=600, count=12, status="Not charging",
              age=0, health="Good", excursion=0):
        now = int(time.clock_gettime(time.CLOCK_BOOTTIME)) - age
        history.write_text("".join(
            f"uptime_s={now - 5*i}\nbattery tenths_C=297 uV={uv + (excursion if i == 1 else 0)} "
            f"uA={ua} percent=invalid(-1) status={status} health={health}\n"
            for i in range(count)))
        result = subprocess.run([exe], text=True, capture_output=True)
        assert result.returncode == (0 if "anchor=" in expected else 2), result
        assert expected in result.stdout, result

    check("anchor=usb-rest")
    check("anchor=usb-peak", uv=4331000)
    check("above-profile", uv=4340000)
    check("short-history", count=11)
    check("stale-or-discontinuous", age=12)
    check("missing-input-or-health", health="Overheat")
    check("unstable-voltage", excursion=11000)
    check("current-or-charger-transition", ua=-10001)
    check("battery-not-resting", status="Charging")
    check("battery-not-resting", status="Full")
    for node, value in [(cmd, "0 0"), (path, "0"), (usb, "0")]:
        old = node.read_text()
        node.write_text(value + "\n")
        check("usb-pause-unconfirmed")
        node.unlink()
        check("usb-pause-unconfirmed")
        node.write_text(old)
    usb.write_text("0\n")
    check("anchor=discharge", status="Discharging", count=6)
    check("above-profile", status="Discharging", uv=4331000)
    print("RH3 gauge checks passed")
