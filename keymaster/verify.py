"""Verify possession only. Never enroll a key or infer hardware trust."""
import re
import subprocess as sp
import sys
import tempfile
from pathlib import Path


def verify(nonce, transcript):
    if not re.fullmatch('[0-9a-f]{64}', nonce):
        raise ValueError('expected fresh Head challenge')
    lines = transcript.splitlines()
    if any(line.startswith('STOP') for line in lines) or lines.count('TEST_KEY_DELETED') != 1:
        raise ValueError('incomplete probe or cleanup')

    def field(name, limit):
        items = [line[len(name)+1:] for line in lines if line.startswith(name+'=')]
        if len(items) != 1 or len(items[0]) > limit or not re.fullmatch('[0-9a-f]+', items[0]):
            raise ValueError(name)
        return bytes.fromhex(items[0])

    with tempfile.TemporaryDirectory() as tmp:
        def run(*args, data=None):
            return sp.run(args, cwd=tmp, check=True, input=data, stdout=sp.PIPE, stderr=sp.PIPE).stdout

        public = field('PUBLIC_DER', 182)
        run('openssl', 'pkey', '-pubin', '-inform', 'DER', '-out', 'key.pem', data=public)
        ssh = run('ssh-keygen', '-i', '-m', 'PKCS8', '-f', 'key.pem')
        if not ssh.startswith(b'ecdsa-sha2-nistp256 '):
            raise ValueError('expected P-256')
        Path(tmp, 'sig').write_bytes(field('SIGNATURE_DER', 144))
        run('openssl', 'dgst', '-sha256', '-verify', 'key.pem', '-signature', 'sig',
            data=bytes.fromhex(nonce))
        Path(tmp, 'key.pub').write_bytes(ssh)
        return run('ssh-keygen', '-l', '-E', 'sha256', '-f', 'key.pub').decode().strip()


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit('usage: verify.py HEAD_NONCE_HEX TRANSCRIPT')
    try:
        print(verify(sys.argv[1], Path(sys.argv[2]).read_text()))
    except (OSError, ValueError, sp.CalledProcessError) as err:
        sys.exit(f'Probe rejected ({err})')
    print('Signature verified. Hardware attestation remains unverified.')
