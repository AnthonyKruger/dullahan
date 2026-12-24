import csv
import json
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import body_monitor as monitor
from soak_report import summarize


class Observer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "samples.csv"
        with self.log.open("x") as f:
            csv.writer(f).writerow(monitor.FIELDS)
        self.log.chmod(0o600)
        self.state = {
            "started_utc": monitor.stamp(0),
            "scheduled_end_utc": monitor.stamp(90),
            "starts": 1,
            "samples": 0,
        }
        monitor.publish(self.root, self.state)

    def append(self, t, **fields):
        with self.log.open("a") as f:
            csv.DictWriter(f, monitor.FIELDS).writerow(
                {"utc": monitor.stamp(t), **fields}
            )

    def test_restart_after_crash(self):
        self.append(1, discovery="verified", nginx_ok=1)
        with self.log.open("ab") as f:
            f.write(b"partial")
        with patch.object(monitor, "sample") as probe:
            monitor.run(self.root)
            probe.assert_not_called()
        saved = json.loads((self.root / "status.json").read_text())
        self.assertEqual(saved["scheduled_end_utc"], self.state["scheduled_end_utc"])
        self.assertEqual(
            (saved["samples"], saved["state"], saved["starts"]), (1, "ended", 2)
        )
        self.assertNotIn(b"partial", self.log.read_bytes())
        self.assertEqual(
            summarize(self.root, datetime.now(UTC))["coverage"], "incomplete"
        )

    def test_missing_rows_rejected(self):
        monitor.publish(self.root, self.state | {"samples": 1})
        with self.assertRaisesRegex(ValueError, "Missing durable"):
            monitor.run(self.root)

    def test_missing_offer_no_http(self):
        with (
            patch.object(monitor, "locate", return_value=None),
            patch.object(monitor, "probe_http") as probe,
        ):
            row, prior = monitor.sample(None, "old")
            probe.assert_not_called()
            self.assertEqual(prior, "old")
            self.assertNotIn("nginx_ok", row)

    def test_new_address(self):
        def answer(addr, source, port, path):
            self.assertEqual((addr, source), ("new", "local"))
            if port == 8080:
                return 200, 12, b"", "nginx/1", ""
            sample = {
                "Time": time.time(),
                "Power": {"Source": "Charging paused", "Temperature": 24, "Charge": 53},
            }
            return (
                200,
                35,
                json.dumps({"Uptime": 23, "History": [sample]}).encode(),
                "",
                "",
            )

        with (
            patch.object(monitor, "locate", return_value=("new", "local")),
            patch.object(monitor, "probe_http", side_effect=answer),
        ):
            row, address = monitor.sample(None, "old")
            self.assertEqual(
                (row["discovery"], address, row["nginx_ok"], row["body_uptime_s"]),
                ("rediscovered", "new", 1, 23),
            )
            self.assertNotIn("new", str(row))

    def test_invalid_dashboard(self):
        with (
            patch.object(monitor, "locate", return_value=("x", "y")),
            patch.object(
                monitor,
                "probe_http",
                return_value=(200, 1, b"not telemetry", "nginx", ""),
            ),
        ):
            row, _ = monitor.sample(None, "x")
            self.assertEqual(row["nginx_ok"], 1)
            self.assertEqual(row["dashboard_error"], "invalid-or-stale")
            self.assertNotIn("body_uptime_s", row)
        with self.assertRaises(ValueError):
            monitor.telemetry(b'{"Uptime":1,"History":[{"Time":1}]}', 100)

    def test_unknown_is_not_outage(self):
        self.append(1, discovery="verified", nginx_ok=0)
        self.append(31, discovery="no-offer")
        self.append(
            61,
            discovery="rediscovered",
            nginx_ok=0,
            dashboard_http=200,
            body_uptime_s=50,
        )
        monitor.publish(self.root, self.state | {"samples": 3})
        r = summarize(self.root, datetime.now(UTC))
        self.assertEqual(r["coverage"], "incomplete")
        self.assertEqual(
            (
                r["missed_http_samples"],
                r["discovery_unknown"],
                r["rediscoveries"],
                r["both_http_failed"],
                r["longest_failure_run_samples"],
            ),
            (2, 1, 1, 1, 1),
        )

    def test_ready(self):
        monitor.publish(self.root, {"state": "ready", "samples": 0})
        self.assertEqual(
            summarize(self.root, datetime.now(UTC))["coverage"], "not started"
        )

    def test_same_lan_fallback(self):
        import ipaddress

        local = ipaddress.IPv4Interface("192.168.1.8/24")
        with (
            patch.object(monitor.discovery, "Pair"),
            patch.object(monitor.discovery, "interfaces", return_value=[local]),
            patch.object(monitor.socket, "socket"),
            patch.object(
                monitor.discovery, "exchange", side_effect=[None, "192.168.1.9"]
            ) as exchange,
        ):
            self.assertIsNone(monitor.locate(None, "192.168.2.4"))
            self.assertEqual(
                monitor.locate(None, "192.168.1.4"), ("192.168.1.9", "192.168.1.8")
            )
            self.assertEqual(
                [c.args[3] for c in exchange.call_args_list],
                ["192.168.1.4", "192.168.1.255"],
            )
            self.assertTrue(
                all(c.kwargs["observe_only"] for c in exchange.call_args_list)
            )

    def test_empty(self):
        self.assertEqual(
            summarize(self.root, datetime.now(UTC))["coverage"], "incomplete"
        )
