"""Check the boot candidate's actual shell policy with deterministic uptime."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from build_v030 import file, replace, retry_policy, verify_policies


class RetryPolicy(unittest.TestCase):
    def test_both_authorities_required(self):
        base = (ROOT / "storage/head/authority").read_bytes()
        updated = base
        for old, new in retry_policy():
            updated = replace(updated, old, new)
        boot, server = "lib/authority", "lib/v08-lib-authority"
        files = {boot: file(boot, updated), server: file(server, base)}
        with self.assertRaises(ValueError):
            verify_policies(files)
        files[server] = file(server, updated)
        verify_policies(files)
        files[server] = file(server, updated.replace(b"delay=30;", b"delay=60;"))
        with self.assertRaises(ValueError):
            verify_policies(files)

    def run_gate(self, channel, count, now, *, reboot=False, command="reserve"):
        script = (ROOT / "storage/head/authority").read_bytes()
        for old, new in retry_policy():
            script = replace(script, old, new)
        boot = "a" * 36
        stamp = f"{count} 100 {'b' * 36 if reboot else boot}"
        script = script.decode().replace("$(cat /proc/sys/kernel/random/boot_id)", boot)
        script = script.replace("read -r uptime idle </proc/uptime", f"uptime={now}.50")
        return subprocess.run(
            [
                "sh",
                "-ec",
                script
                + """
save() { echo "write $auth / $recovery"; }
auth='0 0 -'
recovery='0 0 -'
if [ "$1" = recovery ]; then recovery=$2; else auth=$2; fi
"$3" "$1"
""",
                "gate",
                channel,
                stamp,
                command,
            ],
            capture_output=True,
            text=True,
        )

    def test_wait_never_writes_and_expiry_allows_one_attempt(self):
        for count, delay in enumerate(
            [0, 5, 5, 5, 30, 30, 300, 300, 1800, 1800] + [7200] * 5 + [86400]
        ):
            for channel in ("auth", "recovery"):
                for reboot in (True, False):
                    seconds = min(30, delay) if channel == "auth" else delay
                    at = seconds + (0 if reboot else 100)
                    if seconds:
                        early = self.run_gate(channel, count, at - 1, reboot=reboot)
                        self.assertEqual(
                            (early.returncode, early.stdout), (1, "WAIT 1\n")
                        )
                    check = self.run_gate(
                        channel, count, at, reboot=reboot, command="check_delay"
                    )
                    self.assertEqual((check.returncode, check.stdout), (0, ""))
                    result = self.run_gate(channel, count, at, reboot=reboot)
                    stamp = f"{min(count + 1, 15)} {at} " + "a" * 36
                    pair = (
                        f"{stamp} / 0 0 -" if channel == "auth" else f"0 0 - / {stamp}"
                    )
                    self.assertEqual(
                        (result.returncode, result.stdout), (0, f"write {pair}\n")
                    )
