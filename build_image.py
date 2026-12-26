#!/usr/bin/env python3
"""Build the RH3 development boot image from verified stock components."""

from argparse import ArgumentParser
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path
from shlex import split
import csv
import tarfile
import tempfile
import gzip
import json
import shutil
import stat
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
AOSP = ROOT / "tools/aosp"
STOCK_BACKUP = ROOT.parent / "mediatek-readback/standard-da-check/v305-firmware-backup-20261219-220544"
EXPECTED_STOCK = {
    "boot_a.img": "d43df845e65b680f7bceaa677b66f4c7e5c39d3dd90099c2a9016b20081a4623",
    "dtbo_a.img": "0612f0b6e635f4715fda1b1a26435ad2275ef54b68fa15e4280654d1b893142a",
}
BUSYBOX_SHA256 = "61781806ad3650b0b9d2b3fc6971e2bffdca967af1a95375abd0578bafff14fb"
BUSYBOX = ROOT / "tools/debian/root/bin/busybox"
SOURCE = ROOT / "source"
BOOT_FILENAME = "Armor8Pro-RH3-V3.05-headless-usb-boot.img"
RAMDISK_FILENAME = "headless-initramfs.cpio.gz"
APPLETS = (
    "sh", "cat", "dmesg", "getty", "id", "ln", "ls", "mkdir", "mknod", "mount",
    "ps", "sleep", "stty", "tty", "uname",
)


@dataclass(frozen=True)
class Entry:
    name: str
    mode: int
    data: bytes = b""
    major: int = 0
    minor: int = 0


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def validate_static_arm64(data):
    if data[:7] != b"\x7fELF\x02\x01\x01" or struct.unpack_from("<H", data, 18)[0] != 183:
        raise ValueError("BusyBox is not a little-endian AArch64 executable")
    table_offset = struct.unpack_from("<Q", data, 32)[0]
    entry_size, entry_count = struct.unpack_from("<HH", data, 54)
    if entry_size < 56 or not entry_count or table_offset + entry_size * entry_count > len(data):
        raise ValueError("Malformed BusyBox program headers")
    for index in range(entry_count):
        segment_type, = struct.unpack_from("<I", data, table_offset + index * entry_size)
        if segment_type == 3:
            raise ValueError("BusyBox requires a userspace dynamic linker")


def services(metrics):
    return ("hwd", "thermal", "gauge", "charge") + (("hwd-metrics",) if metrics else ())


def base_entries(managed=None, metrics=False):
    binary = BUSYBOX.read_bytes()
    if sha256(binary).hexdigest() != BUSYBOX_SHA256:
        raise ValueError("Unexpected BusyBox binary")
    validate_static_arm64(binary)
    folders = {
        ".": 0o755, "bin": 0o755, "config": 0o755, "dev": 0o755,
        "etc": 0o755, "lib": 0o755, "proc": 0o555, "root": 0o700,
        "run": 0o755, "sys": 0o555, "tmp": 0o1777,
    }
    entries = [Entry(name, stat.S_IFDIR | mode) for name, mode in folders.items()]
    entries.append(Entry("bin/busybox", stat.S_IFREG | 0o755, binary))
    if managed:
        for name in services(metrics):
            payload = (managed / name).read_bytes()
            validate_static_arm64(payload)
            entries.append(Entry(f"run/{name}", stat.S_IFREG | 0o700, payload))
            entries.append(Entry(f"bin/{name}", stat.S_IFLNK | 0o777, f"/run/{name}".encode()))
        entries.append(Entry("lib/start-hardware", stat.S_IFREG | 0o644,
                             (managed / "start-hardware").read_bytes()))
    for applet in APPLETS:
        entries.append(Entry(f"bin/{applet}", stat.S_IFLNK | 0o777, b"busybox"))
    files = {
        "init": ("init", 0o755),
        "bin/usb-shell": ("usb-shell", 0o755),
        "lib/headless-usb.sh": ("headless-usb.sh", 0o644),
        "etc/issue": ("issue", 0o644),
        "etc/passwd": ("passwd", 0o644),
        "etc/group": ("group", 0o644),
    }
    for destination, (name, mode) in files.items():
        entries.append(Entry(destination, stat.S_IFREG | mode, (SOURCE / name).read_bytes()))
    for name, major, minor, mode in (
        ("console", 5, 1, 0o600), ("tty", 5, 0, 0o666), ("null", 1, 3, 0o666),
        ("zero", 1, 5, 0o666), ("kmsg", 1, 11, 0o600),
    ):
        entries.append(Entry(f"dev/{name}", stat.S_IFCHR | mode, major=major, minor=minor))
    return entries


SSH_DIGEST = "fd1d16d386c3f10361b80150144e4e1de48f75d96d91c2540b43e327fbd6cfed"


def network_entries(wifi, ssh):
    # No live /run tree, keys, saved networks, or arbitrary extra files.
    expected_wifi = (ROOT / "wifi/rh3-ram.sha256").read_text().strip()
    if digest(wifi) != expected_wifi or digest(ssh) != SSH_DIGEST:
        raise ValueError("Unexpected RH3 bundle digest")
    entries = [Entry("etc/dullahan-version", stat.S_IFREG | 0o644, b"v0.3\n"),
               Entry("dev/urandom", stat.S_IFCHR | 0o600, major=1, minor=9),
               Entry("run/wifi", stat.S_IFDIR | 0o700)]
    for archive, prefixes in [(wifi, ("fw/", "net/", "wmt-lib/")), (ssh, ("ssh-lab/",))]:
        with tarfile.open(archive, "r:gz") as payload:
            for member in payload:
                name = member.name
                if not (name.rstrip("/") + "/").startswith(prefixes) and name not in ("runtime.tgz", "wifi.tgz"):
                    continue
                if ".." in Path(name).parts or name.startswith("/"):
                    raise ValueError("Unsafe archive member")
                if member.isdir():
                    entries.append(Entry("run/" + name, stat.S_IFDIR | 0o700))
                elif member.isfile():
                    data = payload.extractfile(member).read()
                    mode = 0o700 if member.mode & 0o111 else 0o600
                    entries.append(Entry("run/" + name, stat.S_IFREG | mode, data))
                else:
                    raise ValueError(f"Unsupported network dependency: {name}")
    scripts = {"bin/wifi": "wifi/activate", "run/rh3-start": "wifi/rh3-start"}
    scripts.update({f"run/wifi/{item}": f"wifi/{item}" for item in ("wifi", "lease", "list.awk", "watch")})
    scripts.update({f"run/ssh-{item}": f"ssh/{item}" for item in ("access", "status", "snapshot")})
    for dest, src in scripts.items():
        entries.append(Entry(dest, stat.S_IFREG | 0o700, (ROOT / src).read_bytes()))
    return entries


def serialize_newc(entries):
    archive = bytearray()
    names = set()
    for inode, entry in enumerate([*entries, Entry("TRAILER!!!", 0)], start=1):
        if entry.name in names:
            raise ValueError(f"Duplicate ramdisk entry {entry.name}")
        names.add(entry.name)
        name = entry.name.encode("ascii") + b"\0"
        link_count = 2 if stat.S_ISDIR(entry.mode) else 1
        fields = (
            inode, entry.mode, 0, 0, link_count, 0, len(entry.data),
            0, 0, entry.major, entry.minor, len(name), 0,
        )
        archive.extend(b"070701" + "".join(f"{value:08x}" for value in fields).encode("ascii"))
        archive.extend(name)
        archive.extend(bytes(-len(archive) % 4))
        archive.extend(entry.data)
        archive.extend(bytes(-len(archive) % 4))
    archive.extend(bytes(-len(archive) % 512))
    return bytes(archive)


def write_ramdisk(entries, path):
    path.write_bytes(gzip.compress(serialize_newc(entries), compresslevel=9, mtime=0))


# Android 14 r1. Never import modules or bytecode from the input tree.
AOSP_TOOLS = {
    "unpack_bootimg.py": "a9d260978a63bd06a24b6347e7dee8a28ff96639793caea15dff6aa491316308",
    "mkbootimg.py": "37d84b3d162e0bc62e36c1f4e1c63c85ea0caa9f29be023eb2f8efe006ad948c",
    "gki/generate_gki_certificate.py": "6ee0b2e3c3323ae8fccf326bf9a526451eac977005efabf7d129b3063bcfb945",
}


def run_aosp(name, *args, **kwargs):
    if name not in ("unpack_bootimg.py", "mkbootimg.py"):
        raise ValueError("Unknown boot image tool")
    with tempfile.TemporaryDirectory() as folder:
        for path, expected in AOSP_TOOLS.items():
            target = Path(folder) / path
            target.parent.mkdir(exist_ok=True)
            target.write_bytes((AOSP / path).read_bytes())
            if digest(target) != expected:
                raise ValueError("Unexpected Android boot image tool: " + path)
        return subprocess.run(
            [sys.executable, "-E", "-S", "-B", str(Path(folder) / name), *map(str, args)],
            check=True, **kwargs,
        )


def recovery_entries(entries):
    table = ROOT / "docs/live-partition-table.csv"
    if digest(table) != "6ff954a7e38ad753aa4059385997f7e1cd2d42f3b31f89ebee3bb28a907a6ee5":
        raise ValueError("RH3 reference layout changed")
    with table.open() as stream:
        rows = list(csv.DictReader(stream))
    # Match the shell glob order of sdc1, sdc10, ... sdc9.
    layout = "disk 249921536 4096\n"
    for i, row in sorted(enumerate(rows, 1), key=lambda pair: str(pair[0])):
        layout += f"{i} {row['partition']} {int(row['start_bytes'])//512} {int(row['size_bytes'])//512}\n"
    recovery = ROOT / "recovery"
    replaced = {"bin/usb-shell", "etc/issue"}
    return [entry for entry in entries if entry.name not in replaced] + [
        Entry("bin/usb-shell", stat.S_IFREG | 0o700, (recovery / "console").read_bytes()),
        Entry("bin/layout", stat.S_IFREG | 0o700, (recovery / "layout").read_bytes()),
        Entry("bin/check", stat.S_IFREG | 0o700, (recovery / "check").read_bytes()),
        Entry("etc/issue", stat.S_IFREG | 0o644, b"RH3 recovery diagnostics\n"),
        Entry("etc/rh3-layout", stat.S_IFREG | 0o400, layout.encode()),
    ]


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--stock-dir", type=Path, default=STOCK_BACKUP,
                        help="Directory containing the verified V3.05 boot_a.img and dtbo_a.img")
    parser.add_argument("--hwd-dir", type=Path, help="Build the integrated image from Dullahan's hwd sources")
    parser.add_argument("--zig", default="zig", help="Path to Zig 0.13.0")
    parser.add_argument("--metrics", action="store_true", help="Add the extended RAM recorder")
    parser.add_argument("--v03", action="store_true", help="Build the RAM-only RH3 network image")
    parser.add_argument("--wifi-bundle", type=Path)
    parser.add_argument("--ssh-bundle", type=Path)
    parser.add_argument("--recovery", action="store_true", help="Build standalone RH3 storage diagnostics")
    options = parser.parse_args()
    if options.recovery and (not options.hwd_dir or options.metrics or options.v03):
        parser.error("--recovery requires --hwd-dir and excludes network and metrics builds")
    if options.v03 and not (options.hwd_dir and options.wifi_bundle and options.ssh_bundle):
        parser.error("--v03 requires --hwd-dir, --wifi-bundle and --ssh-bundle")
    if not options.v03 and (options.wifi_bundle or options.ssh_bundle):
        parser.error("Network bundles require --v03")
    metrics = options.metrics or options.v03
    if metrics and not options.hwd_dir:
        parser.error("--metrics requires --hwd-dir")
    version = "v0.3" if options.v03 else ("metrics-dev" if metrics else "v0.2.1")
    if options.recovery:
        version = "recovery-dev"
    stock_backup = options.stock_dir.resolve()
    work = ROOT / "build"
    output = ROOT / "output"
    managed = None
    if options.hwd_dir:
        work /= version
        output /= version
        managed = work / "services"
        managed.mkdir(parents=True, exist_ok=True)
        for name in services(metrics):
            subprocess.run([options.zig, "cc", "-target", "aarch64-linux-musl", "-static", "-Oz",
                            "-s", "-Wall", "-Wextra", "-Werror", options.hwd_dir / (name.removeprefix("hwd-") + ".c"),
                            "-o", managed / name], check=True)
        startup = (options.hwd_dir / "start-hardware").read_bytes()
        if metrics:
            startup += b"\nsupervise /run/hwd-metrics record &\n"
        if options.v03:
            startup += b"supervise /run/wifi/watch run &\n"
        (managed / "start-hardware").write_bytes(startup)
    stock = work / "stock"
    candidate = work / "candidate"
    for directory in (stock, candidate, output):
        directory.mkdir(parents=True, exist_ok=True)

    for name, original_hash in EXPECTED_STOCK.items():
        if digest(stock_backup / name) != original_hash:
            raise ValueError(f"Stock input checksum mismatch: {name}")

    stock_image = stock_backup / "boot_a.img"
    query = run_aosp("unpack_bootimg.py", "--boot_img", stock_image, "--out", stock, "--format", "mkbootimg",
                     text=True, capture_output=True)
    arguments = split(query.stdout)
    if arguments[arguments.index("--header_version") + 1] != "2":
        raise ValueError("Expected Android boot header version 2")
    (stock / "mkbootimg-args.txt").write_text(query.stdout)

    # Check the original image layout before changing any component.
    reference = stock / "stock-repacked.img"
    run_aosp("mkbootimg.py", *arguments, "-o", reference)
    reference_bytes = reference.read_bytes()
    if stock_image.read_bytes()[: len(reference_bytes)] != reference_bytes:
        raise ValueError("AOSP stock boot-format round trip differs from the extracted original")

    ramdisk = output / RAMDISK_FILENAME
    entries = base_entries(managed, metrics)
    if options.v03:
        entries.extend(network_entries(options.wifi_bundle, options.ssh_bundle))
    if options.recovery:
        entries = recovery_entries(entries)
    write_ramdisk(entries, ramdisk)
    arguments[arguments.index("--ramdisk") + 1] = str(ramdisk)
    boot_image = output / (f"dullahan-{version}-rh3-boot.img" if managed else BOOT_FILENAME)
    run_aosp("mkbootimg.py", *arguments, "-o", boot_image)
    if boot_image.stat().st_size > stock_image.stat().st_size:
        raise ValueError("Development image exceeds the phone's boot partition size")

    verification = run_aosp("unpack_bootimg.py", "--boot_img", boot_image, "--out", candidate,
                            text=True, capture_output=True)
    (candidate / "boot-header.txt").write_text(verification.stdout)
    for name in ("kernel", "dtb"):
        if digest(stock / name) != digest(candidate / name):
            raise ValueError(f"Candidate changed the stock {name} file")
    if digest(candidate / "ramdisk") != digest(ramdisk):
        raise ValueError("Packed initramfs differs from the generated initramfs")

    # Confirm that all stock header fields except ramdisk size and boot image ID match.
    with stock_image.open("rb") as stream:
        header = stream.read(1660)
    with boot_image.open("rb") as stream:
        new_header = stream.read(1660)
    if any(original != updated and not (16 <= offset < 20 or 576 <= offset < 608)
           for offset, (original, updated) in enumerate(zip(header, new_header))):
        raise ValueError("Unexpected stock boot header change")

    shutil.copyfile(ROOT / "tools/debian/root/usr/share/doc/busybox-static/copyright",
                    output / "COPYRIGHT.busybox")
    build_info = {
        "target": "Ulefone Armor 8 Pro, Gotron-GQ3090RH3, MT6771",
        "source_build": "X70HEWS86C.GQU.Ulefone.HB.FHJ.TEVMVNYHY3.20241031.V3.05",
        "stock_inputs_sha256": EXPECTED_STOCK,
        "stock_unsigned_prefix_round_trip_bytes": len(reference_bytes),
        "stock_kernel_sha256": digest(stock / "kernel"),
        "stock_dtb_table_sha256": digest(stock / "dtb"),
        "busybox_arm64_sha256": BUSYBOX_SHA256,
        "partition_capacity_bytes": stock_image.stat().st_size,
        "artifacts": {
            path.name: {"bytes": path.stat().st_size, "sha256": digest(path)}
            for path in (boot_image, ramdisk)
        },
    }
    if options.v03:
        build_info["network_inputs_sha256"] = {"wifi": digest(options.wifi_bundle), "ssh": digest(options.ssh_bundle)}
        build_info["storage"] = "RAM only"
    if options.recovery:
        build_info["storage"] = "RAM only, restricted USB diagnostics"
        build_info["layout_sha256"] = digest(ROOT / "docs/live-partition-table.csv")
    (output / "build-info.json").write_text(json.dumps(build_info, indent=2) + "\n")
    checksum_files = [boot_image, ramdisk, output / "COPYRIGHT.busybox", output / "build-info.json"]
    (output / "SHA256SUMS").write_text("".join(f"{digest(path)}  {path.name}\n" for path in checksum_files))
    print(f"Stock kernel and device tree table are byte-for-byte identical in {boot_image.name}.")
    print(f"Boot image: {boot_image.stat().st_size:,} bytes. Initramfs: {ramdisk.stat().st_size:,} bytes.")


if __name__ == "__main__":
    main()
