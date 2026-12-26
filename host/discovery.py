"""Resolve the paired Body on demand. The USB and disk credentials stay offline."""
import errno
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import subprocess as sp
import tempfile
import time

import head_identity as head
import saved_wifi

PORT = 42222
NAMESPACE = 'dullahan-discovery-v09'
MAX = 768


def interfaces():
    """Only directly attached, broadcast-capable private IPv4 LANs."""
    links = json.loads(sp.check_output(['ip', '-j', '-4', 'address', 'show', 'up'], timeout=4))
    for link in links:
        if 'BROADCAST' not in link['flags'] or not (Path('/sys/class/net') / link['ifname'] / 'device').exists():
            continue
        for addr in link['addr_info']:
            if addr.get('scope') != 'global' or addr.get('family') != 'inet':
                continue
            local = ipaddress.IPv4Interface(f"{addr['local']}/{addr['prefixlen']}")
            if local.network.prefixlen <= 30 and any(local.network.subnet_of(net) for net in saved_wifi.PRIVATE):
                yield local


class SigningError(ValueError):
    """Safe to display even when the signer wrote diagnostics."""


class Pair:
    def __init__(self, directory, owner=None):
        self.background = owner is not None
        owner = owner or head.PROFILE
        head.check(owner, True)
        self.key = owner/'client'
        head.check(self.key)
        head.check(owner/'client.pub')
        public, pin = (owner/'client.pub').read_bytes().strip(), head.read_pin(owner)
        head.fingerprint(public)
        self.suffix = public.split()[1] + b' ' + pin.split()[1] + b'\n'
        self.allowed = directory/'allowed'
        self.allowed.write_bytes(b'body ' + pin + b'\n')
        self.signature = directory/'signature'

    def sign(self, line):
        env = os.environ.copy()
        if head.paired_agent() == "IdentityAgent=none":
            env.pop("SSH_AUTH_SOCK", None)
        if self.background:
            env["SSH_ASKPASS_REQUIRE"] = "never"
        try:
            signature = sp.check_output(
                ["ssh-keygen", "-q", "-Y", "sign", "-n", NAMESPACE, "-f", self.key],
                input=line+self.suffix, env=env, start_new_session=self.background,
                stderr=sp.DEVNULL if self.background else None,
                timeout=5 if self.background else 60,
            )
        except (OSError, sp.SubprocessError) as exc:
            raise SigningError(
                "Could not sign discovery. Check the paired key. For a protected key, "
                "load it with ssh-add and start the Head with DULLAHAN_USE_SSH_AGENT=1 "
                "and the agent's SSH_AUTH_SOCK."
            ) from exc
        return line + signature

    def verified(self, data, line):
        if len(data) > MAX or not data.startswith(line + b'-----BEGIN SSH SIGNATURE-----\n'):
            return False
        self.signature.write_bytes(data[len(line):])
        try:
            return sp.run(['ssh-keygen', '-Y', 'verify', '-I', 'body', '-f', self.allowed,
                           '-n', NAMESPACE, '-s', self.signature], input=line+self.suffix,
                          capture_output=True, timeout=3).returncode == 0
        except sp.TimeoutExpired:
            return False


def receive(sock, seconds):
    end = time.monotonic() + seconds
    # A noisy interface must not monopolize the CLI.
    for _ in range(32):
        left = end - time.monotonic()
        if left <= 0 or not select.select([sock], [], [], left)[0]:
            break
        data, (source, port) = sock.recvfrom(MAX+1)
        if port == PORT and len(data) <= MAX:
            yield data, source


def exchange(sock, local, pair, destination, timeout, *, observe_only=False):
    nonce = secrets.token_hex(32)
    prefix = f'{local.ip} {nonce}'
    sock.sendto(pair.sign(f'D9 FIND {prefix} - -\n'.encode()), (destination, PORT))
    for data, source in receive(sock, timeout):
        ip = ipaddress.IPv4Address(source)
        if ip not in local.network or ip in (local.ip, local.network.network_address, local.network.broadcast_address):
            continue
        if destination != str(local.network.broadcast_address) and source != destination:
            continue
        offer = f'D9 OFFER {prefix} {source} '.encode()
        if not data.startswith(offer):
            continue
        challenge = data[len(offer):].split(b'\n', 1)[0]
        if not re.fullmatch(rb'[0-9a-f]{64}', challenge) or not pair.verified(data, offer+challenge+b'\n'):
            continue
        if observe_only:
            return source  # A monitor must never move the SSH allowlist.
        endpoints = f'{prefix} {source} '.encode() + challenge + b'\n'
        sock.sendto(pair.sign(b'D9 MOVE '+endpoints), (source, PORT))
        for ack, peer in receive(sock, 6):
            if peer == source and pair.verified(ack, b'D9 READY '+endpoints):
                return source
        break
    return None


def resolve(broadcast=False):
    return locate(broadcast)[0]


def locate(broadcast=False, owner=None):
    """Return the Body's address and the local address it now accepts.

    The Body admits SSH from that one source. A PC with two interfaces on
    the LAN must connect from it, whatever its routing table prefers.
    """
    cached = (owner or head.PROFILE)/'address'
    previous = None
    if not broadcast and os.path.lexists(cached):
        head.check(cached)
        previous = ipaddress.IPv4Address(saved_wifi.ipv4(cached.read_text()))
    links = list(interfaces())
    if not links:
        raise ValueError('No active private IPv4 LAN for paired discovery.')
    # Try the last known LAN before broadcasting on any other interface.
    if previous:
        links.sort(key=lambda local: previous not in local.network)
    with tempfile.TemporaryDirectory() as tmp:
        pair = Pair(Path(tmp), owner)
        for local in links:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, 1)
                try:
                    sock.bind((str(local.ip), 0))
                except OSError as err:
                    if err.errno == errno.EADDRNOTAVAIL:
                        continue  # Lease expired during enumeration.
                    raise
                targets = [(str(local.network.broadcast_address), 2)] * 3
                if previous and previous in local.network and previous not in (
                        local.ip, local.network.network_address, local.network.broadcast_address):
                    targets.insert(0, (str(previous), 1))
                for target, timeout in targets:
                    try:
                        found = exchange(sock, local, pair, target, timeout)
                    except OSError as err:
                        if err.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ENETDOWN, errno.ECONNREFUSED):
                            continue
                        raise
                    if found:
                        if owner is None and str(previous) != found:
                            head.save('address', found.encode('ascii'))
                        return found, str(local.ip)
    raise ValueError('No authenticated Body replied. Check the LAN, unlock state and automatic SSH setting.')


def enabled(owner=None):
    path = (owner or head.PROFILE)/'discovery'
    if not os.path.lexists(path):
        return False
    head.check(path)
    if path.read_bytes() != b'v0.9\n':
        raise ValueError('Invalid LAN discovery setting.')
    return True


def configure(active):
    if active:
        head.save('discovery', b'v0.9\n')
    else:
        (head.PROFILE/'discovery').unlink(missing_ok=True)
