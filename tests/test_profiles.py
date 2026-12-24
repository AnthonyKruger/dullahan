import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
import ownership
import serverctl
import wireless


class Profiles(unittest.TestCase):
    def test_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            owners, servers = Path(d) / "owners", Path(d) / "servers"
            first, second = ("head-" + c * 24 for c in "ab")
            for base in [owners, servers]:
                base.mkdir(mode=0o700)

            def write(path, data=b"fixture"):
                path.write_bytes(data)
                path.chmod(0o600)

            write(owners / "current", first.encode())
            for name in [first, second]:
                owner, server = owners / name, servers / name
                owner.mkdir(mode=0o700)
                server.mkdir(mode=0o700)
                for f in (
                    owner / "client",
                    owner / "client.pub",
                    server / "admin",
                    server / "known_hosts",
                    server / "head.pub",
                    server / "endpoint.json",
                ):
                    write(f)
                (server / "head").symlink_to(owner / "client")
                write(
                    owner / "known_hosts",
                    b"dullahan-body ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI"
                    + b"A" * 43
                    + b"\n",
                )
            with (
                patch.object(ownership, "ROOT", owners),
                patch.object(serverctl, "HOME", servers),
            ):
                self.assertEqual(wireless.paired_profile(second), servers / second)
                self.assertEqual((owners / "current").read_text(), first)
                with self.assertRaises(ValueError):
                    wireless.paired_profile("../" + first)
                write(owners / "pending", second.encode())
                with self.assertRaises(ValueError):
                    wireless.paired_profile(second)
                (owners / "pending").unlink()
                link = servers / second / "head"
                link.unlink()
                link.symlink_to(owners / first / "client")
                with self.assertRaises(ValueError):
                    wireless.paired_profile(second)
                self.assertEqual(wireless.paired_profile(first), servers / first)

    def test_no_mutating_command(self):
        for action in ("update", "rollback", "on", "adopt"):
            p = subprocess.run(
                [
                    ROOT / "host/dullahan",
                    "server",
                    action,
                    "--profile",
                    "head-" + "a" * 24,
                ],
                capture_output=True,
            )
            self.assertEqual(p.returncode, 2)
