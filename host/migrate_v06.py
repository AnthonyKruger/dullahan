"""Transfer just this Head's v0.6 Secret Service entry to systemd-creds."""
import os
import resource
import secrets
import subprocess as sp
import sys
from pathlib import Path

import head_identity as head
import ownership


def migrate():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    public = ownership.select()
    attrs = ['application', 'dullahan-v06', 'head', head.fingerprint(public)]
    value = sp.check_output(['secret-tool', 'lookup', *attrs], timeout=90).strip()
    if os.path.lexists(head.PROFILE / 'unlock.cred'):
        if not secrets.compare_digest(ownership.unlock().encode(), value):
            raise ValueError('Existing credential differs. Both copies preserved.')
    else:
        ownership.unlock(value.decode('ascii'))
    probe = sp.check_output([sys.executable, '-c',
        'import ownership as c,sys; c.select(); sys.stdout.write(c.unlock())'],
        cwd=Path(__file__).resolve().parent)
    if not secrets.compare_digest(probe, value):
        raise ValueError('Independent verification failed. Wallet entry preserved.')
    print('Verified identical credential in a fresh process.', flush=True)
    sp.run(['secret-tool', 'clear', *attrs], check=True, timeout=30)
    print('Removed this Head’s legacy wallet entry.')


if __name__ == '__main__':
    migrate()
