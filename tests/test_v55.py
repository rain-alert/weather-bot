"""5.5: בלי התראה כשאף תרחיש תנועה לא מביא את הגשם לבית, 70% מהתרחישים מספיקים, והסיכוי שנכתב נמדד. בלי רשת."""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, main, messages  # noqa: E402
from rainbot.config import CHANCE_FRAMES, MAYBE_P, NC_MEMBERS, NO_CHANCE_P, TZ  # noqa: E402

T = datetime(2026, 12, 14, 10, 12, tzinfo=TZ)
ISO = "2026-12-14T10:05:00+02:00"


def send(p, stage="imminent", state=None, **k):
    return alerts.send_decision(state if state is not None else {}, stage, T, ISO, 35.0, 0.0,
                                near={"d10": 30.0, "up": 5.0, "p": p}, **k)


class NoChanceTests(unittest.TestCase):
    """14.12 10:12 ו-15.12 19:07: "תא גשם מגיע" כשהחיזוי לנקודה היה 0, והבית נשאר יבש"""

    def test_no_scenario_reaches_home(self):
        for stage in ("early", "imminent"):
            self.assertEqual(send(0.0, stage), (False, "no_chance"))

    def test_one_scenario_is_enough(self):
        self.assertLess(NO_CHANCE_P, round(1 / NC_MEMBERS, 2))
        self.assertEqual(send(round(1 / NC_MEMBERS, 2)), (True, "first"))

    def test_rain_over_the_house_is_always_sent(self):
        self.assertEqual(send(0.0, "now"), (True, "first"))

    def test_without_a_point_forecast_nothing_changes(self):
        self.assertEqual(send(None), (True, "first"))
        self.assertEqual(alerts.send_decision({}, "early", T, ISO), (True, "first"))

    def test_an_earlier_reason_is_kept(self):
        st = {"last_alert": (T - timedelta(minutes=20)).isoformat(), "last_stage": "imminent",
              "last_rain_seen": (T - timedelta(minutes=5)).isoformat()}
        self.assertEqual(send(0.0, state=st), (False, "cooldown"))

    def test_the_next_frame_can_still_alert(self):
        st = {}
        self.assertFalse(send(0.0, state=st)[0])
        self.assertEqual(st, {})                          # שום דבר לא נרשם כאילו נשלח
        self.assertEqual(send(0.4, state=st), (True, "first"))


class LiveDecisionTests(unittest.TestCase):
    """אותו כלל גם בדרך השנייה לשליחה: גשם שחוזר אחרי "כבר לא צפוי" (resumed)"""

    def decide(self, p):
        cancelled = T - timedelta(minutes=30)
        st = {"last_alert": (T - timedelta(minutes=50)).isoformat(), "last_stage": "imminent",
              "last_rain_seen": (T - timedelta(minutes=5)).isoformat(), "cancelled_alert": cancelled.isoformat()}
        res = {"stage": "imminent", "eta": (5, 15), "eta_mid": 10, "src": "cell", "score": 3, "min_score": 3,
               "peak_dbz": 35.0, "nowcast": {"p": p}, "diag": {"max_dbz_4km": 0.0, "max_dbz_10km": 30.0}}
        return main.decide(st, res, {"iso": ISO, "age": 7}, T)

    def test_resumed_alert_needs_a_chance_too(self):
        self.assertEqual(self.decide(0.4), (True, "resumed"))
        self.assertEqual(self.decide(0.0), (False, "no_chance"))


class SeventyPercentTests(unittest.TestCase):
    """8.12 19:30: בציון 2 החיזוי לנקודה היה 0.72-0.75, והגשם של 20:05 הגיע בלי התראה"""

    def boosted(self, p, score=2, before=None):
        st = {}
        res = {"stage": "early", "eta": (25, 45), "eta_mid": 35, "src": "system", "score": score, "min_score": 3,
               "peak_dbz": 30.0, "front_km": 17.0, "nowcast": {"p": p, "dur": 20, "peak_dbz": 28.0}, "checks": {}, "diag": {},
               "motion_used": {"vx": 40.0, "vy": 0.0, "speed": 40.0}}
        if before is not None:
            alerts.apply_sources(dict(res, nowcast={"p": before}), None, None, T - timedelta(minutes=5), None, st)
        return alerts.apply_sources(res, None, None, T, None, st)

    def test_score_2(self):
        self.assertEqual(self.boosted(0.72)["boost"], "nowcast")
        self.assertIsNone(self.boosted(0.68)["boost"])

    def test_score_1_needs_two_frames(self):
        self.assertIsNone(self.boosted(0.75, score=1)["boost"])
        self.assertEqual(self.boosted(0.75, score=1, before=0.72)["boost"], "nowcast")
        self.assertIsNone(self.boosted(0.75, score=1, before=0.6)["boost"])

    def test_the_text_does_not_promise(self):
        text = messages.build_message(self.boosted(0.72), T, T, None, "first")
        self.assertIn("ייתכן גשם", text)
        self.assertIn("רוב תרחישי התנועה מגיעים לבית", text)
        self.assertNotIn("בטוח", text)
        self.assertIn("החיזוי לנקודה בטוח", messages.build_message(self.boosted(0.9), T, T, None, "first"))


class HonestChanceTests(unittest.TestCase):
    """הסיכוי שכתוב בהודעה נמדד מול מדי הגשם ב-35 תחנות. עד 5.4 נכתב 95% כשירד ב-86% עד 90%"""
    STEPS = [round(k / NC_MEMBERS, 2) for k in range(NC_MEMBERS + 1)]

    def test_never_more_than_measured(self):
        self.assertEqual(max(map(messages.chance, self.STEPS)), 0.9)

    def test_the_word_maybe_did_not_move(self):
        for p in self.STEPS:
            self.assertEqual(messages.chance(p) < MAYBE_P, messages.chance(p, CHANCE_FRAMES) < 0.60, p)

    def test_the_learning_exam_keeps_its_baseline(self):
        res = {"stage": "early", "eta": (25, 45), "eta_mid": 35, "score": 3, "nowcast": {"p": 1.0}}
        self.assertEqual(messages.shown_now(res)[1], 0.96)


if __name__ == "__main__":
    unittest.main()
