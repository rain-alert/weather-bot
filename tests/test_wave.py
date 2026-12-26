"""5.0: גל גשם אחד (wave.py)"""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rainbot import wave  # noqa: E402
from rainbot.config import TZ  # noqa: E402

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=TZ)


def at(m):
    return T0 + timedelta(minutes=m)


class WaveTests(unittest.TestCase):
    def setUp(self):
        self.st = {}

    def frames(self, start, end, wet, src="ims", step=5):
        for m in range(start, end, step):
            wave.track(self.st, at(m), src, wet, 25.0 if wet else 0.0)

    def test_one_wave_until_thirty_observed_dry_minutes(self):
        self.frames(0, 30, True)
        self.frames(30, 55, False)
        self.assertIsNotNone(wave.current(self.st))
        self.assertEqual(wave.dry_minutes(self.st), 20)
        self.frames(55, 65, False)
        self.assertIsNone(wave.current(self.st))
        self.frames(65, 70, True)
        self.assertEqual(wave.current(self.st)["start"], at(65).isoformat(timespec="seconds"))
        self.assertEqual(len(self.st["wave_log"]), 1)

    def test_backup_frames_never_end_a_wave(self):
        self.frames(0, 10, True)
        self.frames(10, 80, False, src="rainviewer")
        self.assertIsNotNone(wave.current(self.st))
        self.assertEqual(wave.dry_minutes(self.st), 0)

    def test_same_frame_twice_changes_nothing(self):
        self.frames(0, 10, True)
        before = dict(self.st["wave"])
        wave.track(self.st, at(5), "ims", False, 0.0)
        self.assertEqual(self.st["wave"], before)

    def test_message_and_report_open_a_wave(self):
        wave.said_now(self.st, at(3), at(0))
        self.assertEqual((self.st["wave"]["by"], bool(self.st["wave"]["said"])), ("message", True))
        self.st.clear()
        wave.reported(self.st, at(3))
        self.assertEqual(self.st["wave"]["by"], "report")
        wave.reported(self.st, at(9))
        self.assertEqual(self.st["wave"]["start"], at(3).isoformat(timespec="seconds"))


if __name__ == "__main__":
    unittest.main()
