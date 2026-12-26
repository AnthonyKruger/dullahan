"""v0.6 through v0.9 one-Head profiles and the signed, single-command USB protocol."""
import base64
import getpass
import hashlib
import ipaddress
import os
import re
import resource
import secrets
import subprocess as sp
import tempfile
import warnings

import head_identity as head
import saved_wifi
import discovery

ROOT = head.PROFILE.parent / 'v0.6'
ACTIONS = ('status', 'boot', 'inspect', 'health', 'layout', 'mounts', 'check',
           'reboot', 'fastboot', 'slot', 'confirm', 'identity', 'wifi', 'network',
           'disconnect', 'start', 'stop', 'run', 'auto-ssh', 'forget', 'reconnect')
END = rb'(?:^|\n)(?:DENIED|DONE)\r?\n'


def private_terminal():
    if not all(os.isatty(i) for i in range(3)):
        raise ValueError('Use a private interactive terminal.')
    warnings.simplefilter('error', getpass.GetPassWarning)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def encode(raw):
    data = bytes.fromhex(raw)
    checksum = hashlib.sha256(data).digest()[:3]
    code = base64.b32encode(data + checksum).decode()
    return '-'.join(code[i:i+7] for i in range(0, len(code), 7))


def decode(code):
    compact = code.replace('-', '').replace(' ', '').upper()
    if re.fullmatch('[A-Z2-7]{56}', compact):
        raw = base64.b32decode(compact)[:32].hex()
        if secrets.compare_digest(encode(raw).replace('-', ''), compact):
            return raw
    raise ValueError('Check the security key spelling and checksum.')


def profile(which):
    head.check(ROOT, True)
    head.check(ROOT / which)
    name = (ROOT / which).read_text()
    if not re.fullmatch(r'head-[a-f0-9]{24}', name):
        raise ValueError('Invalid Head profile pointer')
    head.PROFILE = ROOT / name
    head.check(head.PROFILE, True)


def select(which='current'):
    if not os.path.lexists(ROOT / which):
        raise ValueError('No matching Head. Use recover with the security key or resume a pending transfer.')
    profile(which)
    return head.public()


def point(which):
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as f:
        f.write(head.PROFILE.name.encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, ROOT / which)
    directory = os.open(ROOT, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def activate():
    point('current')
    (ROOT / 'pending').unlink(missing_ok=True)


def unlock(store=None):
    """Use a user-scoped, machine-bound credential. Never fall back to plaintext."""
    name = 'dullahan-' + hashlib.sha256(head.public()).hexdigest()
    command = ['systemd-creds', '--user', '--no-ask-password', '--name=' + name]
    path = head.PROFILE / 'unlock.cred'

    def creds(data, *args):
        try:
            return sp.run([*command, *args, '-', '-'], input=data, capture_output=True,
                          check=True, timeout=20).stdout
        except (OSError, sp.SubprocessError) as error:
            raise ValueError('Head credential unavailable. Check systemd-creds --user on the paired PC.') from error

    def read(blob):
        value = creds(blob, '--refuse-null', 'decrypt')
        if not re.fullmatch(rb'[0-9a-f]{64}', value) or (store is not None and
                not secrets.compare_digest(store.encode(), value)):
            raise ValueError('Head credential verification failed.')
        return value.decode('ascii')

    if store is not None:
        if not re.fullmatch('[0-9a-f]{64}', store):
            raise ValueError('Invalid Head unlock secret.')
        blob = creds(store.encode(), 'encrypt')
        read(blob)
        head.save(path.name, blob)
        directory = os.open(head.PROFILE, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    if not os.path.lexists(path):
        raise ValueError('Missing Head credential. Migrate the v0.6 keyring entry or recover.')
    head.check(path)
    return read(path.read_bytes())


def prepare(replacing=False):
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    head.check(ROOT, True)
    previous = None
    if os.path.lexists(ROOT / 'current'):
        if not replacing:
            raise ValueError('Head already configured. Use recover for replacement.')
        # A missing local private key is a reason to recover. Preserve the
        # existing Body pin independently of that key.
        profile('current')
        if os.path.lexists(head.PROFILE / 'known_hosts'):
            previous = head.pin()
        elif os.path.lexists(head.PROFILE / 'address'):
            raise ValueError('Missing Body pin.')
    if os.path.lexists(ROOT / 'pending'):
        print('An earlier pairing may have completed. Use dullahan resume to check it first.')
        if input('Create a fresh replacement instead? [y/N] ').lower() != 'y':
            raise ValueError('Cancelled')
    head.PROFILE = ROOT / ('head-' + secrets.token_hex(12))
    public = head.prepare()
    if previous:
        head.save('known_hosts', head.ALIAS.encode() + b' ' + previous + b'\n')
    owner = unlock(secrets.token_hex(32))
    recovery = secrets.token_hex(32)
    print('Head', head.fingerprint(public))
    print('Save this new security key offline. The Head will not store it.')
    print(encode(recovery))
    if decode(getpass.getpass('Enter the saved security key to confirm: ')) != recovery:
        raise ValueError('Security key did not match. No changes to the Body.')
    point('pending')
    return public.split()[1].decode(), owner, recovery


def answers():
    public, owner, recovery = prepare()
    return [('Head public key', public), ('Head unlock (hidden)', owner),
            ('Repeat Head unlock', owner), ('Saved code (hidden)', recovery),
            ('Repeat Saved code', recovery)]


def sign(nonce, action, arg, payload, unattended=False):
    digest = hashlib.sha256(payload.encode()).hexdigest() if payload else '-'
    message = f'D6 {nonce} {action} {arg} {digest}\n'.encode()
    # The watcher signs when a device attaches, with nobody at the keyboard.
    # It must never open a passphrase prompt or wait on one.
    quiet = dict(timeout=10, start_new_session=True, stderr=sp.DEVNULL,
                 env={**os.environ, 'SSH_ASKPASS_REQUIRE': 'never'}) if unattended else {}
    signature = sp.check_output(['ssh-keygen', '-q', '-Y', 'sign', '-n', 'dullahan-v06',
                                 '-f', head.PROFILE/'client'], input=message, **quiet)
    return f'{action} {arg} {digest} '.encode() + base64.b64encode(signature)


def challenge(fd, send, wait, *, server=False):
    tag = b'' if server else rb'(?: D7)?'
    pattern = rb'D6 [0-9a-f]{64}' + tag + rb'\r?\n|' + END
    greeting = wait(fd, pattern, 15, send)
    matches = re.findall(rb'^D6 ([0-9a-f]{64})' + tag + rb'$', greeting, re.M)
    if len(matches) != 1 or re.search(END, greeting):
        raise ValueError('Missing or expired USB challenge. No signed command sent.')
    return matches[0].decode()


def request(fd, send, wait, action, arg='-', payload='', wifi=None):
    nonce = challenge(fd, send, wait)
    send(fd, sign(nonce, action, arg, payload) + b'\r')
    if payload:
        reply = wait(fd, rb'(?:^|\n)KEY\r?\n|' + END, 30)
        if reply.endswith(b'KEY\n'):
            send(fd, payload.encode() + b'\r')
            reply = wait(fd, END, 300)
    elif wifi:
        reply = wifi(fd, send, wait)
    elif action in ('reboot', 'fastboot'):
        try:
            reply = wait(fd, END, 15)
        except (OSError, SystemExit) as error:
            raise ValueError('Restart requested. USB closed or timed out. Verify after reconnecting.') from error
    else:
        reply = wait(fd, END, 90)
    delay = re.search(rb'^WAIT ([0-9]+)$', reply, re.M)
    if delay:
        hint = ' Keep the Body powered on.'
        if action == 'recover':
            hint += ' Keep both security keys. Paired boot has a separate counter.'
        raise ValueError(f'Body cooldown. Retry after {int(delay[1])} seconds.' + hint)
    if not reply.endswith(b'DONE\n'):
        if action == 'wifi-undo':
            if b'Run wifi disconnect first.' in reply.splitlines():
                raise ValueError('Run dullahan usb disconnect before undo.')
            raise ValueError('Wi-Fi undo refused. Check wifi_undo=yes with dullahan usb network.')
        if action in ('wifi-list', 'remember'):
            # Do not report an active temporary session as a successful save.
            if b'Run wifi disconnect first.' in reply.splitlines():
                raise ValueError('Run dullahan usb disconnect before saving a different network.')
            if b'Requesting IPv4 lease...' in reply.splitlines() and b'Associated but DHCP failed.' not in reply.splitlines():
                raise ValueError('Save unconfirmed. Check dullahan usb network.')
            return wifi_result(fd, send, wait, reply)
        if action == 'auto-ssh':
            raise ValueError('Automatic SSH change refused. Check the saved network, Body pin and Head address.')
        if action == 'reconnect':
            if b'Association timed out. Check the password, signal and WPA2 support.' in reply.splitlines():
                raise ValueError('Wi-Fi association timed out. The Body will retry the saved network. Check dullahan usb network.')
            if b'Associated but DHCP failed.' in reply.splitlines():
                raise ValueError('Wi-Fi joined but DHCP failed. The Body will retry the saved network.')
            raise ValueError('Reconnect failed. Check the saved network with dullahan usb network.')
        if wifi:
            return wifi_result(fd, send, wait, reply)
        raise ValueError('Body refused authentication or command. Check the active slot and credentials.')
    return reply[:-5]


def wifi_result(fd, send, wait, reply):
    # The gate deliberately hides authentication failures. Only surface
    # recognized diagnostics, never echo an arbitrary response or password.
    reasons = {
        b'No compatible 2.4 GHz WPA2 networks found.': 'No compatible 2.4 GHz WPA2 networks found.',
        b'No compatible WPA2 networks on this band.': 'No compatible WPA2 networks on this band.',
        b'Unexpected Wi-Fi frequency.': 'Unexpected Wi-Fi frequency. Check the selected band.',
        b'Invalid selection.': 'Invalid network selection.',
        b'Association timed out. Check the password, signal and WPA2 support.':
            'Wi-Fi association timed out. Check the password, signal and WPA2 support.',
        b'Associated but DHCP failed.': 'Wi-Fi joined but DHCP failed to assign an address.',
        b'Supplicant startup failed.': 'The Wi-Fi supplicant could not start.',
        b'An uplink already exists.': 'An uplink already exists. Check usb network.',
        b'Wi-Fi startup in progress or failed. Inspect /run/wifi/start.log.':
            'Wi-Fi startup is pending or failed. Check usb network.',
        b'Wi-Fi initialization failed. Inspect /run/wifi/start.log over USB.':
            'Wi-Fi initialization failed on the Body.',
    }
    lines = reply.splitlines()
    for marker, reason in reasons.items():
        if marker in lines:
            raise ValueError(reason)
    if b'Run wifi disconnect first.' in lines or b'Requesting IPv4 lease...' in lines:
        # Allow getty to reopen. Check the resulting state with a new
        # signature without resending the password or restarting the radio.
        state = request(fd, send, wait, 'network')
        if b'wpa_state=COMPLETED' in state.splitlines() and re.search(rb'^ip_address=[0-9.]+$', state, re.M):
            return b'Wi-Fi is connected.\n' + state
        raise ValueError('A Wi-Fi session exists without a verified address. Use usb disconnect before retrying.')
    raise ValueError('Wi-Fi request denied. Check usb status with the current Head. '
                     'Wi-Fi requires the running server. Use usb boot on locked B.')


def display(reply):
    # USB text can include network names or untrusted terminal controls.
    print(''.join(c if c.isprintable() or c == '\n' else '?' for c in reply.decode(errors='replace')), end='')


def join(fd, send, wait):
    scan = wait(fd, rb'Network number \(Enter cancels\): |' + END, 90)
    if not scan.endswith(b'cancels): '):
        return scan
    display(scan)
    number = input()
    if not re.fullmatch('[0-9]{1,4}', number):
        send(fd, b'\r')
        raise ValueError('Cancelled')
    send(fd, number.encode() + b'\r')
    prompt = wait(fd, rb'WPA2 password \(hidden\): |' + END, 15)
    if not prompt.endswith(b'(hidden): '):
        return prompt
    password = getpass.getpass('WPA2 password: ')
    if not re.fullmatch('[ -~]{8,63}', password):
        send(fd, b'\r')
        raise ValueError('Invalid WPA2 password')
    send(fd, password.encode() + b'\r')
    return wait(fd, END, 90)


def usb(mode, action, value, open_port, send, wait):
    private_terminal()
    arg, payload = '-', ''
    if mode == 'recover':
        current = decode(getpass.getpass('Current security key: '))
        print('Recovery replaces the Head and security key and stops SSH. Trust the physical USB path and boot image.')
        if input('Replace ownership on this Body? [y/N] ').lower() != 'y':
            raise ValueError('Cancelled')
        arg, owner, code = prepare(True)
        payload = f'{current} {owner} {code}'
        action = 'recover'
    else:
        select('pending' if mode == 'resume' else 'current')
        action = action or 'status'
        if action == 'wifi' and value in ('save', 'save5', 'undo'):
            action = 'wifi-' + value
        elif action not in ACTIONS or bool(value) != (action in ('start', 'run', 'auto-ssh')):
            raise ValueError('Use usb wifi [save|save5|undo], usb auto-ssh on|off|HEAD_IPV4, usb start HEAD_IPV4, usb run "COMMAND" or usb ACTION')
        if action == 'auto-ssh' and value != 'on':
            arg = saved_wifi.ssh_policy(value)
        if action == 'boot' and os.path.lexists(head.PROFILE / 'boot.sha256'):
            raise ValueError('Use dullahan auto boot with the pinned Body. Legacy unlock refused.')
        if action in ('boot', 'inspect'):
            if input('Release unlock to this trusted USB Body? Boot integrity unknown. [y/N] ').lower() != 'y':
                raise ValueError('Cancelled')
            payload = unlock()
        if action == 'start':
            if not os.path.lexists(head.PROFILE / 'known_hosts'):
                raise ValueError('Pin the Body first with dullahan usb identity.')
            head.pin()
            arg = str(ipaddress.IPv4Address(value))
        if action == 'run':
            arg = base64.b64encode(value.encode()).decode()
            if len(arg) > 2048:
                raise ValueError('Command too long')
    fd = open_port()
    try:
        if action == 'auto-ssh' and value == 'on':
            state = request(fd, send, wait, 'network')
            address = saved_wifi.route_to_body(state)
            arg = saved_wifi.ssh_policy(address)
            if any(line in (b'discovery=off', b'discovery=on') for line in state.splitlines()):
                arg = arg.replace(',', ',d9-', 1)
                print('Enabling signed LAN discovery with automatic SSH.')
            print('Allowing paired Head at', address)
        if action in ('wifi-save', 'wifi-save5'):
            reply = saved_wifi.remember(request, fd, send, wait, five=action == 'wifi-save5')
        else:
            reply = request(fd, send, wait, action, arg, payload, join if action == 'wifi' else None)
    except OSError as exc:
        if mode == 'recover':
            raise ValueError(
                'Transfer unconfirmed. Keep both security keys and run dullahan resume '
                'on this Head before starting another recovery.'
            ) from exc
        raise
    finally:
        os.close(fd)
    if mode in ('recover', 'resume'):
        if mode == 'resume' and reply.strip() not in (b'D6 recovery', b'D6 boot', b'D6 server'):
            raise ValueError('Unexpected status. Pending Head unchanged.')
        if mode == 'recover' and b'ROTATED' not in reply.splitlines():
            raise ValueError('Transfer unconfirmed. Check with dullahan resume.')
        activate()
    if action in ('network', 'reconnect', 'auto-ssh'):
        saved_wifi.update_address(reply)
    if action == 'auto-ssh':
        discovery.configure(value == 'on' and b'discovery=on' in reply.splitlines())
    elif action == 'wifi-undo':
        discovery.configure(b'discovery=on' in reply.splitlines())
    elif action in ('forget', 'wifi-save', 'wifi-save5'):
        discovery.configure(False)
    if action in ('identity', 'start'):
        keys = re.findall(rb'^BODY (\S+)$', reply, re.M)
        if len(keys) != 1:
            raise ValueError('Missing Body key')
        body = b'ssh-ed25519 ' + keys[0]
        print('Body', head.fingerprint(body))
        pin = head.PROFILE / 'known_hosts'
        if os.path.lexists(pin):
            if body != head.pin():
                raise ValueError('Body key changed. Connection refused.')
        elif action == 'identity' and not os.path.lexists(head.PROFILE / 'address'):
            if input('Pin this trusted USB Body? [y/N] ').lower() != 'y':
                raise ValueError('Cancelled')
            head.save('known_hosts', head.ALIAS.encode() + b' ' + body + b'\n')
        else:
            raise ValueError('Missing Body pin')
        if action == 'start':
            ip, = re.findall(rb'^ONLINE ([0-9.]+)$', reply, re.M)
            address = str(ipaddress.IPv4Address(ip.decode()))
            head.save('address', address.encode())
            if discovery.enabled():
                print('Discovery is paused for this manual session. Use dullahan connect', address)
    display(reply)
