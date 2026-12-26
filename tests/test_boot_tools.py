"""The image builder must only execute reviewed inputs."""

import gzip
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_image as builder
import build_v04


class BootTools(unittest.TestCase):
    def test_historical_binaries_rejected_before_parsing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            target = root / "build/storage/ram-tools.tgz"
            target.parent.mkdir(parents=True)
            target.write_bytes(gzip.compress(b"wrong archive"))
            with (
                patch.object(build_v04, "ROOT", root),
                self.assertRaisesRegex(ValueError, "storage tools"),
            ):
                build_v04.storage_tools()
            with (
                patch.object(builder, "BUSYBOX", target),
                self.assertRaisesRegex(ValueError, "Unexpected BusyBox"),
            ):
                builder.base_entries()

    def test_verify_dependencies_before_execution(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "gki").mkdir()
            tools = {}
            for name in builder.AOSP_TOOLS:
                data = b'print("ok")'
                (root / name).write_bytes(data)
                tools[name] = hashlib.sha256(data).hexdigest()
            with patch.multiple(builder, AOSP=root, AOSP_TOOLS=tools):
                with self.assertRaises(ValueError):
                    builder.run_aosp("../mkbootimg.py")
                result = builder.run_aosp("mkbootimg.py", capture_output=True)
                self.assertEqual(result.stdout, b"ok\n")
                (root / "gki/generate_gki_certificate.py").write_bytes(b"changed")
                with (
                    patch("build_image.subprocess.run") as run,
                    self.assertRaises(ValueError),
                ):
                    builder.run_aosp("mkbootimg.py")
                run.assert_not_called()
