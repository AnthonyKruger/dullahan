"""Validate v0.8 onboarding without touching the phone or desktop profile."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import re
import secrets
import shutil
import subprocess as sp
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'host'))
import saved_wifi as wifi
import ownership as cli

SCAN = b'Starting RH3 Wi-Fi...\n 1   -45 dBm  Network Test\n 2   -67 dBm  Second\n'
PIN = b'ssh-ed25519 test-public'
ONLINE = b'BODY test-public\nONLINE 192.168.1.43\n'


class SavedWiFi(unittest.TestCase):
    def test_temporary_password_syntax(self):
        text = (Path(__file__).resolve().parents[1] / "wifi/wifi").read_text()
        start = text.index('    case "$pass"')
        end = text.index('    unset pass', start)
        script = 'set -efu; IFS= read -r pass\n' + text[start:end]
        for password, expected in [('pass"word', 0), ('password' + chr(92), 0),
                                   ('pass#word', 0), ('pass"word#rest', 2)]:
            result = sp.run(["sh", "-c", script], input=password + "\n",
                            text=True, capture_output=True)
            self.assertEqual(result.returncode, expected)
            self.assertNotIn(password, result.stdout + result.stderr)

    def test_scan(self):
        self.assertEqual(wifi.networks(SCAN)[b'1'][1], b'Network Test')
        self.assertEqual(wifi.networks(b' 3  -42 dBm    cafe  \n')[b'3'][1], b'  cafe  ')
        for reply in (b'', b' 1  -57 dBm  \x1b[2J\n', SCAN + SCAN):
            with self.assertRaises(ValueError):
                wifi.networks(reply)

    def test_save(self):
        output = io.StringIO()
        request = Mock(side_effect=[SCAN, b'Network saved. Automatic SSH off.\n'])
        password = secrets.token_hex(16)
        with patch('builtins.input', return_value='1'), patch('getpass.getpass', return_value=password), \
                redirect_stdout(output):
            result = wifi.remember(request, None, None, None)
        _, _, _, action, ssid, key = request.call_args.args
        self.assertEqual(action, 'remember')
        self.assertEqual(bytes.fromhex(ssid), b'Network Test')
        if shutil.which('wpa_passphrase'):
            expected = sp.check_output(['wpa_passphrase', 'Network Test'], input=(password+'\n').encode())
            self.assertTrue(secrets.compare_digest(key.encode(), re.search(rb'^\s*psk=([a-f0-9]{64})$', expected, re.M)[1]))
        for secret in (key, password):
            self.assertNotIn(secret, output.getvalue()+result.decode())

    def test_cancel(self):
        with patch('builtins.input', return_value=''), patch('getpass.getpass') as password, redirect_stdout(io.StringIO()):
            request = Mock(return_value=SCAN)
            with self.assertRaisesRegex(ValueError, 'Cancelled'):
                wifi.remember(request, None, None, None)
            password.assert_not_called()
            request.assert_called_once()

    def test_policy(self):
        with patch.object(wifi.os.path, 'lexists', return_value=True), patch.object(wifi.head, 'pin', return_value=PIN):
            self.assertEqual(wifi.ssh_policy('off'), 'off')
            self.assertEqual(wifi.ssh_policy('192.168.1.22'), '192.168.1.22,test-public')
            for ip in ('127.0.0.1', '8.8.8.8', '192.168.1.2/24', '::1', '0.0.0.0'):
                with self.assertRaises(ValueError):
                    wifi.ssh_policy(ip)
        with patch.object(wifi.socket, 'socket') as sock:
            sock.return_value.__enter__.return_value.getsockname.return_value = ('10.0.0.5', 53245)
            info = b'wpa_state=COMPLETED\nip_address=10.0.0.2\n'
            self.assertEqual(wifi.route_to_body(info), '10.0.0.5')
            with self.assertRaises(ValueError):
                wifi.route_to_body(info + b'ip_address=10.0.0.3\n')

    def test_pinned_address_update(self):
        with patch.object(wifi.head, 'pin', return_value=PIN), patch.object(wifi.head, 'save') as save:
            for reply in (ONLINE.replace(b'test-public', b'wrong'), ONLINE*2, ONLINE.replace(b'192.168.1.43', b'8.8.8.8')):
                with self.assertRaises(ValueError):
                    wifi.update_address(reply)
            wifi.update_address(b'ssh=stopped\n')
            save.assert_not_called()
            wifi.update_address(ONLINE)
            save.assert_called_once_with('address', b'192.168.1.43')

    def test_retry_diagnostic(self):
        replies = iter([b'D6 '+b'a'*64+b'\n', b'Association timed out. Check the password, signal and WPA2 support.\nDENIED\n'])
        with patch.object(cli, 'sign', return_value=b'signature'), self.assertRaisesRegex(ValueError, 'will retry'):
            cli.request(None, lambda *_: None, lambda *_: next(replies), 'reconnect')

    def test_save_is_never_reported_from_an_existing_connection(self):
        replies = iter([b'D6 '+b'a'*64+b'\n', b'KEY\n', b'Run wifi disconnect first.\nDENIED\n'])
        with patch.object(cli, 'sign', return_value=b'signature'), self.assertRaisesRegex(ValueError, 'disconnect'):
            cli.request(None, lambda *_: None, lambda *_: next(replies), 'remember', '41', 'a'*64)
