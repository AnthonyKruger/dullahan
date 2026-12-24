import json
import unittest
from unittest.mock import patch

import body_diagnostics as diagnostics
import demo


class DiagnosticTest(unittest.TestCase):
    def test_allowlist(self):
        data = {
            "output": demo.DemoClient()
            .dashboard()
            .replace("4.14.186", "4.14.186-private"),
            "services": [{"state": "failed", "name": "private unit"}],
            "secret": "private string",
        }
        result = diagnostics.summary(
            data, {"version": "0.28-1", "trial": False, "id": "private id"}
        )
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(result["failed_services"], 1)
        self.assertEqual(result["kernel"], "4.14.186")
        with self.assertRaises(ValueError):
            diagnostics.summary(data, {"version": "private", "trial": False})

    def test_no_arbitrary_metric_strings(self):
        with (
            patch.object(
                diagnostics.parse,
                "dashboard",
                return_value=(
                    {"memory": float("nan"), "disk": 1, "kernel": "unknown"},
                    None,
                ),
            ),
            self.assertRaises(ValueError),
        ):
            diagnostics.summary({"output": ""}, {"version": "0.28-1", "trial": True})
