"""The Head only manages a switch and a public server name."""

import hashlib
import json
import ssl
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import serverctl
import web_trust


class DashboardSetup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.profile = Path(folder.name) / "profile"
        serverctl.provision(self.profile, Path(folder.name) / "kit", "192.168.0.6")
        self.client = serverctl.Client(self.profile)
        self.client.request = Mock(return_value={"output": "ok"})
        self.enterContext(patch("builtins.print"))

    def test_ip_checks_the_body_first(self):
        with patch("builtins.print") as output:
            serverctl.dashboard_command(self.client, "ip")
            output.assert_called_once_with("192.168.0.6")
            self.client.request.assert_called_once_with("dashboard", timeout=5)
            output.reset_mock()
            self.client.request.side_effect = ConnectionError()
            with self.assertRaisesRegex(ValueError, "last address"):
                serverctl.dashboard_command(self.client, "ip")
            output.assert_not_called()

    def test_enable_retries_name_only(self):
        self.client.request.side_effect = [
            {"output": "disabled"},
            {"output": "ok"},
            {"output": "http-active"},
        ]
        self.client.endpoint.update(name="a01", renewable=True, console_ca="old")
        with patch("builtins.input", side_effect=["bad.name", "A01"]) as prompt:
            serverctl.dashboard_command(self.client, "web-enable")
        self.assertEqual(prompt.call_count, 2)
        self.client.request.assert_any_call("web-enable", "a01")
        saved = json.loads((self.profile / "endpoint.json").read_text())
        self.assertNotIn("renewable", saved)
        self.assertEqual(saved["console_ca"], "old")
        self.assertEqual(saved["name"], "a01")

    def test_old_manager_never_gets_enable(self):
        self.client.request.return_value = {"output": "active"}
        with self.assertRaisesRegex(ValueError, "Update"):
            serverctl.dashboard_command(self.client, "web-enable", "test")
        self.client.request.assert_called_once_with("web-status")

    def test_open_only_after_management_confirmation(self):
        with patch("serverctl.subprocess.Popen") as launch:
            for status in ("active", "disabled", "setup"):
                self.client.request.return_value = {"output": status}
                with self.assertRaises(ValueError):
                    serverctl.dashboard_command(self.client, "web-open")
            launch.assert_not_called()
            self.client.request.return_value = {"output": "http-active"}
            serverctl.dashboard_command(self.client, "web-open")
            launch.assert_called_once_with(
                ["xdg-open", "http://192.168.0.6/"], start_new_session=True
            )

    def test_error_preserves_metadata(self):
        self.client.request.return_value = {"error": "offline"}
        with self.assertRaisesRegex(ValueError, "offline"):
            serverctl.dashboard_command(self.client, "web-enable", "atlas")
        self.assertEqual(self.client.endpoint, serverctl.Client(self.profile).endpoint)

    def test_legacy_trust_removal_matches_exact_certificate(self):
        pem = subprocess.check_output(
            [
                "openssl",
                "req",
                "-new",
                "-x509",
                "-newkey",
                "ed25519",
                "-noenc",
                "-keyout",
                self.profile / "legacy.key",
                "-subj",
                "/CN=legacy",
            ]
        )
        der = ssl.PEM_cert_to_DER_cert(pem.decode())
        digest = hashlib.sha256(der).hexdigest()
        ca = self.profile / f"console-{digest[:16]}.crt"
        ca.write_bytes(pem)
        ca.chmod(0o600)
        self.client.endpoint["console_ca"] = ca.name
        with (
            patch("web_trust.remove_system", side_effect=PermissionError) as system,
            patch("web_trust.remove_nss") as nss,
            patch("web_trust.nss_paths", return_value=[]),
        ):
            with self.assertRaises(PermissionError):
                web_trust.remove(self.client)
            system.assert_called_once_with(pem, der, "dullahan-" + digest)
            nss.assert_called_once_with(
                self.profile / ("firefox-" + ca.stem), ca.stem, der
            )
            ca.write_bytes(pem + pem)
            with self.assertRaises(ValueError):
                web_trust.remove(self.client)
            self.assertEqual(system.call_count, 1)
