"""Exercise the real Head framing with a disposable serial console."""

import os
import select
import sys
import tempfile
import tty
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import ownership
from usb_gate import Gate


class SerialGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runtime = Path(tmp.name)
        self.gate = Gate(self.runtime)
        self.gate.WAKE_TIMEOUT = 0.05
        self.master, self.fd = os.openpty()
        for fd in (self.master, self.fd):
            self.addCleanup(os.close, fd)
        tty.setraw(self.fd)
        self.sign = self.enterContext(
            patch.object(ownership, "sign", return_value=b"signed")
        )

    def read(self):
        self.assertTrue(select.select([self.master], [], [], 2)[0])
        return os.read(self.master, 4096)

    def test_dropped_wake_then_single_command(self):
        def body():
            self.assertEqual(self.read(), b"\r")
            self.assertEqual(self.read(), b"\r")
            os.write(self.master, b"D6 " + b"a" * 64 + b"\r\n")
            self.assertEqual(self.read(), b"signed\r")
            os.write(self.master, b"OK\r\nDONE\r\n")

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(body)
            reply = ownership.request(self.fd, os.write, self.gate, "server-on")
            future.result()
        self.assertEqual(reply, b"OK\n")
        self.sign.assert_called_once()
        with patch("usb_gate.time.sleep") as sleep:
            Gate(self.runtime).settle()
            sleep.assert_called_once()

    def test_expired_challenge_never_signed(self):
        for server in (False, True):
            os.write(self.master, b"D6 " + b"a" * 64 + b"\r\nDENIED\r\n")
            with self.assertRaisesRegex(ValueError, "expired"):
                ownership.challenge(self.fd, os.write, self.gate, server=server)
            self.assertEqual(self.read(), b"\r")
        self.sign.assert_not_called()

    def test_partial_challenge_never_retried(self):
        os.write(self.master, b"D6 a")
        with self.assertRaisesRegex(TimeoutError, "No signed command"):
            self.gate(self.fd, b"END", 0.15, os.write)
        self.assertEqual(self.read(), b"\r")

    def test_silence_retries_once(self):
        with self.assertRaises(TimeoutError):
            self.gate(self.fd, b"END", 0.2, os.write)
        self.assertEqual(self.read(), b"\r\r")

    def test_interrupted_recovery_preserves_pending_profile(self):
        with (
            patch.object(ownership, "private_terminal"),
            patch("getpass.getpass", return_value=ownership.encode("a" * 64)),
            patch("builtins.input", return_value="y"),
            patch("builtins.print"),
            patch.object(ownership, "prepare", return_value=("public", "b"*64, "c"*64)),
            patch.object(ownership, "request", side_effect=TimeoutError()) as request,
            patch.object(ownership, "activate") as activate,
            self.assertRaisesRegex(ValueError, "dullahan resume"),
        ):
            ownership.usb("recover", None, None, lambda: os.dup(self.fd), os.write, self.gate)
        request.assert_called_once()
        activate.assert_not_called()

    def test_unknown_result_never_replayed(self):
        os.write(self.master, b"D6 " + b"a" * 64 + b"\n")

        def wait(fd, marker, timeout, wake=None):
            return self.gate(fd, marker, 0.15, wake)

        with self.assertRaisesRegex(TimeoutError, "Outcome unknown"):
            ownership.request(self.fd, os.write, wait, "server-off")
        self.sign.assert_called_once()
        self.assertEqual(self.read(), b"\rsigned\r")
