"""Check the Head's wireless trust boundary and confirmation protocol."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import wireless


class Wireless(unittest.TestCase):
    def test_invalid_tag_never_downloaded(self):
        with patch("wireless.http.client.HTTPSConnection") as run:
            for tag in ("--help", "latest", "v0.23-2/anything", "v0.23-*","v0.22-3","v0.23-2","v0.23-99","v00.23-2"):
                with self.assertRaises(ValueError):
                    wireless.download(tag, Path("."))
            run.assert_not_called()

    def test_download_only_selected_pair(self):
        with tempfile.TemporaryDirectory() as tmp, patch("wireless.http.client.HTTPSConnection") as connect:
            connection = connect.return_value
            response = connection.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.getheader.return_value = "4"
            response.read.return_value = b"test"
            path = wireless.download("v1.0-1", Path(tmp))
            self.assertEqual(path.name, "dullahan-body_1.0-1_arm64.deb")
            connect.assert_called_with("updates.dullahanlinux.com", timeout=30)
            self.assertEqual([c.args for c in connection.request.call_args_list],
                             [("GET", "/releases/v1.0-1/" + path.name + suffix) for suffix in ("", ".sig")])
            for response.status, response.getheader.return_value in [(302, "4"), (200, "0"),
                                                                     (200, "5"), (200, "99999999")]:
                with self.assertRaises(ValueError):
                    wireless.download("v1.0-1", Path(tmp))

    def test_no_unsigned_wireless_cli(self):
        for flags in (
            ["--release-tag", "v0.23-2"],
            ["--wireless", "--manager-package", "body.deb", "--allow-unsigned-manager"],
        ):
            result = subprocess.run(
                [ROOT / "host/dullahan", "server", "update", *flags],
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)

    def test_signature_failure_precedes_network(self):
        client = Mock()
        with (
            patch("wireless.manager_package.read", side_effect=ValueError("signature")),
            self.assertRaisesRegex(ValueError, "signature"),
        ):
            wireless.update(client, None, Path("package"), Path("trusted"), "A" * 40)
        self.assertFalse(client.mock_calls)

    def test_launcher_mismatch(self):
        client = Mock()
        client.request.return_value = {
            "output": json.dumps({"trial": False, "enter": "other"})
        }
        with self.assertRaisesRegex(ValueError, "Launcher"):
            wireless.stage(client, "0.23-2", {"enter": b"changed"})
        client.ssh_args.assert_not_called()

    def test_unhealthy_or_wrong_candidate_not_confirmed(self):
        for actual, health in (
            ("wrong", "[uptime]\n10.00 3.00"),
            ("expected", "[uptime]\n"),
        ):
            client = Mock()
            client.request.return_value = {"output": health}
            with (
                patch("wireless.time.sleep", side_effect=[None] * 4),
                patch(
                    "wireless.status",
                    return_value={"id": "x", "trial": True, "digest": actual},
                ),
                self.assertRaises(ValueError),
            ):
                wireless.confirm(client, {"id": "x", "digest": "expected"})
            self.assertFalse(
                any(
                    c.args[0] == "update-confirm" for c in client.request.call_args_list
                )
            )

    def test_unsolicited_activation_never_reports_success(self):
        client = Mock()
        with patch("wireless.time.sleep"):
            for trial in (False, None, 0, "false"):
                client.request.return_value = {
                    "output": json.dumps({"id": "x", "trial": trial})
                }
                with self.assertRaises(ValueError):
                    wireless.confirm(client, {"id": "x"})
        self.assertTrue(all(call.args[0] == "update-status"
                            for call in client.request.call_args_list))

    def test_lost_confirmation_ack_does_not_replay(self):
        client = Mock()
        client.request.side_effect = [
            {"output": "[uptime]\n10.00 3.00"},
            ConnectionError(),
        ]
        with (
            patch("wireless.time.sleep", side_effect=[None] * 4),
            patch(
                "wireless.status",
                side_effect=[
                    ConnectionError(),
                    {"id": "x", "trial": True},
                    {"id": "x", "trial": False},
                ],
            ),
        ):
            wireless.confirm(client, {"id": "x"})
        self.assertEqual(client.request.call_count, 2)
