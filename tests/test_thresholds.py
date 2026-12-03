"""בדיקות לספים הנלמדים (thresholds.py). בלי רשת"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import analysis, config, learn, storage, thresholds  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402

T = datetime(2026, 12, 1, 12, 0, tzinfo=TZ)
TIMES = [int((T + timedelta(minutes=10 * k)).timestamp()) for k in range(4)]


def cell(cx, cy, dbz, r=4.0):
    return np.where((XX - cx) ** 2 + (YY - cy) ** 2 <= r * r, dbz, 0.0).astype(np.float32)


def frame(state, t, sig=None, wet=False):
    return thresholds.step(state, {"thr_sig": sig or {}}, t, wet)


def rain_episode(state, t0, v, k="nearby_dbz"):
    """אות v במשך 40 דקות, ואז גשם אצלך (שעה אחרי t0), ואז 3 שעות יבש"""
    ch = []
    for m in range(0, 50, 10):
        ch += frame(state, t0 + timedelta(minutes=m), {k: v})
    onset = t0 + timedelta(minutes=60)
    state.setdefault("learn", {})["last_event"] = {"onset": onset.isoformat(timespec="minutes")}
    ch += frame(state, onset, wet=True)
    for m in range(10, 190, 10):
        ch += frame(state, onset + timedelta(minutes=m))
    return ch


def dry_episode(state, t0, v, k="nearby_dbz"):
    """אות v במשך 30 דקות, ואז 3 שעות בלי גשם"""
    ch = []
    for m in range(0, 40, 10):
        ch += frame(state, t0 + timedelta(minutes=m), {k: v})
    for m in range(40, 220, 10):
        ch += frame(state, t0 + timedelta(minutes=m))
    return ch


class SignalTests(unittest.TestCase):
    def test_weak_nearby_rain_is_a_signal_but_not_an_alert(self):
        fields = [cell(9.0, 0.0, 23.0) for _ in TIMES]
        res = analysis.analyze(fields, TIMES)
        self.assertEqual(res["thr_sig"].get("nearby_dbz"), 23.0)
        self.assertFalse(res.get("nearby"))

    def test_learned_threshold_is_used(self):
        fields = [cell(9.0, 0.0, 23.0) for _ in TIMES]
        res = analysis.analyze(fields, TIMES, thr={"nearby_dbz": 22.0})
        self.assertTrue(res.get("nearby"))
        self.assertEqual(res["stage"], "early")

    def test_signal_is_min_of_two_frames(self):
        fields = [cell(9.0, 0.0, 23.0), cell(9.0, 0.0, 23.0), cell(9.0, 0.0, 24.0), cell(9.0, 0.0, 31.0)]
        self.assertEqual(analysis.analyze(fields, TIMES)["thr_sig"].get("nearby_dbz"), 24.0)

    def test_no_signal_without_rain(self):
        res = analysis.analyze([np.zeros(XX.shape, np.float32)] * 4, TIMES)
        self.assertNotIn("nearby_dbz", res["thr_sig"])

    def test_defaults(self):
        self.assertEqual(thresholds.current({}), {"nearby_dbz": config.NEARBY_DBZ, "solo_p": config.NC_SOLO_P})


class LearningTests(unittest.TestCase):
    def test_misses_lower_the_threshold_step_by_step(self):
        # 3.4: הסף לא יורד מתחת ל-25, אז מתחילים מ-28
        st = {"learn": {"thr": {"values": {"nearby_dbz": 28.0}}}}
        for d in range(3):
            dry_episode(st, T + timedelta(days=d), 19.0)
        vals = []
        for d in range(3, 7):
            rain_episode(st, T + timedelta(days=d), 25.5)    # גשם שהגיע אחרי אות של 25.5, מתחת לסף 28
            vals.append(thresholds.current(st)["nearby_dbz"])
        self.assertEqual(vals[0], 28.0)          # 1 חיובי בלבד: עוד לא זזים
        self.assertEqual(vals[2], 27.0)          # 3 חיוביים ו-3 שליליים: צעד אחד
        self.assertEqual(vals[3], 26.0)          # עוד צעד, לא קפיצה
        lr = st["learn"]["thr"]
        self.assertEqual(lr["changes"][-1]["target"], 25.0)

    def test_floor_is_25_even_after_misses(self):
        # 3.4: ב-3.12 הסף ירד ל-23 ו"גשם באזור" התריע על 25-27 dBZ רחוקים. סף שמור של 23 נקרא כ-25
        st = {"learn": {"thr": {"values": {"nearby_dbz": 23.0}}}}
        self.assertEqual(thresholds.current(st)["nearby_dbz"], 25.0)
        for d in range(3):
            dry_episode(st, T + timedelta(days=d), 19.0)
        for d in range(3, 9):
            rain_episode(st, T + timedelta(days=d), 20.5)
        self.assertEqual(thresholds.current(st)["nearby_dbz"], 25.0)

    def test_false_alarms_raise_the_threshold(self):
        st = {}
        for d in range(4):
            rain_episode(st, T + timedelta(days=d), 33.0)
        for d in range(4, 12):
            dry_episode(st, T + timedelta(days=d), 28.0)     # 28 dBZ בלי גשם = התראת שווא בסף 25
        self.assertGreater(thresholds.current(st)["nearby_dbz"], 25.0)
        self.assertLessEqual(thresholds.current(st)["nearby_dbz"], 29.0)

    def test_threshold_stays_in_range(self):
        st = {}
        for d in range(3):
            dry_episode(st, T + timedelta(days=d), 15.0)
        for d in range(3, 30):
            rain_episode(st, T + timedelta(days=d), 20.0 if d % 2 else 22.0)   # 20: אף סף בטווח לא תופס
        self.assertEqual(thresholds.current(st)["nearby_dbz"], config.THR_LEARN["nearby_dbz"]["range"][0])

    def test_one_grey_afternoon_is_one_case_per_hour(self):
        st = {}
        t0 = T
        for m in range(0, 120, 5):
            frame(st, t0 + timedelta(minutes=m), {"nearby_dbz": 27.0})
        for m in range(120, 320, 10):
            frame(st, t0 + timedelta(minutes=m))
        neg = [c for c in st["learn"]["thr"]["cases"]["nearby_dbz"] if c["y"] == 0]
        self.assertLessEqual(len(neg), 2)

    def test_signal_just_before_rain_is_not_false_alarm(self):
        st = {}
        frame(st, T, {"nearby_dbz": 30.0})                   # 5 דקות לפני הגשם
        onset = T + timedelta(minutes=5)
        st["learn"]["last_event"] = {"onset": onset.isoformat(timespec="minutes")}
        frame(st, onset, wet=True)
        for m in range(10, 200, 10):
            frame(st, onset + timedelta(minutes=m))
        self.assertEqual(st["learn"]["thr"]["cases"]["nearby_dbz"], [])

    def test_solo_p_learns_too(self):
        st = {}
        for d in range(3):
            dry_episode(st, T + timedelta(days=d), 0.3, "solo_p")
        for d in range(3, 8):
            rain_episode(st, T + timedelta(days=d), 0.5, "solo_p")
        self.assertLess(thresholds.current(st)["solo_p"], config.NC_SOLO_P)

    def test_user_rain_report_counts_as_onset(self):
        st = {}
        frame(st, T, {"nearby_dbz": 23.0})
        frame(st, T + timedelta(minutes=10), {"nearby_dbz": 23.0})
        learn.user_report(st, "rain", T + timedelta(minutes=40))
        frame(st, T + timedelta(minutes=40))
        cases = st["learn"]["thr"]["cases"]["nearby_dbz"]
        self.assertEqual([(c["v"], c["y"]) for c in cases], [(23.0, 1)])

    def test_best_prefers_catching_rain(self):
        cases = [{"v": 26, "y": 1}, {"v": 26, "y": 0}]
        self.assertLessEqual(thresholds.best(cases, "nearby_dbz", 27.0), 26.0)   # פספוס עולה פי 2


class PersistenceTests(unittest.TestCase):
    def test_thresholds_published_and_restored(self):
        st = {}
        for d in range(3):
            dry_episode(st, T + timedelta(days=d), 19.0)
        for d in range(3, 7):
            rain_episode(st, T + timedelta(days=d), 22.5)
        st["learn"]["params"] = {"system": {"eta_scale": 1.0, "spread": 1.0}}
        old = config.STATUS_DIR
        with tempfile.TemporaryDirectory() as d:
            config.STATUS_DIR = d
            try:
                status = storage.write_status(None, {}, st, T, T, {})
            finally:
                config.STATUS_DIR = old
            path = os.path.join(d, "s.json")
            with open(path, "w") as f:
                json.dump(status, f)
            new = {}
            self.assertTrue(learn.restore_from_status(new, path))
        self.assertEqual(thresholds.current(new), thresholds.current(st))
        self.assertEqual(len(new["learn"]["thr"]["cases"]["nearby_dbz"]),
                         len(st["learn"]["thr"]["cases"]["nearby_dbz"]))

    def test_summary_mentions_threshold_change(self):
        st = {"learn": {"thr": {"values": {"nearby_dbz": 28.0}}}}
        for d in range(3):
            dry_episode(st, T + timedelta(days=d), 19.0)
        for d in range(3, 6):
            rain_episode(st, T + timedelta(days=d), 25.5)
        st["learn"]["last_event"].update({"alert_lead": None, "scale": [1.0, 1.0]})
        text = "\n".join(learn.summary_lines(st))
        self.assertIn("גשם באזור", text)
        self.assertIn("28 dBZ ← 27 dBZ", text)


if __name__ == "__main__":
    unittest.main()
