"""An online signing subkey must not be able to approve publication."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))
from maintenance import PRIMARY
import manager_package
from manager_package import verify_signature


def check_separate_authority():
    with tempfile.TemporaryDirectory() as tmp:

        def gpg(*args):
            return subprocess.check_output(
                [
                    "gpg",
                    "--homedir",
                    tmp,
                    "--batch",
                    "--yes",
                    "--pinentry-mode",
                    "loopback",
                    "--passphrase",
                    "",
                    *args,
                ],
                stderr=subprocess.DEVNULL,
            )

        def fingerprints():
            return [
                row.split(":")[9]
                for row in gpg("--with-colons", "--list-keys").decode().splitlines()
                if row.startswith("fpr:")
            ]

        try:
            gpg(
                "--quick-gen-key",
                "Test <test@example.invalid>",
                "ed25519",
                "cert",
                "1d",
            )
            (primary,) = fingerprints()
            for _ in range(2):
                gpg("--quick-add-key", primary, "ed25519", "sign", "1d")
            primary, operator, online = fingerprints()
            keyring = Path(tmp) / "public.gpg"
            keyring.write_bytes(gpg("--export", primary))
            approval = Path(tmp) / "PUBLIC.json"
            approval.write_text("{}")
            sig = approval.with_suffix(".json.sig")
            for signer in (operator, online):
                gpg("--local-user", signer + "!", "--detach-sign", str(approval))
                verify_signature(approval, sig, keyring, primary)
                with patch.multiple(manager_package, PRIMARY=primary, RELEASE_SIGNER=online):
                    try:
                        manager_package.verify_release(
                            approval, approval.read_bytes(), keyring, primary.lower()
                        )
                    except ValueError:
                        if signer == online:
                            raise
                    else:
                        if signer == operator:
                            raise AssertionError("Approval key accepted as package signer")
                try:
                    verify_signature(
                        approval, sig, keyring, primary, required_signer=operator
                    )
                except ValueError:
                    if signer == operator:
                        raise
                else:
                    if signer == online:
                        raise AssertionError("Online publication approval accepted")
        finally:
            subprocess.run(
                ["gpgconf", "--homedir", tmp, "--kill", "gpg-agent"], check=True
            )


class ReleaseAuthority(unittest.TestCase):
    def test_arch_hook_checks_key_before_pacman(self):
        # Use a disposable certificate, pacman stub and redirected paths only.
        hook = (ROOT / "packaging/arch/dullahan.install").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            config = folder / "config"
            config.write_text("[options]\n")
            (folder / "pacman.conf").symlink_to(config)
            gpg = ["gpg", "--no-options", "--homedir", tmp, "--batch"]
            subprocess.run(
                gpg
                + [
                    "--passphrase",
                    "",
                    "--quick-gen-key",
                    "Fixture <fixture@example.invalid>",
                    "ed25519",
                    "sign",
                    "1d",
                ],
                check=True,
                capture_output=True,
            )
            key = subprocess.check_output(gpg + ["--export"])
            (folder / "ring").write_bytes(key)
            listing = subprocess.check_output(
                gpg + ["--with-colons", "--list-keys"], stderr=subprocess.DEVNULL
            )
            fp = next(
                line.split(b":")[9].decode()
                for line in listing.splitlines()
                if line.startswith(b"fpr:")
            )
            hook = (
                hook.replace("/usr/share/keyrings/dullahan.gpg", "./ring")
                .replace("/etc/pacman.conf", "./pacman.conf")
                .replace("/var/lib/dullahan-head", "./state")
            )

            def invoke(script, action):
                stub = 'pacman-key() { echo "$1" >> calls; [ "$1" != --list-keys ]; }\n'
                return subprocess.run(
                    ["bash", "-c", stub + script + "\n" + action],
                    cwd=tmp,
                    check=False,
                    capture_output=True,
                )

            self.assertNotEqual(invoke(hook, "post_install").returncode, 0)
            self.assertFalse((folder / "calls").exists())
            self.assertEqual(config.read_text(), "[options]\n")
            hook = hook.replace(PRIMARY, fp)
            original = config.stat().st_ino
            for _ in range(2):
                result = invoke(hook, "post_install")
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotEqual(config.stat().st_ino, original)
            self.assertTrue((folder / "pacman.conf").is_symlink())
            self.assertIn("--lsign-key", (folder / "calls").read_text())
            self.assertEqual(
                config.read_text(), "[options]\nInclude = /etc/pacman.d/dullahan.conf\n"
            )
            self.assertEqual(invoke(hook, "pre_remove").returncode, 0)
            self.assertEqual(config.read_text(), "[options]\n")
            subprocess.run(
                ["gpgconf", "--homedir", tmp, "--kill", "gpg-agent"], check=True
            )

    def test_separate_authority(self):
        check_separate_authority()


if __name__ == "__main__":
    unittest.main()
