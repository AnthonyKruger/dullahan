"""Software fixtures only, with no phone or pairing access."""
import secrets
import tempfile
import subprocess as sp
from verify import verify

nonce = secrets.token_bytes(32)
key = sp.check_output(['openssl', 'genpkey', '-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:P-256'])
pub = sp.check_output(['openssl', 'pkey', '-pubout', '-outform', 'DER'], input=key)
# Feed the private key through stdin and the public challenge through a file.
with tempfile.NamedTemporaryFile() as challenge:
    challenge.write(nonce)
    challenge.flush()
    sig = sp.check_output(['openssl', 'dgst', '-sha256', '-sign', '/dev/stdin', challenge.name], input=key)
reply = f'PUBLIC_DER={pub.hex()}\nSIGNATURE_DER={sig.hex()}\nTEST_KEY_DELETED\n'
assert 'SHA256:' in verify(nonce.hex(), reply)
for n, text in [(secrets.token_hex(32), reply), (nonce.hex(), reply * 2),
                (nonce.hex(), reply.replace('TEST_KEY_DELETED', '')),
                (nonce.hex(), 'STOP Keymaster unavailable to client')]:
    try:
        verify(n, text)
    except (sp.CalledProcessError, ValueError):
        continue
    raise AssertionError('invalid response accepted')
print('P-256 signature and SSH fingerprint passed, four invalid responses rejected')
