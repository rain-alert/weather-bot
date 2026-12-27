"""4.2: B (חיזוי לנקודה יציב בשני פריימים) ו-C (נוסח זהיר ל"גשם חזק בקרוב"). בלי רשת."""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, messages  # noqa: E402
from rainbot.config import TZ, VERSION  # noqa: E402


def T(h, m, d=8):
    return datetime(2026, 12, d, h, m, tzinfo=TZ)


def sys_res(p, score=1, eta=(25, 45), mid=35, stage="early"):
    return {"stage": stage, "eta": eta, "eta_mid": mid, "src": "system", "score": score, "min_score": 3,
            "peak_dbz": 30.0, "nowcast": {"p": p}, "checks": {}, "diag": {}}


class VersionTest(unittest.TestCase):
    def test_version(self):
        self.assertRegex(VERSION, r"^\d+\.\d+(\.\d+)?-beta$")


class SteadyNowcastTests(unittest.TestCase):
    """8.12 19:30/19:35: ציון 1, החיזוי לנקודה 0.8+ בשני פריימים, הגשם הגיע 20:05 בלי התראה"""

    def run2(self, p1, p2, gap=5, score=1, mid=35):
        st = {}
        a = alerts.apply_sources(sys_res(p1, score, mid=mid), None, None, T(19, 30), None, st)
        b = alerts.apply_sources(sys_res(p2, score, mid=mid), None, None, T(19, 30) + timedelta(minutes=gap),
                                 None, st)
        return a, b

    def test_two_frames_boost(self):
        a, b = self.run2(0.9, 0.85)
        self.assertNotEqual(a.get("boost"), "nowcast")
        self.assertEqual(b["boost"], "nowcast")
        self.assertTrue(b.get("nc_steady"))
        self.assertTrue(alerts.qualifies(b))

    def test_single_frame_no_boost(self):
        st = {}
        r = alerts.apply_sources(sys_res(0.95), None, None, T(19, 30), None, st)
        self.assertIsNone(r["boost"])
        self.assertFalse(alerts.qualifies(r))

    def test_gap_too_long(self):
        _, b = self.run2(0.9, 0.9, gap=15)
        self.assertIsNone(b["boost"])

    def test_first_frame_low(self):
        _, b = self.run2(0.6, 0.95)
        self.assertIsNone(b["boost"])

    def test_second_frame_low(self):
        _, b = self.run2(0.95, 0.68)          # 5.5: הסף 0.7 (היה 0.8)
        self.assertIsNone(b["boost"])

    def test_far_eta(self):
        _, b = self.run2(0.9, 0.9, mid=80)
        self.assertIsNone(b["boost"])

    def test_score_zero(self):
        _, b = self.run2(0.9, 0.9, score=0)
        self.assertIsNone(b["boost"])

    def test_same_frame_rerun_keeps_state(self):
        st = {}
        alerts.apply_sources(sys_res(0.9), None, None, T(19, 30), None, st)
        alerts.apply_sources(sys_res(0.9), None, None, T(19, 35), None, st)
        r = alerts.apply_sources(sys_res(0.9), None, None, T(19, 35), None, st)
        self.assertEqual(r["boost"], "nowcast")

    def test_cell_not_boosted(self):
        st = {}
        for m in (30, 35):
            r = sys_res(0.95)
            r["src"] = "cell"
            r = alerts.apply_sources(r, None, None, T(19, m), None, st)
        self.assertIsNone(r["boost"])

    def test_no_state_no_change(self):
        r = alerts.apply_sources(sys_res(0.95), None, None, T(19, 30))
        self.assertIsNone(r["boost"])


class HeavySoonTextTests(unittest.TestCase):
    def _res(self):
        return {"stage": "now", "eta": (0, 0), "eta_mid": 0, "src": "system", "score": 3, "min_score": 3,
                "peak_dbz": 20.0, "conf": {"level": "high", "why": []}, "nowcast": {"p": 0.9},
                "diag": {"max_dbz_10km": 47.0}}

    def test_heavy_soon_soft(self):
        t = T(20, 30, 6)
        msg = messages.build_message(self._res(), t, t, None, "heavy_soon")
        self.assertIn("ייתכן גשם חזק יותר", msg)
        self.assertIn("אפשרות ולא ודאות", msg)
        self.assertNotIn("הצפות", msg)

    def test_intensify_keeps_flood_line(self):
        t = T(20, 30, 6)
        r = self._res()
        r["peak_dbz"] = 48.0
        msg = messages.build_message(r, t, t, None, "intensify")
        self.assertIn("הצפות", msg)


if __name__ == "__main__":
    unittest.main()
