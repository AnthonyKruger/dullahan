"""No real USB, keyring or systemd interaction."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'host'))
import auto_unlock as auto
import head_identity as head
import ownership as cli


class AutoUnlock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        profile = patch.object(head, 'PROFILE', directory)
        profile.start()
        self.addCleanup(profile.stop)
        sp.run(['ssh-keygen', '-q', '-t', 'ed25519', '-C', '', '-N', '', '-f', directory/'client'], check=True)
        (directory/'client.pub').chmod(0o600)
        head.save('boot.sha256', b'1'*64)

    def test_silent_console_gets_one_more_blank_wake(self):
        left, right = socket.socketpair()
        right.settimeout(2)

        def body():
            self.assertEqual(right.recv(1), b'\r')
            self.assertEqual(right.recv(1), b'\r')
            right.sendall(b'D6 '+b'f'*64+b'\n')
            self.assertEqual(right.recv(7), b'cancel\r')
            right.sendall(b'DONE\n')

        with left, right, patch.object(auto.Gate, 'WAKE_TIMEOUT', 0.05), ThreadPoolExecutor(1) as pool:
            peer = pool.submit(body)
            self.assertFalse(auto.boot(left.fileno(), left.fileno()))
            peer.result()

    def test_partial_greeting_prevents_wake_retry(self):
        left, right = socket.socketpair()
        with left, right, patch.object(auto.Gate, 'WAKE_TIMEOUT', 0.01):
            right.sendall(b'D')
            right.shutdown(socket.SHUT_WR)
            with self.assertRaisesRegex(ValueError, 'disconnected'):
                auto.boot(left.fileno(), left.fileno())
            self.assertEqual(right.recv(16), b'\r')

    def test_probe_honours_and_refreshes_shared_console_delay(self):
        left, right = socket.socketpair()
        with left, right, tempfile.TemporaryDirectory() as runtime:
            auto.Gate(runtime).completed()
            right.sendall(b'D6 '+b'f'*64+b'\nDONE\n')
            def consume_delay(_):
                auto.Gate(runtime).stamp.unlink()

            with patch('usb_gate.time.sleep', side_effect=consume_delay) as sleep, patch('builtins.print'):
                auto.once(None, lambda *a, **kw: os.dup(left.fileno()), None, auto.Gate(runtime))
                sleep.assert_called_once()
                self.assertGreater(sleep.call_args.args[0], 0)
                self.assertEqual(right.recv(16), b'\rcancel\r')
                auto.Gate(runtime).settle()
                self.assertEqual(sleep.call_count, 2)

    def test_partial_greeting_timeout_never_replays(self):
        left, right = socket.socketpair()
        with left, right, patch.object(auto.select, 'select', side_effect=[
            ([], [left.fileno()], []), ([left.fileno()], [], []),
            ([left.fileno()], [], []), ([], [], []),
        ]):
            right.sendall(b'D')
            with self.assertRaisesRegex(ValueError, 'handshake timed out'):
                auto.boot(left.fileno(), left.fileno())
            self.assertEqual(right.recv(16), b'\r')

    def test_no_downgrade(self):
        for response in (b'\n', b' D7\nKEY\n', b' D7\nWAIT 30\n'):
            left, right = socket.socketpair()
            with left, right, patch.object(cli, 'unlock', side_effect=AssertionError):
                right.sendall(b'D6 '+b'f'*64+response + (b'\nDONE\n' if response == b'\n' else b''))
                if response == b'\n':
                    self.assertFalse(auto.boot(left.fileno(), left.fileno()))
                    self.assertEqual(right.recv(4096), b'\rcancel\r')
                else:
                    with self.assertRaises(ValueError):
                        auto.boot(left.fileno(), left.fileno())
                    self.assertRegex(right.recv(4096), rb'^\rauto [0-9]{10} - [A-Za-z0-9+/=]+\r$')

    def test_request_signature_cannot_prompt_or_hang(self):
        # A device triggers this signature before it proves its pin.
        with patch.object(cli.sp, 'check_output', return_value=b'sig') as keygen:
            cli.sign('f'*64, 'auto', '1700000000', '', unattended=True)
            options = keygen.call_args.kwargs
            self.assertEqual(options['timeout'], 10)
            self.assertTrue(options['start_new_session'])
            self.assertEqual(options['env']['SSH_ASKPASS_REQUIRE'], 'never')
            cli.sign('f'*64, 'status', '-', '')
            self.assertNotIn('timeout', keygen.call_args.kwargs)
        left, right = socket.socketpair()
        with left, right, patch.object(cli, 'sign', return_value=b'auto 1 - sig') as sign:
            right.sendall(b'D6 '+b'f'*64+b' D7\nKEY\n')
            with self.assertRaises(ValueError):
                auto.boot(left.fileno(), left.fileno())
            self.assertTrue(sign.call_args.kwargs['unattended'])

    def test_modern_body_gets_no_signature_before_its_pin(self):
        left, right = socket.socketpair()
        early = AssertionError('signed before the pin check')
        with left, right, patch.object(cli, 'sign', side_effect=early), patch.object(cli, 'unlock', side_effect=early):
            right.sendall(b'D11\nD6 '+b'f'*64+b' D7\nKEY\n')
            with self.assertRaisesRegex(ValueError, 'refused TLS'):
                auto.boot(left.fileno(), left.fileno())
            self.assertEqual(right.recv(4096), b'\rauto\r')

    def test_ratchet_refuses_the_older_protocol(self):
        head.save('boot.level', b'11')
        left, right = socket.socketpair()
        with left, right, patch.object(cli, 'sign', side_effect=AssertionError):
            right.sendall(b'D6 '+b'f'*64+b' D7\nTLS\n')
            with self.assertRaisesRegex(ValueError, 'older unlock protocol'):
                auto.boot(left.fileno(), left.fileno())
            self.assertEqual(right.recv(4096), b'\r')
        head.save('boot.level', b'7')
        with self.assertRaisesRegex(ValueError, 'Invalid unlock protocol'):
            auto.ratcheted()

    def test_rollback_only_relaxes_one_request(self):
        head.save('boot.level', b'11')
        for once in (True, False):
            left, right = socket.socketpair()
            with left, right, patch.object(cli, 'unlock', side_effect=AssertionError):
                right.sendall(b'D6 '+b'f'*64+b' D7\nKEY\n')
                with self.assertRaisesRegex(ValueError, 'refused TLS' if once else 'older unlock'):
                    auto.boot(left.fileno(), left.fileno(), legacy_once=once)
                data = right.recv(4096)
                self.assertEqual(data.startswith(b'\rauto '), once)
                self.assertTrue(auto.ratcheted())

    def test_rollback_requires_explicit_confirmation(self):
        head.save('boot.level', b'11')
        with patch.object(cli, 'select'), patch.object(cli, 'private_terminal'), \
             patch.object(auto, 'desktop', return_value=True), patch.object(auto, 'once') as once, \
             patch('builtins.input', return_value=''):
            with self.assertRaisesRegex(ValueError, 'Cancelled'):
                auto.command('rollback', None, None, None, None)
            once.assert_not_called()

    def test_changed_pin_and_permissions(self):
        with self.assertRaisesRegex(ValueError, 'already exists'):
            auto.enroll(None, None, None)
        head.save('boot.sha256', b'0'*63)
        with self.assertRaisesRegex(ValueError, 'Invalid'):
            auto.boot(None, None)
        (head.PROFILE/'boot.sha256').chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            auto.pin()

    def test_logind(self):
        flags = b'Active=yes\nType=wayland\nRemote=no\nLockedHint=no\n'
        for scenario in (flags, flags.replace(b'LockedHint=no', b'LockedHint=yes'),
                         flags.replace(b'Remote=no', b'Remote=yes'), flags.replace(b'Active=yes', b'Active=no'), b''):
            with patch.object(sp, 'check_output', side_effect=[b'2\n', scenario]):
                self.assertEqual(auto.desktop(), scenario == flags)

    def test_watch_signing_failure_is_actionable_and_redacted(self):
        dev = ('/dev/ttyACM0', '1-9', '2', 3)
        error = sp.CalledProcessError(1, ['ssh-keygen', 'private-path'], stderr=b'sensitive')
        with (
            patch.object(auto, 'attachment', side_effect=[dev, dev, KeyboardInterrupt()]),
            patch.object(auto.time, 'sleep'), patch.object(cli, 'select'),
            patch.object(auto, 'desktop', return_value=True),
            patch.object(auto, 'once', side_effect=error) as once,
            patch.object(os, 'access', return_value=True), patch('builtins.print') as output,
            self.assertRaises(KeyboardInterrupt),
        ):
            auto.watch(None, None, None)
        once.assert_called_once()
        output.assert_called_once()
        self.assertIn("SSH_AUTH_SOCK", str(output.call_args))
        self.assertNotIn("private-path", str(output.call_args))
        self.assertNotIn("sensitive", str(output.call_args))

    def test_watch_only_once_per_attachment(self):
        dev = ('/dev/ttyACM0', '1-9', '2', 3)
        events = [dev, dev, dev, None, dev, KeyboardInterrupt()]
        with patch.object(auto, 'attachment', side_effect=events), patch.object(auto.time, 'sleep'), \
             patch.object(cli, 'select'), patch.object(auto, 'desktop', side_effect=[False, True, True]), \
             patch.object(auto, 'once', side_effect=ValueError) as once, patch.object(os, 'access', return_value=True):
            with self.assertRaises(KeyboardInterrupt):
                auto.watch(None, None, None)
            self.assertEqual(once.call_count, 2)
