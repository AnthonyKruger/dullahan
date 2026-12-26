"""Run the C responder with disposable SSH keys and a loopback-only policy stub."""
import errno
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import subprocess as sp
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'host'))
import discovery as lan
import head_identity as head
import ownership as cli


class Rendezvous(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = Path(cls.tmp.name)/'discovery'
        sp.run(['cc', '-Werror', '-Wall', '-Wextra', '-DDISCOVERY_TEST', ROOT/'wifi/discovery.c',
                '-o', cls.exe], check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = d = Path(tmp.name)
        profile = patch.object(head, 'PROFILE', d)
        profile.start()
        self.addCleanup(profile.stop)
        for name in ('client', 'host', 'wrong'):
            sp.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', '', '-f', d/name], check=True)
            (d/(name+'.pub')).chmod(0o600)
        host = (d/'host.pub').read_bytes().strip()
        head.save('known_hosts', head.ALIAS.encode()+b' '+host+b'\n')
        self.log = d/'moves'
        (d/'network').write_text('#!/bin/sh\n[ ! -f stopped ] || exit 1\necho "$@" >>moves\n')
        (d/'network').chmod(0o700)
        directory = d/'head'
        directory.mkdir()
        self.pair = lan.Pair(directory)
        self.start_body('127.0.0.3')

    def start_body(self, address):
        d = self.d
        (d/'pid').unlink(missing_ok=True)
        self.target = address
        self.server = sp.Popen([self.exe, self.target, head.public().split()[1], head.pin().split()[1], 'test'],
                               cwd=d, stdin=sp.DEVNULL)
        self.addCleanup(self.close, self.server)
        for _ in range(100):
            if (d/'pid').exists():
                break
            time.sleep(.01)
        self.assertEqual(self.server.poll(), None)
        self.assertTrue((d/'pid').exists())

    def close(self, server):
        server.terminate()
        server.wait(timeout=3)

    def client(self, ip):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(sock.close)
        sock.bind((ip, 0))
        sock.settimeout(.8)
        return sock

    def test_both_addresses_change(self):
        for ip, body in [('127.0.0.2', '127.0.0.3'), ('127.0.0.7', '127.0.0.8')]:
            if body != self.target:
                self.close(self.server)
                self.start_body(body)
            sock = self.client(ip)
            found = lan.exchange(sock, ipaddress.IPv4Interface(ip+'/8'), self.pair, self.target, 1)
            self.assertEqual(found, self.target)
            self.assertIn('relocate '+ip+' '+self.target+' test', self.log.read_text())

    def test_observer_never_moves_ssh(self):
        sock = self.client('127.0.0.2')
        local = ipaddress.IPv4Interface('127.0.0.2/8')
        found = lan.exchange(sock, local, self.pair, self.target, 1, observe_only=True)
        self.assertEqual(found, self.target)
        self.assertFalse(self.log.exists())
        time.sleep(.25)
        self.pair.allowed.write_bytes(b'body '+(self.d/'wrong.pub').read_bytes())
        self.assertIsNone(lan.exchange(sock, local, self.pair, self.target, 1, observe_only=True))
        self.assertFalse(self.log.exists())

    def test_wrong_body_pin(self):
        sock = self.client('127.0.0.2')
        token = secrets.token_hex(32)
        sock.sendto(self.pair.sign(f'D9 FIND 127.0.0.2 {token} - -\n'.encode()), (self.target, lan.PORT))
        offer = sock.recv(1024)
        line = offer.split(b'\n', 1)[0] + b'\n'
        self.assertTrue(self.pair.verified(offer, line))
        self.pair.allowed.write_bytes(b'body ' + (self.d/'wrong.pub').read_bytes())
        self.assertFalse(self.pair.verified(offer, line))
        self.assertFalse(self.log.exists())

    def test_replay_spoofing_and_explicit_stop(self):
        sock = self.client('127.0.0.2')
        peer = (self.target, lan.PORT)
        token = secrets.token_hex(32)
        find = self.pair.sign(f'D9 FIND 127.0.0.2 {token} - -\n'.encode())
        sock.sendto(find, peer)
        offer = sock.recv(1024)
        line = offer.split(b'\n', 1)[0] + b'\n'
        self.assertTrue(self.pair.verified(offer, line))
        self.assertFalse(self.pair.verified(offer.replace(b'127.0.0.2', b'127.0.0.8'),
                                            line.replace(b'127.0.0.2', b'127.0.0.8')))
        move = self.pair.sign(line.replace(b'OFFER', b'MOVE'))
        self.client('127.0.0.9').sendto(move, peer)
        time.sleep(.1)
        self.assertFalse(self.log.exists())
        sock.sendto(move, peer)
        self.assertTrue(sock.recv(1024).startswith(b'D9 READY '))
        sock.sendto(move, peer)
        with self.assertRaises(socket.timeout):
            sock.recv(1024)
        sock.sendto(find, peer)
        fresh = sock.recv(1024).split(b'\n', 1)[0] + b'\n'
        self.assertNotEqual(line, fresh)
        sock.sendto(move, peer)
        (self.d/'stopped').touch()
        sock.sendto(self.pair.sign(fresh.replace(b'OFFER', b'MOVE')), peer)
        with self.assertRaises(socket.timeout):
            sock.recv(1024)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)

    def test_wrong_key_and_malformed_input(self):
        sock = self.client('127.0.0.2')
        peer = (self.target, lan.PORT)
        for packet in (b'', b'D9 FIND '+b'X'*1000, b'D9 FIND 127.0.0.2\0'+b'0'*100):
            sock.sendto(packet, peer)
        (self.d/'wrong').replace(self.d/'client')
        (self.d/'wrong.pub').replace(self.d/'client.pub')
        sock.sendto(self.pair.sign(f'D9 FIND 127.0.0.2 {secrets.token_hex(32)} - -\n'.encode()), peer)
        with self.assertRaises(socket.timeout):
            sock.recv(1024)
        self.assertFalse(self.log.exists())

    def test_address_cache_only_after_verified_ready(self):
        head.save('address', b'192.168.0.12')
        local = ipaddress.IPv4Interface('192.168.0.8/24')
        with patch.object(lan, 'interfaces', return_value=[local]), patch.object(lan.socket, 'socket'), \
                patch.object(lan, 'exchange', return_value=None) as exchange:
            with self.assertRaises(ValueError):
                lan.resolve()
            self.assertEqual((self.d/'address').read_text(), '192.168.0.12')
            exchange.reset_mock()
            exchange.side_effect = [OSError(errno.EHOSTUNREACH, 'stale lease'), '192.168.0.11']
            self.assertEqual(lan.resolve(), '192.168.0.11')
            self.assertEqual([c.args[-2] for c in exchange.call_args_list], ['192.168.0.12', '192.168.0.255'])
            self.assertEqual((self.d/'address').read_text(), '192.168.0.11')

    def test_prefer_cached_network_on_multihomed_head(self):
        head.save('address', b'192.168.0.12')
        links = [ipaddress.IPv4Interface(ip) for ip in ('10.0.0.4/24', '192.168.0.8/24')]
        with patch.object(lan, 'interfaces', return_value=links), patch.object(lan.socket, 'socket'), \
                patch.object(lan, 'exchange', return_value='192.168.0.12') as exchange:
            self.assertEqual(lan.resolve(), '192.168.0.12')
            self.assertEqual(exchange.call_count, 1)
            self.assertEqual(exchange.call_args.args[1], links[1])
            self.assertEqual(exchange.call_args.args[-2], '192.168.0.12')
            # SSH must leave from the address the Body just authorized.
            self.assertEqual(lan.locate(), ('192.168.0.12', '192.168.0.8'))

    def test_background_signing_with_disposable_agent(self):
        sock = self.d/'agent'
        ask = self.d/'ask'
        ask.write_text("#!/bin/sh\necho fixture\n")
        ask.chmod(0o700)
        key = self.d/'client'
        sp.run(['ssh-keygen', '-p', '-P', '', '-N', 'fixture', '-f', key],
               check=True, stdout=sp.DEVNULL)
        with sp.Popen(['ssh-agent', '-D', '-a', sock], stdout=sp.DEVNULL) as agent:
            try:
                for _ in range(100):
                    if sock.is_socket():
                        break
                    time.sleep(.01)
                env = dict(SSH_AUTH_SOCK=str(sock), SSH_ASKPASS=str(ask),
                           SSH_ASKPASS_REQUIRE='force', DULLAHAN_USE_SSH_AGENT='1')
                with patch.dict(os.environ, env):
                    pair = lan.Pair(self.d/'head', self.d)
                    line = b'D9 FIND fixture\n'
                    with self.assertRaisesRegex(lan.SigningError, 'ssh-add'):
                        pair.sign(line)
                    sp.run(['ssh-add', '-q', key], check=True, timeout=5,
                           stdin=sp.DEVNULL, start_new_session=True)
                    self.assertTrue(pair.sign(line).startswith(line+b'-----BEGIN SSH SIGNATURE'))
                    os.environ['DULLAHAN_USE_SSH_AGENT'] = '0'
                    with self.assertRaises(lan.SigningError):
                        pair.sign(line)
                    os.environ['DULLAHAN_USE_SSH_AGENT'] = '1'
                    del os.environ['SSH_AUTH_SOCK']
                    with self.assertRaises(lan.SigningError):
                        pair.sign(line)
            finally:
                agent.terminate()

    def test_slow_verifier_is_a_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            pair = lan.Pair(Path(tmp))
            line = b'D9 OFFER x\n'
            data = line + b'-----BEGIN SSH SIGNATURE-----\nAAAA\n'
            with patch.object(lan.sp, 'run', side_effect=sp.TimeoutExpired('ssh-keygen', 3)):
                self.assertFalse(pair.verified(data, line))

    def test_usb_opt_in_and_fixed_address_compatibility(self):
        pin = head.pin().split()[1]
        addr = '192.168.1.5'
        online = b'BODY ' + pin + b'\nONLINE 192.168.1.20\n'
        with patch.object(cli, 'private_terminal'), patch.object(cli, 'select'), \
                patch.object(cli.saved_wifi, 'route_to_body', return_value=addr), \
                patch('builtins.print'), patch.object(cli, 'request') as request:
            def configure(value, replies):
                request.side_effect = replies
                cli.usb('usb', 'auto-ssh', value, lambda: os.open(os.devnull, os.O_RDONLY), None, None)
                return request.call_args.args[4]
            fixed = addr + ',' + pin.decode()
            self.assertEqual(configure('on', [b'profile=saved\n', online]), fixed)
            self.assertFalse(lan.enabled())
            self.assertEqual(configure('on', [b'discovery=off\n', online+b'discovery=on\n']),
                             addr+',d9-'+pin.decode())
            self.assertTrue(lan.enabled())
            self.assertEqual(configure(addr, [online]), fixed)
            self.assertFalse(lan.enabled())
            lan.configure(True)
            self.assertEqual(configure('off', [b'Automatic SSH disabled.\n']), 'off')
            self.assertFalse(lan.enabled())
