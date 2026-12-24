"""Verify GUI handoff and profile isolation without a live phone."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import maintenance as m


class Maintenance(unittest.TestCase):
    def setUp(self):
        self.client = Mock(spec=m.serverctl.Client)
        self.client.profile = Path("/tmp/fixture")
        self.payload = json.dumps({"package": "/tmp/test.deb", "folder": "/tmp/bundle"})

    def test_demo_never_transfers(self):
        with patch.object(m.wireless, "update") as send:
            with self.assertRaisesRegex(ValueError, "Demo"):
                m.execute(object(), "signed-update", self.payload)
            send.assert_not_called()

    def test_stock_actions_only_use_selected_profile(self):
        with patch.object(m.recovery, "stock", return_value=38) as check:
            for action in ("register-stock", "check-stock"):
                m.execute(self.client, action, self.payload)
                check.assert_called_with(
                    Path("/tmp/bundle"),
                    self.client.profile,
                    register=action == "register-stock",
                )
                with self.assertRaisesRegex(ValueError, "Demo"):
                    m.execute(object(), action, self.payload)

    def test_wrong_profile(self):
        with (
            patch.object(m.wireless, "paired_profile", return_value=Path("/tmp/other")),
            patch.object(m.subprocess, "run") as invoke,
        ):
            for action in ("signed-update", "save-backup", "stage-restore"):
                with self.assertRaisesRegex(ValueError, "enrolled"):
                    m.execute(self.client, action, self.payload)
            invoke.assert_not_called()

    def test_trust_anchor_and_exact_profile(self):
        with (
            patch.object(
                m.wireless, "paired_profile", return_value=self.client.profile
            ),
            patch.object(m.wireless, "update") as send,
        ):
            m.execute(self.client, "signed-update", self.payload)
            send.assert_called_once_with(
                self.client,
                None,
                Path("/tmp/test.deb"),
                m.ROOT / "packaging/repositories/release.gpg",
                m.PRIMARY,
            )

    def test_no_staging_after_failed_verification(self):
        with (
            patch.object(
                m.wireless, "paired_profile", return_value=self.client.profile
            ),
            patch.object(m.recovery, "rehearse", side_effect=ValueError("damaged")),
            patch.object(m.subprocess, "run") as run,
        ):
            with self.assertRaisesRegex(ValueError, "damaged"):
                m.execute(self.client, "stage-restore", self.payload)
            run.assert_not_called()

    def test_installer_rejects_manifest_from_artifact_directory(self):
        import installer

        with (
            tempfile.TemporaryDirectory() as d,
            patch("os.isatty", return_value=True),
            patch("resource.setrlimit"),
            patch("warnings.simplefilter"),
        ):
            root = Path(d)
            kit = root / "output/v0.6/installer"
            kit.mkdir(parents=True)
            manifest = root / "docs/releases/v0.6-installer.sha256"
            manifest.parent.mkdir(parents=True)
            for name in ("launch", "bundle.tgz"):
                (kit / name).write_bytes(b"changed")
            manifest.write_text(
                "".join(
                    f"{m.recovery.digest(kit / n)}  {n}\n"
                    for n in ("launch", "bundle.tgz")
                )
            )
            command = Mock()
            with self.assertRaisesRegex(ValueError, "Unverified"):
                installer.install(None, root, command, None, None, None, True, "v0.6")
            command.assert_not_called()
