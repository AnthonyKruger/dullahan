"""Exercise persistent enrollment and pin checks without a USB device or network."""
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "host"))
import head_identity as head


def reject(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("Operation should have failed")


def generate(path):
    sp.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", path], check=True)
    path.with_suffix(".pub").chmod(0o600)
    return path.with_suffix(".pub").read_bytes().strip()


with tempfile.TemporaryDirectory() as d:
    config = Path(d)
    head.PROFILE = config / "dullahan/v0.5"
    head.PROFILE.mkdir(mode=0o700, parents=True)
    client = generate(head.PROFILE / "client")
    assert client == head.prepare()
    body = generate(config / "body")
    changed = generate(config / "other")
    requests = []

    def reply(cmd):
        requests.append(cmd)
        result = b"BODY " + body.split()[1] + b"\n"
        if cmd.startswith("add "):
            assert cmd == "add alpha " + client.split()[1].decode()
            result += b"ENROLLED alpha\n"
        return result + b"heads> "

    def exchange(accept, create=False):
        return head.exchange("alpha", client, reply, create, lambda _: accept)

    assert not exchange("n")
    assert requests == ["list"] and not (head.PROFILE / "known_hosts").exists()
    assert exchange("y", True)
    assert head.pin() == body
    old = body
    body = changed
    reject(lambda: exchange("y"))
    reject(lambda: exchange("y", True))
    assert requests[-1] == "list" and head.pin() == old
    env = dict(os.environ, XDG_CONFIG_HOME=d)
    result = sp.check_output([root/"host/dullahan", "identity"], env=env, text=True)
    assert head.fingerprint(old) in result and head.fingerprint(client) in result
    with patch.dict(os.environ, DULLAHAN_USE_SSH_AGENT="0"), patch.object(head.sp, "call", return_value=255) as ssh:
        assert head.connect("192.168.1.3") == 255
        assert not (head.PROFILE / "address").exists()
        args = ssh.call_args.args[0]
        assert "StrictHostKeyChecking=yes" in args and "PasswordAuthentication=no" in args
        assert "IdentityAgent=none" in args and "operator@192.168.1.3" in args
        ssh.return_value = 0
        assert head.connect("192.168.1.3") == 0
        assert head.connect(status=True) == 0 and ssh.call_args.args[0][-1] == "/bin/status"
        assert "-b" not in ssh.call_args.args[0]
        assert head.connect("192.168.1.3", source="192.168.1.20") == 0
        args = ssh.call_args.args[0]
        assert args[args.index("-b") + 1] == "192.168.1.20" and args[-1] == "operator@192.168.1.3"
        reject(lambda: head.connect("192.168.1.3", source="not an address"))
        reject(lambda: head.connect("127.0.0.1"))
    (head.PROFILE / "client").unlink()
    reject(head.prepare)
    print("PASS persistent profile, decline, pin mismatch, missing key, SSH policy and endpoint updates")
