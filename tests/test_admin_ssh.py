"""Head transport tests with disposable profiles and no external network."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import discovery
import management
import serverctl


class Recovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.owner = root / "owner"
        self.owner.mkdir(mode=0o700)
        self.profile = root / "profile"
        serverctl.provision(self.profile, root / "kit", "192.168.0.6")
        (self.profile / "head").rename(self.owner / "client")
        (self.profile / "head").symlink_to(self.owner / "client")
        self.client = serverctl.Client(self.profile)
        self.enterContext(patch.object(discovery, "enabled", return_value=True))
        self.locate = self.enterContext(
            patch.object(
                discovery, "locate", return_value=("192.168.0.9", "192.168.0.8")
            )
        )
        self.send = self.enterContext(patch.object(management, "request"))

    def test_rediscovery_confirms_pin_before_caching(self):
        self.send.side_effect = [TimeoutError(), {"output": "http-active"}]
        with patch("builtins.print") as output:
            serverctl.dashboard_command(self.client, "web-status")
            output.assert_called_once_with("http://192.168.0.9/")
        self.locate.assert_called_once_with(True, self.owner)
        self.assertEqual(self.send.call_args.args[-2:], ("192.168.0.9", "192.168.0.8"))
        self.assertEqual(serverctl.Client(self.profile).address, "192.168.0.9")
        self.assertIn("BindAddress=192.168.0.8", self.client.shell())

    def test_reject_unconfirmed_address(self):
        self.send.side_effect = [ConnectionError(), ConnectionError()]
        with self.assertRaises(ConnectionError):
            self.client.request("dashboard")
        self.assertEqual(serverctl.Client(self.profile).address, "192.168.0.6")

    def test_never_retry_changes(self):
        self.send.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.client.request("install", "example")
        self.send.assert_called_once()
        self.locate.assert_not_called()

    def test_no_discovery_if_disabled(self):
        self.send.side_effect = ConnectionError()
        with (
            patch.object(discovery, "enabled", return_value=False),
            self.assertRaises(ConnectionError),
        ):
            self.client.request("web-status")
        self.locate.assert_not_called()

    def test_update_preserves_admin_identity(self):
        saved = (self.profile / "admin.pub").read_bytes()
        self.assertEqual(management.admin_public(self.profile), saved)
        key = self.profile / "admin"
        key.unlink()
        with self.assertRaisesRegex(ValueError, "Missing admin"):
            management.admin_public(self.profile)
        self.assertFalse(key.exists())
        self.assertEqual((self.profile / "admin.pub").read_bytes(), saved)

    def test_agent_opt_in_is_limited_to_the_paired_identity(self):
        with patch.dict(os.environ, SSH_AUTH_SOCK="/tmp/fixture", DULLAHAN_USE_SSH_AGENT="0"):
            self.assertIn("IdentityAgent=none", self.client.shell())
            os.environ["DULLAHAN_USE_SSH_AGENT"] = "1"
            operator = serverctl.head_identity.operator_args(self.profile, "192.168.0.6")
            for args in (operator, self.client.shell(), self.client.shell(sftp=True)):
                self.assertIn("IdentityAgent=SSH_AUTH_SOCK", args)
                self.assertIn("IdentitiesOnly=yes", args)
                self.assertIn("ForwardAgent=no", args)
                self.assertIn("StrictHostKeyChecking=yes", args)
            for args in (self.client.ssh_args("admin"), self.client.admin_terminal()):
                self.assertIn("IdentityAgent=none", args)
            del os.environ["SSH_AUTH_SOCK"]
            self.assertIn("IdentityAgent=none", self.client.shell())

    def test_separate_keys_no_certificate(self):
        self.assertNotIn(
            "api", json.loads((self.profile / "endpoint.json").read_text())
        )
        self.assertFalse(list(self.profile.glob("*.crt")))
        self.assertIn(str(self.profile / "admin"), self.client.ssh_args("admin"))
        self.assertNotIn(str(self.profile / "admin"), self.client.shell())

    def test_debian_terminal_uses_paired_admin_key_and_pty(self):
        cmd = self.client.admin_terminal()
        self.assertEqual(cmd[-2:], ["-tt", "debian@192.168.0.6"])
        self.assertIn(str(self.profile / "admin"), cmd)
        self.assertNotIn(str(self.profile / "head"), cmd)
        self.assertIn("StrictHostKeyChecking=yes", cmd)
        self.assertIn("ClearAllForwardings=yes", cmd)
        self.assertNotIn("-s", cmd)

    def test_untrusted_endpoint_or_pin_refused(self):
        path = self.profile / "endpoint.json"
        for addr, port in (("8.8.8.8", 22), ("192.168.0.6", 0), ("127.0.0.1", True)):
            path.write_text(json.dumps({"address": addr, "ssh": port}))
            with self.assertRaises(ValueError):
                serverctl.Client(self.profile)
        path.unlink()
        path.symlink_to(self.profile / "head.pub")
        with self.assertRaises(ValueError):
            serverctl.Client(self.profile)
        (self.profile / "known_hosts").chmod(0o666)
        with self.assertRaises(ValueError):
            self.client.shell()
