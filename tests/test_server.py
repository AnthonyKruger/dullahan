"""Exercise pairing, packaging and Head UI parsing without a physical handset."""

import contextlib
import hashlib
import io
import runpy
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
import maintenance
import manager_package
import server_usb
import serverctl
import usb_gate

ARM64_HEADER = b"\x7fELF\x02\x01\x01" + bytes(11) + b"\xb7\x00" + bytes(44)


class PackagedTrust(unittest.TestCase):
    def test_packaged_usb_and_wireless_use_installed_key(self):
        main = runpy.run_path(str(ROOT / "host/dullahan"))["main"]
        with (
            tempfile.TemporaryDirectory() as work,
            patch.dict(main.__globals__, PROJECT=Path(work)),
            patch.object(sys, "path", sys.path.copy()),
        ):
            (Path(work) / ".packaged").touch()
            for options in (["--manager-package", "body.deb"],
                            ["--wireless", "--manager-package", "body.deb"],
                            ["--release-tag", "v0.28-1"]):
                command = ["dullahan", "server", "update", *options]
                for override in (["--release-keyring", "/tmp/other.gpg"],
                                 ["--release-fingerprint", "A" * 40],
                                 ["--allow-unsigned-manager"]):
                    with patch.object(sys, "argv", command + override), contextlib.redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit) as rejected:
                            main()
                        self.assertEqual(rejected.exception.code, 2)
                with patch.object(sys, "argv", command), patch("server_usb.command") as usb, patch("wireless.command") as wifi:
                    main()
                    if options[0] == "--manager-package":
                        args = usb.call_args.kwargs
                    else:
                        args = vars(wifi.call_args.args[0])
                    self.assertEqual(args["release_keyring"], Path("/usr/share/keyrings/dullahan.gpg"))
                    self.assertEqual(args["release_fingerprint"], maintenance.PRIMARY)


class ServerGuards(unittest.TestCase):
    def test_kit_symlink_rejected(self):
        control = (ROOT / "server/control").read_text()
        validate = "validate() {" + control.split("validate() {")[1].split("\n}")[0] + "\n}"
        with tempfile.TemporaryDirectory() as work:
            kit = Path(work) / "kit"
            kit.mkdir()
            for name in ("manager", "enter", "host", "head.pub", "body.key", "body.crt", "head.crt"):
                (kit / name).write_text("fixture")
            (Path(work) / "link").symlink_to(kit)
            script = "owned() { :; }; busybox() { :; }\n" + validate + '\nvalidate "$1"'
            for name, expected in (("kit", 0), ("link", 1)):
                result = subprocess.run(["sh", "-ec", script, "test", name], cwd=work)
                self.assertEqual(result.returncode, expected)

    def test_move_rechecks_subnet_before_accepting_head(self):
        roam = (ROOT / "server/roam").read_text().replace("/srv/.network/profile", "profile")
        roam = roam.replace("/run/paired-head", "paired-head")
        script = roam + """
base=. kit=. runtime=.
select_kit() { :; }
owned() { :; }
alive() { return 0; }
busybox() {
    if [ "$1" = ip ]; then echo "1 wlan0 inet 10.0.0.5/24"; else "$@"; fi
}
move_head "$1" 10.0.0.5
"""
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            (folder / "profile").write_text("owner ssid rest\n")
            (folder / "paired-head").write_text("owner\n")
            (folder / "admin.pub").write_text("fixture")
            for approved, previous, head, expected in (
                ("10.0.0.4", "10.0.0.4", "10.0.0.7", 0),
                ("10.0.1.4", "10.0.0.4", "10.0.0.7", 1),
                ("10.0.1.4", "10.0.0.4", "10.0.0.8", 1),
                ("10.0.0.4", "10.0.1.4", "10.0.0.8", 1),
            ):
                saved = f"10.0.0.7 ssid {approved}/24\n"
                (folder / "enabled").write_text(saved)
                (folder / "address").write_text(f"{previous}/24 10.0.0.7\n")
                result = subprocess.run(["sh", "-ec", script, "test", head], cwd=work)
                self.assertEqual(result.returncode, expected)
                self.assertEqual((folder / "enabled").read_text(), saved)


class Pairing(unittest.TestCase):
    def test_sparse_payload_rejected_before_extraction(self):
        with tempfile.TemporaryDirectory() as work:
            with (Path(work) / "manager").open("wb") as member:
                member.truncate(1024 * 1024)
            (Path(work) / "manager").chmod(0o644)
            blob = subprocess.check_output(
                ["tar", "--format=gnu", "--sparse", "-czf", "-", "manager"], cwd=work
            )
            with patch.object(tarfile.TarFile, "extractfile") as extract:
                with self.assertRaisesRegex(ValueError, "Unexpected file"):
                    manager_package.tar_payload(blob, {"manager": 0o644}, 2**21)
                extract.assert_not_called()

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

    def test_only_legacy_certificate_profiles_accept_unbound_status(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = Path(folder)
            (profile / "head.pub").write_bytes(b"head")
            (profile / "head.crt").write_bytes(b"cert")
            legacy = [b"body=v0.11"]
            server_usb.check_pair(profile, b"head", legacy)
            (profile / "admin.pub").write_bytes(b"admin")
            modern = [b"body=v0.22", b"owner=paired", b"transport=ssh",
                      b"client_sha256=" + server_usb.identity_id(profile).encode()]
            server_usb.check_pair(profile, b"head", modern)
            for bad in (legacy, legacy + modern, modern[:-1] + legacy,
                        modern + [b"owner=previous"], modern + [b"client_sha256=wrong"],
                        modern + [b"transport=tls"], modern[1:]):
                with self.subTest(status=bad), self.assertRaises(ValueError):
                    server_usb.check_pair(profile, b"head", bad)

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

    def test_rootfs_bundle_keeps_verified_descriptor(self):
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            src = work / "debian.tar"
            data = b"expected"
            (work / "debian.sha256").write_text(hashlib.sha256(data).hexdigest())
            src.write_bytes(data)
            original = tarfile.TarFile.addfile

            def swap(archive, member, stream=None):
                if member.name == "debian.tar":
                    src.rename(work / "original")
                    src.write_bytes(b"changed")
                return original(archive, member, stream)

            with tarfile.open(work / "test.tar", "w") as archive:
                with patch.object(tarfile.TarFile, "addfile", swap), patch.object(
                    server_usb, "rootfs_digest", return_value=hashlib.sha256(data).hexdigest()
                ):
                    server_usb.add_debian(archive, work)
            with tarfile.open(work / "test.tar") as archive:
                self.assertEqual(archive.extractfile("debian.tar").read(), data)
            src.unlink()
            src.symlink_to("original")
            with self.assertRaises(OSError):
                server_usb.add_debian(None, work)

    def test_replacing_debian_and_checksum_cannot_replace_trust(self):
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            data = b"untrusted"
            (work / "debian.tar").write_bytes(data)
            checksum = hashlib.sha256(data).hexdigest() + "  debian.tar\n"
            (work / "debian.sha256").write_text(checksum)
            (work / "docs/releases").mkdir(parents=True)
            (work / "docs/releases/debian-arm64.sha256").write_text(checksum)
            with tarfile.open(work / "test.tar", "w") as archive:
                with self.assertRaisesRegex(ValueError, "trusted Head"):
                    server_usb.add_debian(archive, work)
                (work / "bad-pin").write_text(checksum * 2)
                with patch.object(server_usb, "ROOTFS_PIN", work / "bad-pin"):
                    with self.assertRaisesRegex(ValueError, "Invalid Head"):
                        server_usb.add_debian(archive, work)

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
            with patch.object(head, "PROFILE", project), patch.object(
                server_usb, "rootfs_digest", return_value=hashlib.sha256(b"test").hexdigest()
            ):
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
