"""Build and read the Dullahan ARM64 manager's Debian package."""

import argparse
import gzip
import hashlib
import io
import re
import subprocess
import tarfile
import tempfile
import zlib
from pathlib import Path

# Rotate together with the reviewed Head keyring. Publication approval
# and signing a manager package have distinct authorities.
PRIMARY = "FFE05A0A11D5962840FA7C28E921B307060917E0"
RELEASE_SIGNER = "A8BB0DB1F1C77E2A24B83D0EEEF7F2A83C2DCA66"

NAME = "dullahan-body"
LEGACY_NAME = "dullahan-body-manager"
FILENAME = NAME + ".deb"
VERSION = re.compile(r"[0-9][0-9A-Za-z.+~]*(?:-[0-9A-Za-z.+~]+)?")
MEMBERS = ("debian-binary", "control.tar.gz", "data.tar.gz")
PAYLOAD = {name: f"./usr/lib/dullahan/{name}" for name in ("manager", "enter")}
DATA_DIRS = ("./usr", "./usr/lib", "./usr/lib/dullahan")
LIMIT = 32 * 1024 * 1024


def archive(files, directories=()):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name in directories:
            member = tarfile.TarInfo(name)
            member.mode, member.type = 0o755, tarfile.DIRTYPE
            tar.addfile(member)
        for name, (data, mode) in files.items():
            member = tarfile.TarInfo(name)
            member.mode, member.size = mode, len(data)
            tar.addfile(member, io.BytesIO(data))
    return gzip.compress(buffer.getvalue(), mtime=0)


def build(path, version, manager, enter):
    if not VERSION.fullmatch(version):
        raise ValueError("Invalid manager package version")
    control = (
        f"Package: {NAME}\n"
        f"Version: {version}\n"
        "Architecture: arm64\n"
        "Maintainer: Dullahan Project <noreply@github.com>\n"
        "Section: admin\n"
        "Priority: optional\n"
        f"Conflicts: {LEGACY_NAME}\n"
        f"Replaces: {LEGACY_NAME}\n"
        "Description: Dullahan Body manager and LAN metrics dashboard\n"
        " The paired Head deploys this manager over USB or SSH.\n"
    ).encode()
    with tempfile.TemporaryDirectory(
        dir=path.parent, prefix=".manager-package-"
    ) as tmp:
        work = Path(tmp)
        (work / MEMBERS[0]).write_bytes(b"2.0\n")
        (work / MEMBERS[1]).write_bytes(archive({"./control": (control, 0o644)}))
        (work / MEMBERS[2]).write_bytes(
            archive(
                {
                    PAYLOAD["manager"]: (manager, 0o755),
                    PAYLOAD["enter"]: (enter, 0o755),
                },
                DATA_DIRS,
            )
        )
        staged = work / FILENAME
        subprocess.run(["ar", "rcD", FILENAME, *MEMBERS], cwd=work, check=True)
        read(staged)
        staged.replace(path)


def tar_payload(blob, expected, limit, directories=()):
    with gzip.GzipFile(fileobj=io.BytesIO(blob)) as compressed:
        data = compressed.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Manager package archive exceeds the size limit")
    found = {}
    seen_dirs = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        for member in tar:
            if (
                member.name in directories
                and member.isdir()
                and member.name not in seen_dirs
            ):
                if member.mode != 0o755 or member.uid or member.gid:
                    raise ValueError("Unexpected directory metadata in manager package")
                seen_dirs.add(member.name)
                continue
            if (
                member.name not in expected
                or member.name in found
                or member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                or member.issparse()
                or not 0 < member.size <= limit
                or member.uid
                or member.gid
                or member.mode != expected[member.name]
                or member.pax_headers
            ):
                raise ValueError("Unexpected file in manager package")
            with tar.extractfile(member) as stream:
                found[member.name] = stream.read(member.size)
    if found.keys() != expected.keys() or not all(found.values()):
        raise ValueError("Incomplete manager package")
    return found


def ar_members(blob):
    # This package uses short-name, ordinary ar members in fixed order.
    offset = 8
    if blob[:offset] != b"!<arch>\n":
        raise ValueError("Invalid Debian package archive")
    found = []
    for expected in MEMBERS:
        header = blob[offset : offset + 60]
        if (
            len(header) != 60
            or header[-2:] != b"`\n"
            or header[:16].rstrip(b" ").rstrip(b"/") != expected.encode()
        ):
            raise ValueError("Unexpected manager package member")
        size = header[48:58].strip()
        if not size.isdigit():
            raise ValueError("Invalid manager package member size")
        length = int(size)
        offset += 60
        end = offset + length
        if end + length % 2 > len(blob) or (
            length % 2 and blob[end : end + 1] != b"\n"
        ):
            raise ValueError("Truncated manager package")
        found.append(blob[offset:end])
        offset = end + length % 2
    if offset != len(blob):
        raise ValueError("Unexpected trailing package data")
    return found


def verify_signature(path, signature, keyring, fingerprint, *, required_signer=None):
    if not re.fullmatch(r"[0-9A-Fa-f]{40}|[0-9A-Fa-f]{64}", fingerprint or ""):
        raise ValueError("A full release-key fingerprint is required")
    if not signature.is_file() or not keyring.is_file():
        raise ValueError("The release signature or trusted keyring is missing")
    with tempfile.TemporaryDirectory(prefix="dullahan-gpg-") as home:
        try:
            result = subprocess.run(
                [
                    "gpg",
                    "--no-options",
                    "--batch",
                    "--no-auto-key-retrieve",
                    "--homedir",
                    home,
                    "--no-default-keyring",
                    "--keyring",
                    str(keyring.resolve()),
                    "--trust-model",
                    "always",
                    "--status-fd",
                    "1",
                    "--verify",
                    str(signature.absolute()),
                    str(path.absolute()),
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ValueError("Could not run GPG to verify the release") from error
    status = [
        line.split()[1:]
        for line in result.stdout.splitlines()
        if line.startswith(b"[GNUPG:] ")
    ]
    signers = [
        fields[-1]
        for fields in status
        if len(fields) == 11 and fields[0] == b"VALIDSIG"
    ]
    if (
        result.returncode
        or signers != [fingerprint.upper().encode("ascii")]
        or (required_signer is not None and [
            fields[1] for fields in status if len(fields) == 11 and fields[0] == b"VALIDSIG"
        ] != [required_signer.upper().encode("ascii")])
        or any(
            fields[0] in (b"EXPKEYSIG", b"EXPSIG", b"REVKEYSIG")
            for fields in status
            if fields
        )
    ):
        raise ValueError("Release signature verification failed")


def verify_release(path, blob, keyring, fingerprint):
    signature = path.with_name(path.name + ".sig")
    if keyring is None:
        if (
            signature.exists()
            or signature.is_symlink()
            or path.name.startswith(NAME + "_")
        ):
            raise ValueError(
                "A release package requires a trusted keyring and fingerprint"
            )
        return
    with tempfile.TemporaryDirectory(prefix="dullahan-release-") as tmp:
        snapshot = Path(tmp) / FILENAME
        snapshot.write_bytes(blob)
        signer = RELEASE_SIGNER if (fingerprint or "").upper() == PRIMARY else None
        verify_signature(snapshot, signature, keyring, fingerprint, required_signer=signer)


def read(path, *, release_keyring=None, release_fingerprint=None):
    # Validate one bounded snapshot. No archive-supplied paths are written,
    # and deployment runs no package code or external package parser.
    with path.open("rb") as stream:
        blob = stream.read(LIMIT + 1)
    if len(blob) > LIMIT:
        raise ValueError("Manager package exceeds the size limit")
    verify_release(path, blob, release_keyring, release_fingerprint)
    format_version, control_blob, data_blob = ar_members(blob)
    if format_version != b"2.0\n":
        raise ValueError("Unexpected Debian package format")
    try:
        control = tar_payload(control_blob, {"./control": 0o644}, 65536)
        metadata = control["./control"].decode("ascii")
        if any(ord(char) < 32 and char != "\n" for char in metadata):
            raise ValueError("Invalid control character in manager package")
        fields = {}
        for line in metadata.rstrip("\n").split("\n"):
            if line.startswith(" "):
                continue
            key, delimiter, value = line.partition(": ")
            key = key.lower()
            if not delimiter or key in fields:
                raise ValueError("Invalid manager package metadata")
            fields[key] = value
        version = fields.get("version", "")
        if (
            fields.get("package") not in (NAME, LEGACY_NAME)
            or fields.get("architecture") != "arm64"
            or not VERSION.fullmatch(version)
        ):
            raise ValueError("Expected an ARM64 Dullahan Body manager package")
        if release_keyring is not None and (
            fields["package"] != NAME or path.name != f"{NAME}_{version}_arm64.deb"
        ):
            raise ValueError(
                "Body release filename does not match its package name and version"
            )
        data = tar_payload(
            data_blob, dict.fromkeys(PAYLOAD.values(), 0o755), LIMIT, DATA_DIRS
        )
    except (OSError, EOFError, tarfile.TarError, zlib.error) as error:
        raise ValueError("Malformed manager package archive") from error
    manager = data[PAYLOAD["manager"]]
    if (
        manager[:7] != b"\x7fELF\x02\x01\x01"
        or len(manager) < 64
        or manager[18:20] != b"\xb7\x00"
    ):
        raise ValueError("Manager executable is not ARM64 ELF")
    return (
        version,
        {name: data[member] for name, member in PAYLOAD.items()},
        hashlib.sha256(blob).hexdigest(),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("manager", type=Path)
    parser.add_argument("enter", type=Path)
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    build(
        args.package, args.version, args.manager.read_bytes(), args.enter.read_bytes()
    )


if __name__ == "__main__":
    main()
