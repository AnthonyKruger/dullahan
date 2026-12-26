"""Exercise the Body's actual fixed-layout USB decoder with synthetic files."""

import hashlib
import io
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import server_usb


class Bundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.decoder = Path(cls.temp.name) / "unpack"
        subprocess.run(
            [
                "cc",
                "-std=c11",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                ROOT / "server/usb/unpack.c",
                "-o",
                cls.decoder,
            ],
            check=True,
        )

    def bundle(self, action):
        data = io.BytesIO()
        with (
            tempfile.TemporaryDirectory() as d,
            tarfile.open(
                fileobj=data, mode="w", format=tarfile.USTAR_FORMAT
            ) as archive,
        ):
            kit = Path(d)
            files = {"admin.pub": b"public", "enter": b"launch", "manager": b"binary"}
            if action != "update":
                files.update(
                    {"host": b"private", "host.pub": b"pub", "head.pub": b"paired"}
                )
            if action == "install":
                server_usb.add_bytes(archive, "debian.tar", b"test")
                server_usb.add_bytes(
                    archive, "digest", hashlib.sha256(b"test").hexdigest().encode()
                )
                files["console.initial"] = server_usb.DISABLED_DASHBOARD
            for name, body in files.items():
                (kit / name).write_bytes(body)
            server_usb.add_kit(archive, kit, action)
        return data.getvalue().ljust(65536, b"\0")

    def run_decoder(self, action, data, valid=False):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "bundle").write_bytes(data)
            result = subprocess.run(
                [self.decoder, "server-" + action, folder],
                capture_output=True,
                check=False,
            )
            if valid:
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((folder / "kit/manager").read_bytes(), b"binary")
                self.assertEqual((folder / "kit").stat().st_mode & 0o777, 0o700)
                self.assertEqual((folder / "kit/manager").stat().st_mode & 0o777, 0o600)
                self.assertEqual((folder / "debian.tar").exists(), action == "install")
            else:
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(list(folder.iterdir()), [folder / "bundle"])

    def test_action_specific_layouts(self):
        for action in ("install", "update", "adopt"):
            data = self.bundle(action)
            for expected in ("install", "update", "adopt"):
                with self.subTest(action=action, expected=expected):
                    self.run_decoder(expected, data, action == expected)

    def test_reject_before_writing_any_member(self):
        good = self.bundle("install")
        # Change the last entry, after the rootfs and all other kit records.
        with tarfile.open(fileobj=io.BytesIO(good)) as archive:
            last = archive.getmember("kit/manager")
        off = last.offset
        for field, value in (
            ("name", "kit/admin.pub"),
            ("name", "../other"),
            ("name", "/absolute"),
            ("name", "kit/extra"),
            ("type", tarfile.SYMTYPE),
            ("type", tarfile.LNKTYPE),
            ("type", tarfile.FIFOTYPE),
            ("type", tarfile.CHRTYPE),
            ("type", tarfile.DIRTYPE),
            ("type", tarfile.XHDTYPE),
            ("type", tarfile.GNUTYPE_LONGNAME),
            ("mode", 0o4755),
            ("uid", 1),
            ("size", 0),
            ("size", (12 << 20) + 1),
        ):
            with self.subTest(field=field, value=value):
                member = tarfile.TarInfo(last.name)
                member.mode, member.size = last.mode, last.size
                setattr(member, field, value)
                raw = member.tobuf(tarfile.USTAR_FORMAT)
                self.run_decoder("install", good[:off] + raw + good[off + 512 :])
        for pos in (off + 148, last.offset_data + last.size, len(good) - 1):
            changed = bytearray(good)
            changed[pos] ^= 1
            self.run_decoder("install", changed)
        self.run_decoder("install", good[:-512])
        self.run_decoder("install", good + bytes(65536))
