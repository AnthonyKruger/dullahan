"""Trusted USB installer for the RH3 v0.2.1 development console only."""
import getpass
import hashlib
import os
import re
import resource
import secrets
import signal
import warnings
from pathlib import Path

CONFIRM = 'ERASE RH3 USERDATA 50'


def secret(label, minimum):
    while True:
        value = getpass.getpass(f'{label} ({minimum} to 128 printable ASCII characters): ')
        if not (minimum <= len(value) <= 128 and value.isascii() and
                value.isprintable() and value.strip() == value):
            print('Check length and characters. Avoid leading and trailing spaces.')
        elif getpass.getpass('Repeat to confirm: ') == value:
            return value
        else:
            print('Entries did not match.')


def answers():
    name = input('Administrator username: ')
    if not re.fullmatch('[a-z][a-z0-9_-]{0,30}', name) or name in {
        'root', 'daemon', 'bin', 'sys', 'nobody', 'operator', 'sshd', 'system', 'shell', 'sync'
    }:
        raise ValueError('Invalid or reserved administrator name.')
    mode = input('Encrypt internal storage? [Y/n] ').strip().lower()
    if mode not in ('', 'y', 'yes', 'n', 'no'):
        raise ValueError('Use yes or no.')
    encrypted = mode in ('', 'y', 'yes')
    if not encrypted:
        print('Plain ext4. Physical access permits offline reading and modification.')
    owner = secret('Administrator password', 16)
    fields = [('Administrator username', name), ('Encrypt internal storage? [Y/n]', 'y' if encrypted else 'n'),
              ('Admin password (hidden)', owner), ('Repeat Admin password', owner)]
    if encrypted:
        print('Save a separate, random recovery secret offline before proceeding.')
        key = secret('Saved recovery secret', 32)
        if key == owner:
            raise ValueError('Recovery secret must be different.')
        fields.extend([('Separate saved recovery secret (hidden)', key),
                       ('Repeat Separate saved recovery secret', key)])
    return fields


def install(fd, root, command, upload, send, wait, check_only, version="v0.4.2"):
    if version not in ("v0.4.2", "v0.5", "v0.6"):
        raise ValueError("Unknown installer")
    if not all(os.isatty(i) for i in range(3)):
        raise ValueError('Use a private interactive terminal.')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    warnings.simplefilter('error', getpass.GetPassWarning)
    kit = root/'output'/version/'installer'
    # The kit must not be able to supply its own trust manifest.
    manifest = Path(__file__).resolve().parents[1]/'docs/releases'/f'{version}-installer.sha256'
    pins = {n: sha for sha, n in (line.split() for line in manifest.read_text().splitlines())}
    if set(pins) != {'launch','bundle.tgz'} or any(not re.fullmatch('[a-f0-9]{64}', v) for v in pins.values()):
        raise ValueError('Invalid trusted installer manifest.')
    files = {n: (kit/n).read_bytes() for n in ['launch', 'bundle.tgz']}
    for n, data in files.items():
        if hashlib.sha256(data).hexdigest() != pins[n]:
            raise ValueError('Unverified installer kit.')
    print('RH3 development installer. Boot integrity is unverified. A write erases Android data.')
    print('Before installing, verify the stock backup and save personal files separately.')
    print(f'RH3 {version}. Use a trusted USB cable. Keep power connected.')
    stage = command(fd, 'umask 077; busybox mktemp -d /run/dullahan.XXXXXX').decode()
    if not re.fullmatch(r'/run/dullahan\.[A-Za-z0-9]{6}', stage):
        raise ValueError('Unexpected staging directory.')
    print('Transferring kit to RAM. This can take several minutes.', flush=True)
    for n, data in files.items():
        upload(fd, stage+'/'+n, data)
    run = (f'cd {stage} && test "$(busybox sha256sum launch)" = "{pins["launch"]}  launch" '
           '&& busybox unshare -m --propagation private /bin/sh launch')
    cleanup = f'cd {stage} && busybox rmdir jail && busybox rm launch bundle.tgz && cd / && busybox rmdir {stage}'
    pin = pins['bundle.tgz']
    reply = command(fd, f'{run} check {pin}; echo CHECK_RC=$?')
    if not reply.endswith(b'CHECK_ONLY\nCHECK_RC=0'):
        raise ValueError('Installer preflight refused. No formatting attempted.')
    print('Both slots and the RH3 userdata target passed preflight.')
    proceed = False
    try:
        if check_only:
            return
        if version != "v0.6":
            fields = answers()
        print('This destroys Android userdata on RH3 partition 50. It does not flash boot images.')
        if input(f'Type {CONFIRM} to continue: ') != CONFIRM:
            print('Cancelled.')
            return
        if version == "v0.6":
            # Enrollment persists a pending profile, so confirm before creating it.
            import ownership
            fields = ownership.answers()
        proceed = True
    finally:
        command(fd, cleanup if not proceed else f'cd {stage} && busybox rmdir jail')
    token = secrets.token_hex(8)
    end = f'FIN_{token} '.encode()
    print('Keep this terminal open until verification completes.', flush=True)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    script = f'( {run} install {pin} ); printf "FIN_%s %s\\n" {token} "$?"'
    send(fd, script.encode()+b'\r')
    for prompt, value in fields+[('Type '+CONFIRM+' to proceed', CONFIRM)]:
        marker = prompt.encode()
        response = wait(fd, re.escape(marker)+rb'\r?\n|'+end+rb'[0-9]+\r?\n', 60)
        if end in response or marker not in response:
            raise ValueError('Installer stopped before erase confirmation.')
        send(fd, value.encode()+b'\r')
    result = wait(fd, end+rb'[0-9]+\r?\n', 600)
    if b'PROVISION_VERIFIED\n' not in result or end+b'0\n' not in result:
        raise ValueError('Installation incomplete. Do not retry. Inspect from recovery.')
    if version == "v0.6":
        ownership.activate()
    print('PROVISION_VERIFIED. Storage closed. The boot slots have not changed.')
    command(fd, cleanup)
