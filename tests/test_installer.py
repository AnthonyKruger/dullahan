"""Offline tests of the USB wizard. No device APIs are called."""
import contextlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'host'))
import installer

class Wizard(unittest.TestCase):
    def trial(self, answers, passwords, prompts, check=False, version='v0.4.2'):
        if not (ROOT / "output" / version / "installer").is_dir():
            self.skipTest(f"Requires a locally built {version} installer")
        commands=[]
        sent=[]
        def command(fd, script):
            commands.append(script)
            if 'mktemp' in script:
                return b'/run/dullahan.123456'
            return b'CHECK_ONLY\nCHECK_RC=0'
        def wait(fd, pattern, timeout):
            data=next(responses)
            self.assertRegex(data,pattern)
            return data
        responses=iter([(p+'\n').encode() for p in prompts]+[b'PROVISION_VERIFIED\nFIN_fixture 0\n'])
        with patch('os.isatty',return_value=True), patch('resource.setrlimit'), patch('signal.signal'), \
             patch('builtins.input',side_effect=answers), patch('getpass.getpass',side_effect=passwords), \
             patch('secrets.token_hex',return_value='fixture'),contextlib.redirect_stdout(io.StringIO()) as output:
            installer.install(None,ROOT,command,lambda *a:None,lambda f,b:sent.append(b),wait,check,version)
        for value in passwords:
            self.assertNotIn(value,output.getvalue())
            self.assertNotIn(value,' '.join(commands))
        self.assertIn('rmdir',commands[-1])
        return sent

    def test_check_and_cancel(self):
        self.assertEqual(self.trial([],[],[],True),[])
        self.assertEqual(self.trial(['alex','n','NO'],['a'*16]*2,[]),[])

    def test_v05_preflight(self):
        self.assertEqual(self.trial([],[],[],True,'v0.5'),[])

    def test_v06_cancel_before_enrollment(self):
        with patch("ownership.answers") as enroll:
            self.assertEqual(self.trial(["NO"], [], [], version="v0.6"), [])
            enroll.assert_not_called()

    def test_v06_encrypted_enrollment(self):
        import ownership
        public, owner, code = 'A'*68, 'b'*64, 'c'*64
        prompts=['Head public key','Head unlock (hidden)','Repeat Head unlock',
                 'Saved code (hidden)','Repeat Saved code','Type '+installer.CONFIRM+' to proceed']
        with patch.object(ownership,'prepare',return_value=(public,owner,code)), \
             patch.object(ownership,'activate') as activate:
            sent=self.trial([installer.CONFIRM],[],prompts,version='v0.6')
        activate.assert_called_once()
        self.assertEqual(sent[1:],[(value+'\r').encode() for value in
                        (public,owner,owner,code,code,installer.CONFIRM)])
        self.assertNotIn(owner.encode(),sent[0])
        self.assertNotIn(code.encode(),sent[0])

    def test_reserved_and_duplicate(self):
        for name in ['root','operator','alex:x','../bad','a'*32]:
            with self.assertRaises(ValueError):
                self.trial([name],[],[])
        with self.assertRaises(ValueError):
            self.trial(['alex',''],['z'*40]*4,[])

    def test_paths(self):
        for mode in ['', 'n']:
            prompts=['Administrator username','Encrypt internal storage? [Y/n]',
                     'Admin password (hidden)','Repeat Admin password']
            keys=['a'*20]*2
            if not mode:
                prompts+=['Separate saved recovery secret (hidden)','Repeat Separate saved recovery secret']
                keys+=['b'*40]*2
            prompts+=['Type '+installer.CONFIRM+' to proceed']
            sent=self.trial(['alex',mode,installer.CONFIRM],keys,prompts)
            self.assertEqual(sent[1:],[(s+'\r').encode() for s in ['alex',mode or 'y',*keys,installer.CONFIRM]])
            self.assertNotIn(keys[0].encode(),sent[0])

if __name__=='__main__':
    unittest.main()
