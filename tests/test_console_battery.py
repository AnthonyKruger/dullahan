"""Battery telemetry from the paired operator, independent of the Debian API."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import serverctl

try:
    import PySide6
except ModuleNotFoundError:
    PySide6 = None
else:
    import battery


SAMPLE = """now=1459 soc=97.50 usb=0 disabled=1 reason=unplugged
t=1457 uA=-102800 estimated_percent=97.50 assumed_mAh=2946
estimated_percent=97.50 anchor=usb-rest assumed_mAh=2946 runtime_min=1593 confidence=low
uptime_s=1457
mtktsbattery mC=31000 mode=enabled
mtktscpu mC=32300 mode=enabled
uptime=1461
.
"""


@unittest.skipUnless(PySide6, "PySide6 is optional")
class BatteryTests(unittest.TestCase):
    def test_unplugged(self):
        self.assertEqual(battery.parse(SAMPLE), {
            "state": "On battery", "time": 1457, "temp": "31.0 °C",
            "charge": 97.5, "runtime": "26h 33m",
        })

    def test_no_runtime_on_usb(self):
        for flag, label in (("0", "enabled"), ("1", "paused")):
            data = battery.parse(SAMPLE.replace("usb=0 disabled=1", f"usb=1 disabled={flag}"))
            self.assertEqual(data["state"], "USB · Charging " + label)
            self.assertEqual(data["charge"], 97.5)
            self.assertNotIn("runtime", data)

    def test_freshness_is_independent(self):
        for timestamp in ("unknown", "1448", "1462"):
            data = battery.parse(SAMPLE.replace("now=1459", "now=" + timestamp))
            self.assertEqual(data["state"], "Power unknown")
            self.assertNotIn("runtime", data)
            self.assertEqual(data["charge"], 97.5)
            data = battery.parse(SAMPLE.replace("t=1457", "t=" + timestamp))
            self.assertNotIn("charge", data)
            self.assertNotIn("runtime", data)
            self.assertEqual(data["temp"], "31.0 °C")
            data = battery.parse(SAMPLE.replace("uptime_s=1457", "uptime_s=" + timestamp))
            self.assertNotIn("temp", data)
            self.assertIn("runtime", data)

    def test_invalid_or_unmatched_readings(self):
        for value in ("unknown", "-1.0", "100.01"):
            data = battery.parse(SAMPLE.replace("97.50", value))
            self.assertNotIn("charge", data)
            self.assertNotIn("runtime", data)
        self.assertNotIn("temp", battery.parse(SAMPLE.replace("31000", "-127000")))
        for edit in (SAMPLE.replace("1593", "unknown"), SAMPLE.replace("97.50 anchor", "97.51 anchor")):
            self.assertNotIn("runtime", battery.parse(edit))

    def test_only_matching_paired_operator(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(serverctl, "HOME", Path(tmp) / "servers"):
            client = SimpleNamespace(profile=serverctl.HOME / "vm", address="192.168.1.3")
            self.assertIsNone(battery.operator(client))
            profile = client.profile = serverctl.HOME / ("head-" + "a" * 24)
            owner = Path(tmp) / "v0.6" / profile.name
            for directory in (owner, profile):
                directory.mkdir(mode=0o700, parents=True)
            (profile / "head").symlink_to(owner / "client")
            for file in (owner / "client", owner / "client.pub", profile / "head.pub", owner / "known_hosts"):
                file.touch(mode=0o600)
            pin = b"dullahan-body ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + b"A" * 43 + b"\n"
            (owner / "known_hosts").write_bytes(pin)
            args = battery.operator(client)
            self.assertIn("BatchMode=yes", args)
            self.assertIn("StrictHostKeyChecking=yes", args)
            self.assertIn("UserKnownHostsFile=" + str(owner / "known_hosts"), args)
            self.assertEqual(args[-2], "operator@192.168.1.3")
            client.address = "203.0.113.1"
            self.assertRaises(ValueError, battery.operator, client)
            client.address = "192.168.1.3"
            (owner / "known_hosts").write_bytes(pin * 2)
            self.assertRaises(ValueError, battery.operator, client)
            (owner / "known_hosts").write_bytes(pin)
            (profile / "head.pub").write_bytes(b"different")
            self.assertRaises(ValueError, battery.operator, client)
