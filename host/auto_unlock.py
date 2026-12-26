"""Pinned TLS 1.3 over a USB serial port, limited to a single boot request."""
import hashlib
import os
from pathlib import Path
import re
import resource
import secrets
import select
import signal
import ssl
import subprocess as sp
import time

import head_identity as head
import ownership as cli
from usb_gate import Gate


def pin():
    path = head.PROFILE / 'boot.sha256'
    head.check(path)
    saved = path.read_bytes()
    if not re.fullmatch(b'[0-9a-f]{64}', saved):
        raise ValueError('Invalid Body boot pin')
    return saved


def enroll(fd, send, wait):
    if os.path.lexists(head.PROFILE / 'boot.sha256'):
        raise ValueError('A Body boot pin already exists. Refusing to replace it.')
    reply = cli.request(fd, send, wait, 'pin')
    pins = re.findall(rb'^PIN ([0-9a-f]{64})$', reply, re.M)
    if len(pins) != 1:
        raise ValueError('Expected one Body boot pin from locked v0.7 B.')
    head.save('boot.sha256', pins[0])
    print('Pinned boot certificate SHA256', pin().decode())


class Cable:
    """A bounded byte stream. TLS records must never pass through line cleanup."""
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.deadline = time.monotonic() + 35
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()

    def ready(self, read, write):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0 or not any(select.select(read, write, [], remaining)[:2]):
            raise ValueError('USB handshake timed out.')

    def send(self, data):
        while data:
            self.ready([], [self.writer])
            n = os.write(self.writer, data)
            if not n:
                raise ValueError('USB disconnected.')
            data = data[n:]

    def receive(self, size):
        self.ready([self.reader], [])
        data = os.read(self.reader, size)
        if not data:
            raise ValueError('USB disconnected.')
        return data

    def line(self):
        data = bytearray()
        while len(data) < 1024:
            data.extend(self.receive(1))
            if data.endswith(b'\n'):
                return bytes(data).rstrip(b'\r\n')
        raise ValueError('Oversized USB greeting.')

    def exchange(self, operation, *args):
        while True:
            try:
                result = operation(*args)
            except ssl.SSLWantReadError:
                self.send(self.outgoing.read())
                self.incoming.write(self.receive(16384))
            else:
                self.send(self.outgoing.read())
                return result

    def connect(self, expected):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.check_hostname = False
        # Physical enrollment supplies the trust anchor. Before sending
        # any application data, verify the exact authenticated certificate.
        context.verify_mode = ssl.CERT_NONE
        tls = context.wrap_bio(self.incoming, self.outgoing)
        self.exchange(tls.do_handshake)
        actual = hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest().encode()
        if not secrets.compare_digest(actual, expected):
            raise ValueError('Body boot certificate changed. Unlock withheld.')
        return tls


def ratcheted():
    """True once this pairing has unlocked through the in-session clock."""
    path = head.PROFILE / 'boot.level'
    if not os.path.lexists(path):
        return False
    head.check(path)
    if path.read_bytes() != b'11':
        raise ValueError('Invalid unlock protocol record.')
    return True


def boot(reader, writer, allowed=lambda: True, *, legacy_once=False):
    expected = pin()
    public = head.public().split()[1]
    wire = Cable(reader, writer)
    wire.send(b'\r')
    # Retry only a lost blank wake, within the original handshake deadline.
    # Even one byte of a greeting rules out sending another wake.
    if not select.select([reader], [], [], Gate.WAKE_TIMEOUT)[0]:
        wire.send(b'\r')
    modern = False
    for _ in range(8):
        line = wire.line()
        if line == b'D11':
            modern = True
            continue
        if re.fullmatch(rb'D6 [0-9a-f]{64}', line):
            # On v0.7 the same gadget is still bound after switch_root.
            wire.send(b'cancel\r')
            # Drain the complete command response before releasing the
            # port. Otherwise the next CLI call sees DONE as its challenge.
            for _ in range(4):
                if wire.line() in (b'DONE', b'DENIED'):
                    return False
            raise ValueError('Unexpected server probe response.')
        if re.fullmatch(rb'D6 [0-9a-f]{64} D7', line):
            break
    else:
        raise ValueError('Missing v0.7 greeting.')
    nonce = line.split()[1]
    if legacy_once and (modern or not ratcheted()):
        raise ValueError('Rollback is only for a previously upgraded pairing on a legacy Body.')
    if modern:
        # v0.11 takes the clock inside the pinned session. Sign nothing yet.
        wire.send(b'auto\r')
    elif ratcheted() and not legacy_once:
        raise ValueError('Body offered the older unlock protocol. Unlock withheld.')
    else:
        # v0.10 verifies a nonce-bound clock sample after the normal pinned
        # handshake. Older D7 gates ignore arguments to "auto". This is signed
        # before the Body proves its pin, so it must authorize nothing else.
        wire.send(cli.sign(nonce.decode(), 'auto', str(int(time.time())), '', unattended=True) + b'\r')
    response = wire.line()
    if re.fullmatch(rb'WAIT [0-9]+', response):
        raise ValueError('Body cooldown active. Automatic retry suppressed.')
    if response != b'TLS':
        raise ValueError('Body refused TLS. Unlock withheld.')
    tls = wire.connect(expected)

    def expect(message):
        received = bytearray()
        while len(received) < len(message):
            received.extend(wire.exchange(tls.read, len(message) - len(received)))
            if not message.startswith(received):
                raise ValueError('Body challenge or authorized Head mismatch.')
        if received != message:
            raise ValueError('Incomplete TLS response.')

    challenge = (b'D11 ' if modern else b'D7 ') + nonce + b' ' + public + b' boot\n'
    expect(challenge)
    namespace = 'dullahan-v07-boot'
    if modern:
        # One signature now covers the boot request and the clock sample.
        when = b'%010d' % int(time.time())
        wire.exchange(tls.write, when)
        challenge = challenge[:-1] + b' ' + when + b'\n'
        namespace = 'dullahan-v11-boot'
    proof = sp.run(['ssh-keygen', '-q', '-Y', 'sign', '-n', namespace,
                    '-f', head.PROFILE/'client'], input=challenge, capture_output=True,
                   check=True, timeout=10, start_new_session=True,
                   env={**os.environ, 'SSH_ASKPASS_REQUIRE': 'never'}).stdout
    if not 0 < len(proof) <= 768:
        raise ValueError('Invalid Head signature.')
    wire.exchange(tls.write, len(proof).to_bytes(2, 'big') + proof)
    expect(b'KEY\n')
    if not allowed():
        raise ValueError('Desktop unavailable. Unlock withheld.')
    secret = cli.unlock().encode('ascii')
    if not allowed():
        raise ValueError('Desktop unavailable. Unlock withheld.')
    wire.exchange(tls.write, secret)
    expect(b'OK\n')
    if modern and not ratcheted():
        # From here on, never sign for this Body before it proves its pin.
        head.save('boot.level', b'11')
    return True


def desktop():
    def query(*args):
        return sp.check_output(['loginctl', *args], timeout=4, stderr=sp.DEVNULL).splitlines()
    session = query('show-user', str(os.getuid()), '-p', 'Display', '--value')
    if len(session) != 1 or not session[0]:
        return False
    flags = set(query('show-session', session[0], '-p', 'Active', '-p', 'Remote',
                      '-p', 'LockedHint', '-p', 'Type'))
    return {b'Active=yes', b'Remote=no', b'LockedHint=no'} <= flags and bool(
        flags & {b'Type=x11', b'Type=wayland'})


def attachment(find_phone):
    try:
        path = find_phone()
        for device in (Path('/sys/class/tty') / path.name).resolve().parents:
            if (device/'idVendor').exists():
                if (device/'bcdDevice').read_text().strip() == '0107':
                    return path, device.name, (device/'devnum').read_text().strip(), path.stat().st_ino
                break
    except (SystemExit, FileNotFoundError):
        pass
    return None


def once(port, connect, allowed, gate, *, legacy_once=False):
    fd = connect(port, interactive=False)
    try:
        gate.settle()
        os.set_blocking(fd, False)
        if not boot(fd, fd, allowed, legacy_once=legacy_once):
            gate.completed()
            print('No locked v0.7 boot request.')
            return
        wire = Cable(fd, fd)
        wire.deadline = time.monotonic() + 120
        verified = False
        for _ in range(128):
            line = wire.line()
            if b'Verified system' in line:
                verified = True
            if line in (b'DENIED', b'DONE'):
                gate.completed()
                if line == b'DONE' and verified:
                    print('Paired Body unlocked. Verified system handoff requested.')
                    return
                break
        raise ValueError('Unlock sent, boot unconfirmed. Check usb status.')
    finally:
        os.close(fd)


def watch(find_phone, connect, gate):
    previous = None
    while True:
        time.sleep(1)
        try:
            device = attachment(find_phone)
            if not device:
                previous = None
                continue
            if device == previous or not os.access(device[0], os.R_OK | os.W_OK):
                continue
            cli.select()
            if not (head.PROFILE/'boot.sha256').exists() or not desktop():
                continue
            # Mark before I/O. Never loop on mismatches, timeouts or cooldowns.
            previous = device
            public = head.public()

            def allowed():
                return desktop() and attachment(find_phone) == device and cli.select() == public

            once(device[0], connect, allowed, gate)
        except (OSError, ValueError, sp.SubprocessError, SystemExit) as error:
            # Do not log the command, profile path, helper output or challenge.
            if (isinstance(error, (sp.CalledProcessError, sp.TimeoutExpired))
                    and isinstance(error.cmd, list) and error.cmd[:1] == ['ssh-keygen']):
                print('Automatic unlock stopped. Head signing failed. For a protected key, '
                      'check ssh-add and the watcher session’s SSH_AUTH_SOCK before reconnecting.',
                      flush=True)
            else:
                print('Automatic unlock stopped:', type(error).__name__, flush=True)


def command(action, find_phone, connect, send, wait):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if action == 'watch':
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        return watch(find_phone, connect, wait)
    if action not in ('pair', 'boot', 'status', 'rollback'):
        raise ValueError('Use auto pair, auto boot, auto rollback, auto status or auto watch.')
    cli.select()
    if action == 'status':
        print('Pinned boot certificate SHA256', pin().decode())
        print('Automatic boot protocol:', 'D11 only' if ratcheted() else 'D7 or D11')
        print('Desktop eligible' if desktop() else 'Desktop locked or unavailable')
        return
    if action in ('boot', 'rollback'):
        if not desktop():
            raise ValueError('Unlock the paired desktop first.')
        if action == 'rollback':
            cli.private_terminal()
            if not ratcheted():
                raise ValueError('No D11 record. Use auto boot.')
            print('Legacy boot signs the clock before checking the Body pin. Use only a verified v0.10 image and trusted USB.')
            if input('Allow one legacy boot, keeping D11 required for the watcher? [y/N] ').lower() != 'y':
                raise ValueError('Cancelled')
        return once(find_phone(), connect, desktop, wait, legacy_once=(action == 'rollback'))
    cli.private_terminal()
    if os.path.lexists(head.PROFILE / 'boot.sha256'):
        raise ValueError('A boot certificate is already pinned.')
    print('Use a trusted cable and verified boot image. This software identity can be copied.')
    if input('Trust this locked Body for automatic USB unlock? [y/N] ').lower() != 'y':
        raise ValueError('Cancelled')
    fd = connect(find_phone())
    try:
        enroll(fd, send, wait)
    finally:
        os.close(fd)
