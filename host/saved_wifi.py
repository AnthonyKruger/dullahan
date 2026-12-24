"""v0.8 signed USB onboarding and SSH policy for the current Head."""
import getpass
import hashlib
import ipaddress
import os
import re
import socket

import head_identity as head

PRIVATE = tuple(map(ipaddress.IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))


def ipv4(value):
    ip = ipaddress.IPv4Address(value)
    if not any(ip in net for net in PRIVATE):
        raise ValueError('Use a private LAN IPv4 address.')
    return str(ip)


def ssh_policy(value):
    if value == 'off':
        return 'off'
    if not os.path.lexists(head.PROFILE/'known_hosts'):
        raise ValueError('Pin the Body first with dullahan usb identity.')
    return ipv4(value) + ',' + head.pin().split()[1].decode('ascii')


def route_to_body(reply):
    candidates = set(re.findall(rb'^ip_address=([0-9.]+)$', reply, re.M))
    candidates.update(re.findall(rb'^\d+: wlan0 +inet ([0-9.]+)/', reply, re.M))
    if len(candidates) != 1 or b'wpa_state=COMPLETED' not in reply.splitlines():
        raise ValueError('Connect the Body to the saved network first.')
    ip = ipv4(candidates.pop().decode('ascii'))
    # UDP connect selects a local route without sending a packet.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
        route.connect((ip, 2222))
        return ipv4(route.getsockname()[0])


def update_address(reply):
    addresses = re.findall(rb'^ONLINE (\S+)$', reply, re.M)
    if not addresses:
        return
    keys = re.findall(rb'^BODY (\S+)$', reply, re.M)
    if len(addresses) != 1 or len(keys) != 1 or b'ssh-ed25519 ' + keys[0] != head.pin():
        raise ValueError('Body SSH identity mismatch. Endpoint unchanged.')
    head.save('address', ipv4(addresses[0].decode('ascii')).encode('ascii'))


def networks(reply):
    choices = {}
    for line in reply.split(b'\n'):
        match = re.fullmatch(rb' *([0-9]{1,4}) +(-?[0-9]+) dBm  ([ -~]{1,32})', line)
        if match:
            number, signal, ssid = match.groups()
            if number in choices:
                raise ValueError('Duplicate network number.')
            choices[number] = (signal, ssid)
    if not choices:
        raise ValueError('No compatible WPA2 networks on this band.')
    return choices


def remember(request, fd, send, wait, *, five=False):
    if five:
        reply = request(fd, send, wait, 'wifi-list', '5')
        if b'Run wifi disconnect first.' in reply.splitlines():
            raise ValueError('Run dullahan usb disconnect before saving a different network.')
        if b'band=5' not in reply.splitlines():
            raise ValueError('5 GHz requires v0.13 boot B.')
        print('5 GHz WPA2 networks on channels 36, 40, 44 and 48')
    else:
        reply = request(fd, send, wait, 'wifi-list')
    choices = networks(reply)
    for number, (signal, ssid) in choices.items():
        print(f'{number.decode():>2}  {signal.decode():>4} dBm  {ssid.decode("ascii")!r}')
    print('A successful join replaces the saved network and turns automatic SSH off.')
    if five:
        print('The previous profile is available through usb wifi undo until reboot or the next save.')
    choice = input('Save network number (Enter cancels): ').encode()
    if choice not in choices:
        raise ValueError('Cancelled' if not choice else 'Invalid network number.')
    ssid = choices[choice][1]
    password = getpass.getpass('WPA2 password: ')
    if not re.fullmatch('[ -~]{8,63}', password):
        raise ValueError('Expected 8 to 63 printable ASCII characters.')
    # WPA2-Personal standard derivation. The PSK is itself a credential.
    key = hashlib.pbkdf2_hmac('sha1', password.encode('ascii'), ssid, 4096, 32).hex()
    del password
    reply = request(fd, send, wait, 'remember', ('5-' if five else '') + ssid.hex(), key)
    if b'Network saved. Automatic SSH off.' not in reply.splitlines():
        raise ValueError('Save unconfirmed. Check dullahan usb network.')
    # Do not echo arbitrary bytes returned during credential submission.
    return b'Network saved. Automatic SSH off. Check dullahan usb network.\n'
