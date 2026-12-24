"""Offline Head UI checks using disposable SSH public keys."""
import os
from pathlib import Path
import subprocess as sp
import tempfile

cli = Path(__file__).resolve().parents[1] / 'host/dullahan'


def identity(runtime, ok=True):
    result = sp.run([cli, 'identity'], env=dict(os.environ, XDG_RUNTIME_DIR=str(runtime), XDG_CONFIG_HOME=str(runtime/"config")),
                    capture_output=True, text=True, timeout=5)
    assert (result.returncode == 0) == ok, result
    assert 'Boot integrity unknown' in result.stdout
    assert 'PRIVATE KEY' not in result.stdout + result.stderr
    return result.stdout


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    state = root / 'dullahan'
    assert 'No local pairing' in identity(root)
    assert not state.exists()
    state.mkdir(mode=0o700)
    (state / 'address').write_text('offline')
    identity(root, False)
    fingerprints = []
    for name in ('client', 'body'):
        key = root / name
        sp.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', key], check=True)
        pub = key.with_suffix('.pub')
        fingerprints.append(sp.check_output(['ssh-keygen', '-lf', pub], text=True).split()[1])
        key.unlink()
    (state / 'client.pub').write_bytes((root / 'client.pub').read_bytes())
    pin = state / 'known_hosts'
    saved = b'rh3 ' + (root / 'body.pub').read_bytes()
    pin.write_bytes(saved)
    result = identity(root)
    assert 'Head client key   ' + fingerprints[0] in result
    assert 'Body pinned key   ' + fingerprints[1] in result
    assert pin.read_bytes() == saved
    for invalid in (saved + saved, saved.replace(b'rh3 ', b'other '), b'rh3 ssh-ed25519 AAAA'):
        pin.write_bytes(invalid)
        identity(root, False)
    pin.unlink()
    pin.symlink_to(root / 'body.pub')
    identity(root, False)
    print('PASS offline fingerprints, no private keys, missing, duplicate, malformed and unsafe records')
