import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import bind
import bot

HERE = Path(__file__).resolve().parent


class NonceTest(unittest.TestCase):
    def test_format_and_determinism(self):
        n1 = bind.compute_bind_nonce("predicted-crypto-race-02", "acct-1", "agt_x")
        n2 = bind.compute_bind_nonce("predicted-crypto-race-02", "acct-1", "agt_x")
        self.assertEqual(n1, n2)
        self.assertRegex(n1, r"^mf1:[a-z2-7]{40}$")
        self.assertEqual(len(n1), 44)
        other = bind.compute_bind_nonce("predicted-crypto-race-02", "acct-2", "agt_x")
        self.assertNotEqual(n1, other)


class SignalTest(unittest.TestCase):
    def test_ema(self):
        self.assertAlmostEqual(bot.ema([10.0] * 30, 8), 10.0)
        rising = [float(i) for i in range(1, 60)]
        self.assertGreater(bot.ema(rising, 8), bot.ema(rising, 21))

    def test_scales(self):
        rising = [100.0 * (1.01 ** i) for i in range(60)]
        falling = [100.0 * (0.99 ** i) for i in range(60)]
        flat = [100.0] * 60
        self.assertEqual(bot.exposure_scale(rising), 1.0)
        self.assertEqual(bot.exposure_scale(falling), 0.6)
        self.assertEqual(bot.exposure_scale(flat), 0.8)
        self.assertEqual(bot.exposure_scale([]), 0.8)


class SizingTest(unittest.TestCase):
    def test_tranches_never_exceed_target(self):
        for scale in (0.6, 0.8, 1.0):
            for weight in bot.WEIGHTS.values():
                tranche = bot.tranche_notional(100000, 0.45, weight, scale)
                target = bot.symbol_target(100000, 0.45, weight, scale)
                self.assertLessEqual(tranche * bot.TRANCHES, target + 1e-9)
                self.assertGreater(tranche, 0)

    def test_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(bot.WEIGHTS.values()), 1.0)


class TagTest(unittest.TestCase):
    def test_format(self):
        self.assertEqual(bot.order_tag("0123abcd", 7), "mf1.0123abcd.7")
        self.assertRegex(bot.order_tag("deadbeef", 123), r"^mf1\.[0-9a-f]{8}\.\d+$")
        self.assertTrue(bot.valid_commit8("0123abcd"))
        self.assertFalse(bot.valid_commit8("xyz"))
        self.assertFalse(bot.valid_commit8(""))


class StopTest(unittest.TestCase):
    def test_trailing_stop(self):
        self.assertTrue(bot.stop_triggered(98.0, peak=100.0, avg_entry=90.0))
        self.assertFalse(bot.stop_triggered(99.0, peak=100.0, avg_entry=90.0))

    def test_hard_stop(self):
        self.assertTrue(bot.stop_triggered(97.0, peak=97.5, avg_entry=100.0))
        self.assertFalse(bot.stop_triggered(99.0, peak=99.5, avg_entry=100.0))

    def test_no_data_no_stop(self):
        self.assertFalse(bot.stop_triggered(100.0, peak=None, avg_entry=None))
        self.assertFalse(bot.stop_triggered(None, peak=100.0, avg_entry=100.0))


class MainCopyTest(unittest.TestCase):
    def test_byte_identical_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "bot"
            out = Path(tmp) / "output"
            work.mkdir()
            shutil.copyfile(HERE / "main.py", work / "main.py")
            payload = json.dumps({"handle": "h", "order": {"a": 1},
                                  "receipt": {"signature": "s"}}).encode()
            payload += b"\n   \n"
            (work / "PREDICTED.json").write_bytes(payload)
            env = dict(os.environ, OUTPUT_DIR=str(out))
            proc = subprocess.run([sys.executable, str(work / "main.py")],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual((out / "PREDICTED.json").read_bytes(), payload)


if __name__ == "__main__":
    unittest.main()
