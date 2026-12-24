"""Offline band selection and diagnostics. No device or credentials required."""

import subprocess as sp
import unittest
from unittest.mock import Mock, patch

import saved_wifi


class DualBand(unittest.TestCase):
    def test_scan(self):
        scan = "".join(
            f"BSS AP\n\tfreq: {freq}\n\tsignal: -40 dBm\n\tSSID: Network {freq}\n"
            f"\tRSN:\n\t * Authentication suites: {auth}\n\t * Pairwise ciphers: CCMP\n"
            for freq, auth in [(2462, 'PSK'), (5220, 'PSK'), (5200, 'SAE'), (5500, 'PSK')]
        )
        for freqs, match in ((" 2412 2462 ", 2462), (" 5180 5200 5220 5240 ", 5220)):
            result = sp.run(["awk", "-v", "allowed="+freqs, "-f", "wifi/list.awk"],
                            input=scan, text=True, check=True, capture_output=True)
            self.assertEqual(result.stdout, f"-40\t{match}\tNetwork {match}\n")

    def test_save5(self):
        scan = b" 1   -49 dBm  Test\n"
        request = Mock(side_effect=[scan, b"band=5\n"+scan, b"Network saved. Automatic SSH off.\n"])
        with patch("builtins.input", return_value="1"), patch("getpass.getpass", return_value="synthetic"), \
                patch("time.sleep"), patch("builtins.print"):
            with self.assertRaisesRegex(ValueError, "v0.13"):
                saved_wifi.remember(request, None, None, None, five=True)
            saved_wifi.remember(request, None, None, None, five=True)
        self.assertEqual(request.call_args.args[3:5], ("remember", "5-54657374"))
        self.assertEqual(request.call_args_list[1].args[3:], ("wifi-list", "5"))

    def test_discharge(self):
        rows = [f"t={900-5*i} uA=-300000 net_mAh={i*300/720:.6f} anchor=discharge "
                "estimated_percent=50.00 assumed_mAh=3000\n" for i in range(61)]

        def estimate(history, offline=1, now=902):
            return sp.run(["awk", "-v", f"now={now}", "-v", f"offline={offline}",
                           "-f", "hwd/estimate.awk"], input="".join(history),
                          text=True, check=True, capture_output=True).stdout

        self.assertIn("runtime_min=300 ", estimate(rows))
        self.assertIn("estimated_percent=unknown", estimate(rows, now=914))
        self.assertIn("estimated_percent=unknown", estimate(rows, now=898))
        self.assertIn("runtime_min=unknown", estimate(rows, offline=0))
        for bad in (rows[:-1], rows[:2]+rows[3:], [rows[0].replace("-300000", "300000")]+rows[1:]):
            self.assertIn("runtime_min=unknown", estimate(bad))
