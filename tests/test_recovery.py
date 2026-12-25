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


class StockLayoutTest(unittest.TestCase):
    def tables(self, change_size=False):
        import csv
        import struct
        import zlib

        entries = bytearray(16384)
        with recovery.PINS.with_name("live-partition-table.csv").open() as stream:
            for i, row in enumerate(csv.DictReader(stream)):
                start = int(row["start_bytes"]) // 4096
                count = int(row["size_bytes"]) // 4096
                if i == 1 and change_size:
                    count -= 1
                struct.pack_into(
                    "<16s16sQQQ72s",
                    entries,
                    128 * i,
                    b"fixture-type",
                    i.to_bytes(16, "little"),
                    start,
                    start + count - 1,
                    0,
                    row["partition"].encode("utf-16-le"),
                )
        result = []
        for offset, start, current, other, lba in [
            (4096, 8192, 1, 31240191, 2),
            (28672, 0, 31240191, 1, 31240184),
        ]:
            table = bytearray(32768)
            table[start : start + len(entries)] = entries
            struct.pack_into(
                "<8sIIIIQQQQ16sQIII",
                table,
                offset,
                b"EFI PART",
                65536,
                92,
                0,
                0,
                current,
                other,
                34,
                31240183,
                b"sample disk",
                lba,
                128,
                128,
                zlib.crc32(entries),
            )
            struct.pack_into(
                "<I", table, offset + 16, zlib.crc32(table[offset : offset + 92])
            )
            result.append(table)
        return result

    def test_layout_crc_and_consistency(self):
        primary, secondary = self.tables()
        recovery._check_layout(primary, secondary)
        primary[4096 + 56] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            recovery._check_layout(primary, secondary)
        primary[4096 + 56] ^= 1
        secondary[16] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            recovery._check_layout(primary, secondary)
        modified, backup = self.tables(change_size=True)
        with self.assertRaisesRegex(ValueError, "disagree"):
            recovery._check_layout(primary, backup)
        with self.assertRaisesRegex(ValueError, "layout"):
            recovery._check_layout(modified, backup)
