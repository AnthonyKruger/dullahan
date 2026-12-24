"""Offline recovery checks. Never execute or install restored content."""

import csv
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import tarfile
import tempfile
import zlib
from pathlib import Path

ARCHIVE = "workload.tar.gz"
CHECKSUM = ARCHIVE + ".sha256"
PINS = Path(__file__).resolve().parents[1] / "docs/SHA256SUMS"


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _read_image(path, size=None):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or changed reference image {path.name}")
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or (size and info.st_size != size):
            raise ValueError(f"Invalid image type or size: {path.name}")
        if size:
            data = f.read(size + 1)
            if len(data) != size:
                raise ValueError("Image changed during verification")
            return data
        return hashlib.file_digest(f, "sha256").hexdigest()


def _check_layout(primary, secondary):
    """Compare both RH3 GPT copies and layout without pinning partition GUIDs."""
    arrays = []
    for data, offset, start, current, other in (
        (primary, 4096, 8192, 1, 31240191),
        (secondary, 28672, 0, 31240191, 1),
    ):
        header = bytearray(data[offset : offset + 92])
        crc = struct.unpack_from("<I", header, 16)[0]
        header[16:20] = bytes(4)
        entries = data[start : start + 16384]
        table_lba = 2 if current == 1 else 31240184
        if (
            header[:8] != b"EFI PART"
            or struct.unpack_from("<I", header, 12)[0] != 92
            or zlib.crc32(header) != crc
            or struct.unpack_from("<QQ", header, 24) != (current, other)
            or struct.unpack_from("<QIII", header, 72)
            != (table_lba, 128, 128, zlib.crc32(entries))
        ):
            raise ValueError("Invalid RH3 partition table or CRC")
        arrays.append((header[56:72], entries))
    if arrays[0] != arrays[1]:
        raise ValueError("Partition table copies disagree")
    layout = []
    for pos in range(0, len(entries), 128):
        row = entries[pos : pos + 128]
        if row[:16] != bytes(16):
            first, last = struct.unpack_from("<QQ", row, 32)
            layout.append(
                (
                    row[56:].decode("utf-16-le").rstrip("\0"),
                    first * 4096,
                    (last - first + 1) * 4096,
                )
            )
    with PINS.with_name("live-partition-table.csv").open() as f:
        expected = [
            (r["partition"], int(r["start_bytes"]), int(r["size_bytes"]))
            for r in csv.DictReader(f)
        ]
    if len(expected) != 52 or sorted(layout) != sorted(expected):
        raise ValueError("Unexpected RH3 partition layout")


def _stock_images(directory):
    if directory.is_symlink() or (directory / "boot-regions").is_symlink():
        raise ValueError("Use the original backup directory")
    files = {}
    for row in PINS.read_text().splitlines():
        sha, name = row.split()
        if (
            name in files
            or not re.fullmatch(r"[a-zA-Z0-9_-]+\.img", name)
            or not re.fullmatch("[0-9a-f]{64}", sha)
        ):
            raise ValueError("Invalid RH3 firmware inventory")
        files[name] = sha
    if len(files) != 34:
        raise ValueError("Incomplete RH3 firmware inventory")
    for name, sha in files.items():
        if _read_image(directory / name) != sha:
            raise ValueError(f"Missing or changed reference image {name}")
    boot = directory / "boot-regions"
    tables = []
    for name in (
        "gpt-primary.img",
        "gpt-secondary.img",
        "ufs-boot-lu0.img",
        "ufs-boot-lu1.img",
    ):
        gpt = name.startswith("gpt-")
        data = _read_image(boot / name, 32768 if gpt else 4194304)
        if gpt:
            tables.append(data)
        files["boot-regions/" + name] = hashlib.sha256(data).hexdigest()
    _check_layout(*tables)
    return files


def _identity(profile):
    import head_identity
    import ownership
    import wireless

    if wireless.paired_profile(profile.name) != profile:
        raise ValueError("Select a fully enrolled Body")
    key = head_identity.read_pin(ownership.ROOT / profile.name)
    return hashlib.sha256(key).hexdigest()


def stock(directory, profile, *, register=False):
    """Pin a trusted first backup once. Verification never learns new hashes."""
    import head_identity

    identity = _identity(profile)
    record = profile / "stock-rh3-v1.json"
    if register:
        if os.path.lexists(record):
            raise ValueError("Stock backup already registered. Use Verify files.")
    else:
        if not record.exists():
            raise ValueError("Register the trusted original stock backup first")
        head_identity.check(record)
        if record.stat().st_size > 8192:
            raise ValueError("Invalid stock backup record")
        saved = record.read_bytes()
    files = _stock_images(directory)
    raw = (
        json.dumps(
            {"version": 1, "profile": profile.name, "body": identity, "files": files},
            sort_keys=True,
        ).encode()
        + b"\n"
    )
    if _identity(profile) != identity:
        raise ValueError("Body pairing changed during verification")
    if register:
        with tempfile.NamedTemporaryFile(dir=profile, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
                os.link(tmp, record)
            finally:
                tmp.unlink()
    elif raw != saved:
        raise ValueError("Backup or paired Body differs from the registered original")
    return len(files)


def check_bundle(bundle):
    if bundle.is_symlink() or not bundle.is_dir():
        raise ValueError("Use a workload bundle directory")
    for path in (bundle / ARCHIVE, bundle / CHECKSUM):
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Expected regular backup files")
    if (bundle / CHECKSUM).stat().st_size > 256:
        raise ValueError("Invalid checksum record")
    expected = (bundle / CHECKSUM).read_text()
    if expected != f"{digest(bundle / ARCHIVE)}  {ARCHIVE}\n":
        raise ValueError("backup checksum mismatch")
    return expected


def rehearse(bundle, destination=None):
    """Read the checked archive through a stable descriptor. Accept plain data only."""
    expected = check_bundle(bundle)
    created = False
    seen = set()
    count = size = 0
    try:
        with (bundle / ARCHIVE).open("rb") as source:
            if (
                expected
                != f"{hashlib.file_digest(source, 'sha256').hexdigest()}  {ARCHIVE}\n"
            ):
                raise ValueError("Backup changed during verification")
            source.seek(0)
            if destination is not None:
                destination.mkdir(mode=0o700)
                created = True
            with tarfile.open(fileobj=source, mode="r|gz") as archive:
                for member in archive:
                    path = Path(member.name)
                    if (
                        path.is_absolute()
                        or ".." in path.parts
                        or not path.parts
                        or not member.name.isprintable()
                        or path in seen
                        or not (member.isdir() or member.isreg())
                        or member.size < 0
                        or member.issparse()
                        or len(seen) >= 100000
                    ):
                        raise ValueError("Unsafe or duplicate archive entry")
                    seen.add(path)
                    if member.isdir():
                        continue
                    size += member.size
                    if size > 8 * 1024**3:
                        raise ValueError("Restore exceeds 8 GiB rehearsal limit")
                    count += 1
                    with archive.extractfile(member) as src:
                        if destination is None:
                            while src.read(1024 * 1024):
                                pass
                        else:
                            target = destination / path
                            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                            with target.open("xb") as out:
                                os.fchmod(out.fileno(), 0o600)
                                shutil.copyfileobj(src, out)
        if not count:
            raise ValueError("No regular files in archive")
        return f"Verified {count} files ({size} bytes)"
    except BaseException:
        if created:
            shutil.rmtree(destination)
        raise
