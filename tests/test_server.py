"""Exercise pairing, packaging and Head UI parsing without a physical handset."""

import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import head_identity as head
import manager_package
import server_usb
import serverctl
import usb_gate

ARM64_HEADER = b"\x7fELF\x02\x01\x01" + bytes(11) + b"\xb7\x00" + bytes(44)


class Pairing(unittest.TestCase):
    def test_old_body_package_is_still_readable(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / (manager_package.LEGACY_NAME + ".deb")
            with patch.object(manager_package, "NAME", manager_package.LEGACY_NAME):
                manager_package.build(path, "1-1", ARM64_HEADER, b"startup")
            self.assertEqual(manager_package.read(path)[0], "1-1")

    def test_manager_package_rejects_invalid_or_trailing_payload(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / manager_package.FILENAME
            with self.assertRaisesRegex(ValueError, "not ARM64"):
                manager_package.build(path, "1-1", b"invalid ELF", b"startup")
            self.assertFalse(path.exists())
            manager_package.build(path, "1-1", ARM64_HEADER, b"startup")
            valid = path.read_bytes()
            self.assertEqual(manager_package.read(path)[0], "1-1")
            for invalid in (
                valid[:-1],
                valid + b"unexpected data",
                b"!<thin>\n" + valid[8:],
            ):
                path.write_bytes(invalid)
                with self.assertRaises(ValueError):
                    manager_package.read(path)

    def test_update_preserves_admin_key(self):
        with tempfile.TemporaryDirectory() as d:
            project = Path(d)
            (project / "build/server").mkdir(parents=True)
            (project / "server").mkdir()
            manager_package.build(
                project / "build/server" / manager_package.FILENAME,
                "1-1",
                ARM64_HEADER + b"candidate",
                b"startup",
            )
            profile = project / "profile"
            serverctl.provision(profile, project / "old", "192.168.1.30")
            with patch.object(head, "PROFILE", project):
                path, arg = server_usb.bundle(project, profile, None, project, "update")
            with tarfile.open(path) as archive:
                self.assertEqual(
                    archive.getnames(),
                    ["kit", "kit/admin.pub", "kit/enter", "kit/manager"],
                )
            self.assertEqual(
                arg.split(",")[1], hashlib.sha256(path.read_bytes()).hexdigest()
            )

            with tarfile.open(path) as archive:
                self.assertEqual(
                    archive.extractfile("kit/manager").read(),
                    ARM64_HEADER + b"candidate",
                )
                self.assertEqual(archive.extractfile("kit/enter").read(), b"startup")
                self.assertEqual(
                    archive.extractfile("kit/admin.pub").read(),
                    (project / "old/admin.pub").read_bytes(),
                )

    def test_adoption_reconciles_only_matching_pending_certificate(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            profile = folder / "new-head"
            cert = hashlib.sha256(b"replacement").hexdigest()
            staged = folder / ".pending" / cert
            staged.mkdir(mode=0o700, parents=True)
            (staged / "admin.pub").write_bytes(b"replacement")
            (staged / "head.pub").write_bytes(b"new")
            status = [
                b"body=v0.17",
                b"transport=ssh",
                b"owner=paired",
                b"client_sha256=" + cert.encode(),
            ]
            with (
                patch.object(head, "public", return_value=b"old"),
                self.assertRaises(ValueError),
            ):
                server_usb.finish_adoption(profile, status)
            self.assertFalse(profile.exists())
            with patch.object(head, "public", return_value=b"new"):
                server_usb.finish_adoption(profile, status)
                self.assertEqual((profile / "admin.pub").read_bytes(), b"replacement")
                with self.assertRaises(ValueError):
                    server_usb.finish_adoption(profile, status)

    def test_bundle_binds_head_and_excludes_private_head_keys(self):
        with tempfile.TemporaryDirectory() as d:
            project = Path(d)
            source = project / "server"
            source.mkdir()
            (source / "enter").write_bytes(b"unpackaged")
            work = project / "build/server"
            work.mkdir(parents=True)
            manager_package.build(
                work / manager_package.FILENAME,
                "1-1",
                ARM64_HEADER + b"program",
                b"start",
            )
            (work / "debian.tar").write_bytes(b"test")
            (work / "debian.sha256").write_text(hashlib.sha256(b"test").hexdigest())
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-f",
                    project / "client",
                ],
                check=True,
            )
            temp = project / "staging"
            temp.mkdir()
            profile = project / "profile"
            initial = b'{"Pending":true}'
            with patch.object(head, "PROFILE", project):
                path, arg = server_usb.bundle(project, profile, "192.168.1.30", temp)
            count, digest = arg.split(",")
            data = path.read_bytes()
            self.assertEqual(len(data), int(count) * 65536)
            self.assertEqual(digest, hashlib.sha256(data).hexdigest())
            self.assertNotIn(b"approval.pub", data)
            self.assertNotIn(b"body.key", data)
            self.assertNotIn(b".crt", data)
            self.assertNotEqual(
                (profile / "admin.pub").read_bytes().split()[1],
                (profile / "head.pub").read_bytes().split()[1],
            )
            self.assertNotIn((project / "client").read_bytes(), data)
            self.assertNotIn((profile / "admin").read_bytes(), data)
            with tarfile.open(path) as archive:
                self.assertEqual(
                    archive.extractfile("kit/head.pub").read(),
                    (project / "client.pub").read_bytes(),
                )
                self.assertEqual(archive.extractfile("debian.tar").read(), b"test")
                self.assertEqual(archive.extractfile("kit/enter").read(), b"start")
                self.assertEqual(
                    archive.extractfile("kit/console.initial").read(), initial
                )
            self.assertEqual(serverctl.Client(profile).address, "192.168.1.30")
            os.chmod(profile, 0o755)
            with self.assertRaises(ValueError):
                serverctl.Client(profile)

    def test_refuse_non_lan(self):
        with self.assertRaises(ValueError):
            serverctl.provision(None, None, "1.1.1.1")

    def test_dashboard(self):
        from parse import dashboard

        sample = """[uptime]
120 20
[stat]
cpu  1 0 0 9
[loadavg]
0.1 0.2
[version]
Linux version 6.1
[meminfo]
MemTotal: 2048 kB
MemAvailable: 512 kB
[net/dev]
lo: 1024 0 0 0 0 0 0 0 801
eth0: 8192 0 0 0 0 0 0 0 4096
[disk]
4096 1024
"""
        values, prev = dashboard(sample, None, 1.0)
        # CPU and transfer rates need a second sample
        self.assertIsNone(values["cpu"])
        self.assertEqual(values["memoryText"], "75%")
        self.assertEqual(prev[-2:], (8192, 4096))
        self.assertEqual(values["uptime"], "2m")
        later = sample.replace("cpu  1 0 0 9", "cpu  3 0 0 17")
        values, _ = dashboard(later, prev, 3.0)
        self.assertEqual(values["cpuText"], "20%")


class Transfer(unittest.TestCase):
    def test_signed_binary_transfer(self):
        for action in ("install", "update", "adopt"):
            with self.subTest(action=action):
                self.check_transfer(action)

    def check_transfer(self, action):
        import socket
        import threading

        left, right = socket.socketpair()
        with tempfile.TemporaryDirectory() as tmp, left, right:
            profile = Path(tmp)
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-f",
                    profile / "client",
                ],
                check=True,
            )
            packet = os.urandom(131072)
            archive = profile / "bundle"
            archive.write_bytes(packet)
            digest = hashlib.sha256(packet).hexdigest()
            nonce = b"1" * 64
            received = []

            def respond():
                with right.makefile("rb", buffering=0) as stream:
                    if stream.read(1) != b"\r":
                        return
                    right.sendall(b"D6 " + nonce + b"\r\n")
                    command = bytearray()
                    while not command.endswith(b"\r"):
                        part = stream.read(1)
                        if not part:
                            return
                        command += part
                    received.append(command)
                    right.sendall(b"UPLOAD\n")
                    data = bytearray()
                    while len(data) < len(packet):
                        part = stream.read(len(packet) - len(data))
                        if not part:
                            return
                        data += part
                    received.append(data)
                    right.sendall(b"DONE\r\n")

            thread = threading.Thread(target=respond, daemon=True)
            thread.start()
            with patch.object(head, "PROFILE", profile):
                server_usb.transmit(
                    left.fileno(),
                    os.write,
                    usb_gate.Gate(profile),
                    archive,
                    "2," + digest,
                    action,
                )
            thread.join(2)
            self.assertTrue(
                received[0].startswith(
                    b"server-" + action.encode() + b" 2," + digest.encode() + b" - "
                )
            )
            self.assertEqual(received[1], packet)
            self.assertTrue(os.get_blocking(left.fileno()))
