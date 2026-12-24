"""Run the real recorder against a temporary sample directory."""
from pathlib import Path
import csv
import subprocess
import tempfile
import time

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    binary = root / "recorder"
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    f'-DRUN="{root}/"', Path(__file__).with_name("metrics.c"),
                    "-o", binary], check=True)

    def run(*args, code=0):
        cmd = subprocess.run([binary, *args], capture_output=True, text=True)
        assert cmd.returncode == code, cmd
        return cmd.stdout.strip()

    def record():
        proc = subprocess.Popen([binary, "record"])
        try:
            time.sleep(0.15)
            assert proc.poll() is None
            run("record", code=1)
        finally:
            proc.terminate()
            proc.wait()

    assert run("hours") == "24"
    for value in ("-1", "1h", "169", "", "999999999999999999999"):
        run("retain", value, code=2)
    run("retain", "168")
    assert run("hours") == "168"
    t = int(time.clock_gettime(time.CLOCK_BOOTTIME))
    (root / "hwd.history").write_text(
        f"uptime_s={t}\nmtktscpu mC=31000 mode=enabled\n"
        "mtktscharger2 mC=28000 mode=enabled\n"
        "battery tenths_C=278 uV=4331000 uA=-600 percent=invalid(-1)\n"
        "uptime_s=5\nmtktscpu mC=50000 mode=enabled\n")
    (root / "gauge.history").write_text(f"t={t} gaps=0 net_mAh=-0.1 estimated_percent=unknown assumed_mAh=2946\n")
    (root / "charge.status").write_text(f"now={t} soc=-1 usb=1 disabled=1 reason=gauge-invalid\n")
    record()
    rows = list(csv.DictReader(run("export", "1").splitlines()))
    assert len(rows) == 1
    row = rows[0]
    assert row["cpu_mC"] == "31000" and row["charger2_mC"] == "28000"
    assert not row["charger_mC"] and not row["estimated_percent"]
    assert row["current_uA"] == "-600" and row["net_mAh"] == "-0.1"
    assert row["reason"] == "gauge-invalid" and row["usb"] == "1"
    if t > 7200:
        old = root / "metrics" / f"{t//3600-2}.csv"
        old.write_text(f"{t-7200},old\n")
        assert "old" in run("export") and "old" not in run("export", "1")
        run("retain", "1")
        record()
        assert not old.exists()
    run("retain", "0")
    record()
    assert not list((root/"metrics").iterdir())
    assert len(run("export").splitlines()) == 1
    print("PASS retention, CSV fields, newest sample, single writer, expiry and opt-out")
