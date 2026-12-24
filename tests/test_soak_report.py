import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from soak_report import summarize


class Coverage(unittest.TestCase):
    def test_stale_running_flag_and_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "status.json").write_text(
                '{"state":"running","samples":2,"started_utc":"2026-01-01T00:00:00Z","scheduled_end_utc":"2026-01-01T00:03:00Z"}'
            )
            now = datetime(2026, 1, 1, 1, tzinfo=timezone.utc)
            path = root / "samples.csv"
            header = "utc,body_uptime_s,nginx_ok\n2026-01-01T00:00:00Z,100,1\n"
            path.write_text(header + "2026-01-01T00:00:30Z,130,1\n")
            result = summarize(root, now)
            self.assertEqual(result["coverage"], "incomplete")
            self.assertEqual(result["unobserved_tail_seconds"], 150)
            path.write_text(header + "2026-01-01T00:03:00Z,10,0\n")
            result = summarize(root, now)
            self.assertEqual(result["internal_gaps"], 1)
            self.assertEqual(result["observed_uptime_resets"], 1)
            self.assertEqual(result["missed_http_samples"], 1)
