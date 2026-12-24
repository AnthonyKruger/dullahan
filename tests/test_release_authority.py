"""An online signing subkey must not be able to approve publication."""

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from manager_package import verify_signature


def test_separate_authority():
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


if __name__ == "__main__":
    test_separate_authority()
