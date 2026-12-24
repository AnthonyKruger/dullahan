"""Local v0.6 protocol, profile and SSH authorization tests. No real keyring."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import secrets
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'host'))
import ownership as cli
import head_identity as head


class Ownership(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name)
        for obj, name, value in [(cli,'ROOT',self.d), (head,'PROFILE',self.d)]:
            mock=patch.object(obj,name,value)
            mock.start()
            self.addCleanup(mock.stop)

    def key(self, path):
        sp.run(['ssh-keygen','-q','-t','ed25519','-C','','-N','','-f',path],check=True)
        path.with_suffix('.pub').chmod(0o600)
        return path.with_suffix('.pub').read_bytes().strip()

    def test_credential_verify_before_replace(self):
        self.key(self.d/'client')
        secret = secrets.token_hex(32)
        path = self.d/'unlock.cred'
        with patch.object(sp, 'run', wraps=sp.run) as run:
            self.assertEqual(cli.unlock(secret), secret)
            self.assertEqual(cli.unlock(), secret)
            for call in run.call_args_list:
                self.assertNotIn(secret, call.args[0])
                if 'decrypt' in call.args[0]:
                    self.assertIn('--refuse-null', call.args[0])
                    self.assertIn('--user', call.args[0])
        blob = path.read_bytes()
        self.assertNotIn(secret.encode(), blob)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with patch.object(head, 'public', return_value=b'other Head'):
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                cli.unlock()
        with patch.object(head, 'public', return_value=b'Head'), patch.object(sp, 'run') as run:
            run.return_value.stdout = secrets.token_hex(32).encode()
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                cli.unlock(secret)
        self.assertEqual(path.read_bytes(), blob)
        path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'Unsafe'):
            cli.unlock()

    def test_missing_credential_fails_closed(self):
        self.key(self.d/'client')
        with self.assertRaisesRegex(ValueError, 'Missing Head credential'):
            cli.unlock()
        with patch.object(head, 'public', return_value=b'Head'), patch.object(sp, 'run', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                cli.unlock(secrets.token_hex(32))
        self.assertFalse((self.d/'unlock.cred').exists())

    def test_recovery(self):
        for _ in range(10):
            secret=secrets.token_hex(32)
            code=cli.encode(secret)
            self.assertEqual(cli.decode(code.lower().replace('-',' ')),secret)
            with self.assertRaises(ValueError):
                cli.decode(('A' if code[0]!='A' else 'B')+code[1:])

    def test_pending_and_pin(self):
        cli.head.PROFILE=self.d/('head-'+'a'*24)
        head.PROFILE.mkdir(mode=0o700)
        old=self.key(head.PROFILE/'client')
        pin=self.key(self.d/'body')
        head.save('known_hosts',head.ALIAS.encode()+b' '+pin+b'\n')
        cli.point('current')
        output=io.StringIO()
        def setup():
            head.PROFILE.mkdir(mode=0o700)
            return self.key(head.PROFILE/'client')
        with patch.object(head,'prepare',setup),patch.object(cli,'unlock',lambda x:x), \
             patch('getpass.getpass',lambda _:output.getvalue().splitlines()[-1]),redirect_stdout(output):
            proposed,unlock,code=cli.prepare(True)
        self.assertEqual(cli.select(),old)
        self.assertEqual(cli.select('pending').split()[1].decode(),proposed)
        cli.activate()
        self.assertNotEqual(cli.select(),old)
        self.assertEqual(head.pin(),pin)
        for file in head.PROFILE.rglob("*"):
            if not file.is_file():
                continue
            self.assertNotIn(code.encode(),file.read_bytes())
            self.assertNotIn(unlock.encode(),file.read_bytes())

    def test_no_secret_before_signature_acceptance(self):
        self.key(self.d/'client')
        payload=secrets.token_hex(32)
        sent=[]
        for rejection in (b'DENIED\n',b'WAIT 30\nDENIED\n'):
            responses=iter([b'D6 '+b'a'*64+b'\n',rejection])
            with self.assertRaisesRegex(ValueError,'cooldown' if b'WAIT' in rejection else 'refused'):
                cli.request(None,lambda _,b:sent.append(b),lambda *_:next(responses),'boot',payload=payload)
        self.assertNotIn(payload.encode(),b''.join(sent))

    def test_wifi_diagnostics(self):
        self.key(self.d/'client')
        for refusal, message in [(b'Associated but DHCP failed.', 'DHCP'),
                                 (b'Invalid selection.', 'selection'),
                                 (b'not-safe-to-display', 'usb status')]:
            with self.assertRaisesRegex(ValueError,message) as error:
                cli.request(None,lambda *_:None,lambda *_:b'D6 '+b'a'*64+b'\n','wifi',
                            wifi=lambda *_:refusal+b'\nDENIED\n')
            self.assertNotIn('not-safe-to-display',str(error.exception))

    def test_wifi_already_joined(self):
        self.key(self.d/'client')
        sent=[]
        replies=iter([b'D6 '+b'a'*64+b'\n',b'D6 '+b'b'*64+b'\n',
                      b'wpa_state=COMPLETED\nip_address=192.168.0.2\n\nDONE\n'])
        result=cli.request(None,lambda _,data:sent.append(data),lambda *_:next(replies),
                               'wifi',wifi=lambda *_:b'Run wifi disconnect first.\n\nDENIED\n')
        self.assertIn(b'Wi-Fi is connected.',result)
        self.assertEqual([b.split()[0] for b in sent if b.strip()],[b'wifi',b'network'])

    def test_ssh_cooldown(self):
        # Use the actual ARM checker with disposable paths and no network.
        key=self.key(self.d/'head')
        other=self.key(self.d/'other')
        (self.d/'last').write_text('-\n')
        qemu=ROOT/'tools/host/usr/bin/qemu-aarch64-static'
        checker=ROOT/'build/v0.6/authorize'
        if not (qemu.is_file() and checker.is_file()):
            self.skipTest("Requires the ARM64 authorization helper and QEMU")
        def check(candidate):
            return sp.check_output(['bwrap','--unshare-all','--die-with-parent','--dev','/dev',
                '--proc','/proc','--ro-bind',qemu,'/qemu','--ro-bind',checker,'/authorize',
                '--ro-bind',self.d/'head.pub','/etc/ssh-head','--bind',self.d,'/srv/.ssh-rate',
                '/qemu','/authorize',*candidate.decode().split()])
        (self.d/'head.pub').write_bytes(key+b'\n')
        self.assertEqual(check(key),b'restrict,pty '+key+b'\n')
        self.assertEqual(check(other),b'')
        state=(self.d/'last').read_text()
        self.assertNotEqual(state,'-\n')
        self.assertEqual(check(key),b'')
        self.assertEqual((self.d/'last').read_text(),state)
        (self.d/'last').write_text(state.split()[0]+' 0\n')
        self.assertEqual(check(key),b'restrict,pty '+key+b'\n')


if __name__=='__main__':
    unittest.main()
