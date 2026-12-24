import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import recovery


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "restore"
        self.archive = self.root / recovery.ARCHIVE

    def bundle(self, name="srv/files/index.html", kind=tarfile.REGTYPE):
        with tarfile.open(self.archive, "w:gz") as f:
            entry = tarfile.TarInfo(name)
            entry.type = kind
            entry.mode = 0o4755
            entry.size = 3 if kind == tarfile.REGTYPE else 0
            entry.linkname = "/tmp/untrusted" if kind == tarfile.SYMTYPE else ""
            f.addfile(entry, io.BytesIO(b"abc"))
        (self.root / recovery.CHECKSUM).write_text(
            f"{recovery.digest(self.archive)}  {recovery.ARCHIVE}\n"
        )

    def test_restore_private_and_no_overwrite(self):
        self.bundle()
        recovery.rehearse(self.root, self.out)
        p = self.out / "srv/files/index.html"
        self.assertEqual(p.read_bytes(), b"abc")
        self.assertEqual(p.stat().st_mode & 0o7777, 0o600)
        with self.assertRaises(FileExistsError):
            recovery.rehearse(self.root, self.out)
        self.assertTrue(p.is_file())

    def test_reject_links_paths_and_damage(self):
        for name, kind in [
            ("../bad", tarfile.REGTYPE),
            ("/abs", tarfile.REGTYPE),
            ("link", tarfile.SYMTYPE),
            ("fifo", tarfile.FIFOTYPE),
        ]:
            self.bundle(name, kind)
            with self.assertRaises(ValueError):
                recovery.rehearse(self.root, self.out)
            self.assertFalse(self.out.exists())
        self.bundle()
        self.archive.write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            recovery.rehearse(self.root)
        self.archive.unlink()
        self.archive.symlink_to(self.root / recovery.CHECKSUM)
        with self.assertRaisesRegex(ValueError, "regular backup"):
            recovery.check_bundle(self.root)

    def test_incomplete_stock_inventory(self):
        with self.assertRaisesRegex(ValueError, "Missing or changed"):
            recovery._stock_images(self.root)


class StockTest(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profile = self.root / "paired"
        self.profile.mkdir(mode=0o700)
        self.record = self.profile / "stock-rh3-v1.json"
        self.identity = self.enterContext(
            patch.object(recovery, "_identity", return_value="body-a")
        )
        self.images = self.enterContext(
            patch.object(
                recovery, "_stock_images", return_value={"example.img": "original"}
            )
        )

    def test_manual_first_use_and_no_replacement(self):
        with self.assertRaisesRegex(ValueError, "Register"):
            recovery.stock(self.root, self.profile)
        self.assertFalse(self.record.exists())
        recovery.stock(self.root, self.profile, register=True)
        self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)
        self.assertEqual(recovery.stock(self.root, self.profile), 1)
        self.images.return_value = {"example.img": "changed"}
        with self.assertRaisesRegex(ValueError, "differs"):
            recovery.stock(self.root, self.profile)
        with self.assertRaisesRegex(ValueError, "already registered"):
            recovery.stock(self.root, self.profile, register=True)

    def test_wrong_body_or_copied_record(self):
        recovery.stock(self.root, self.profile, register=True)
        other = self.root / "other"
        other.mkdir(mode=0o700)
        (other / self.record.name).write_bytes(self.record.read_bytes())
        (other / self.record.name).chmod(0o600)
        with self.assertRaisesRegex(ValueError, "differs"):
            recovery.stock(self.root, other)
        self.identity.return_value = "body-b"
        with self.assertRaisesRegex(ValueError, "differs"):
            recovery.stock(self.root, self.profile)

    def test_pairing_changed_mid_scan(self):
        self.identity.side_effect = ["body-a", "body-b"]
        with self.assertRaisesRegex(ValueError, "changed"):
            recovery.stock(self.root, self.profile, register=True)
        self.assertFalse(self.record.exists())

    def test_private_record_and_symlink(self):
        self.record.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            recovery.stock(self.root, self.profile, register=True)
        self.record.unlink()
        recovery.stock(self.root, self.profile, register=True)
        self.record.chmod(0o644)
        with self.assertRaises(ValueError):
            recovery.stock(self.root, self.profile)

    def test_corrupt_gpt_and_short_region(self):
        with self.assertRaisesRegex(ValueError, "partition table"):
            recovery._check_layout(bytes(32768), bytes(32768))
        img = self.root / "bad.img"
        img.write_bytes(b"short")
        with self.assertRaisesRegex(ValueError, "size"):
            recovery._read_image(img, 4194304)
