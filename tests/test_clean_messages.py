"""5.0, שלב 3: הודעות נקיות. קו שנתקע, "ייתכן", עוצמה מעל הבית, "בכל רגע" אחרי שני פריימים. בלי רשת."""
import os
import sys
import unittest
from datetime import timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rainbot import alerts, live, messages  # noqa: E402
from tests.test_v414 import Sent, T, approach, iso, live_state  # noqa: E402

M = {"vx": 20.0, "vy": 5.0, "speed": 21.0}


def alert(p, stage="early", **kw):
    r = {"stage": stage, "src": "system", "eta": (30, 60), "eta_mid": 45, "score": 3, "min_score": 3, "peak_dbz": 48.0,
         "front_km": 20.0, "motion_used": M, "trend": "steady", "forecast_agree": None, "diag": {},
         "nowcast": {"p": p, "dur": 20, "peak_dbz": 27.0}, "conf": {"level": "high", "why": []}}
    return dict(r, **kw)


def text(res):
    return messages.build_message(res, T(8, 0), T(8, 7))


class StalledLineTests(unittest.TestCase):
    """17.12 06:30-08:33: 11 הודעות על קו גשם שעמד 4-8 ק"מ מהבית"""

    def step(self, st, snd, t, mid, km):
        res = approach(eta=(mid - 5, mid + 5), mid=mid, src="system", stage="early", nearest_km=km, nearest15_km=km)
        return live.update(st, res, t, t + timedelta(minutes=7), iso(t), send=snd)

    def test_one_stalled_message_then_silence(self):
        st, snd = live_state(T(6, 52), T(7, 21), stage="early"), Sent()
        out = [self.step(st, snd, T(6, 50) + timedelta(minutes=5 * k), m, 5.1)
               for k, m in enumerate((42, 52, 60, 62, 70, 75, 80, 60, 40))]
        self.assertEqual([x for x in out if x not in ("pending", "wait", None)], ["update", "stalled"])
        self.assertIn("נתקע במרחק 5 ק\"מ", snd.texts[-1])
        self.assertTrue(live.stalled_hold(st, approach(stage="imminent")))
        self.assertFalse(live.stalled_hold(st, {"stage": "now"}))

    def test_far_rain_is_not_stalled(self):
        st, snd = live_state(T(6, 52), T(7, 21), stage="early"), Sent()
        for k, m in enumerate((42, 52, 60, 62, 70)):
            self.step(st, snd, T(6, 50) + timedelta(minutes=5 * k), m, 25.0)
        self.assertNotIn("stalled", st["live"])


class HonestTextTests(unittest.TestCase):
    def test_low_chance_says_maybe(self):
        t = text(alert(0.5))
        self.assertIn("ייתכן גשם בגבעת שמואל", t)
        self.assertIn("סיכוי 60%", t)       # 5.5: לפי מדי הגשם (היה 50%)
        self.assertNotIn("ודאות גבוהה", t)

    def test_high_chance_is_unchanged(self):
        t = text(alert(0.95))
        self.assertIn("גשם בדרך לגבעת שמואל", t)
        self.assertIn("סיכוי 85%", t)       # 5.5: לפי מדי הגשם (היה 95%)
        self.assertIn("ודאות גבוהה", t)

    def test_chance_is_monotone(self):
        v = [messages.chance(p / 100) for p in range(101)]
        self.assertEqual(v, sorted(v))

    def test_intensity_is_of_the_house_not_of_the_system(self):
        self.assertNotIn("עז מאוד", text(alert(0.95)))
        self.assertIn("גשם קל", text(alert(0.95)))
        self.assertIn("עז מאוד", text(alert(0.95, stage="now", nowcast=None)))

    def test_no_forecast_disagreement_line(self):
        self.assertNotIn("לא צופה", text(alert(0.95, forecast_agree=False)))


class CloseTwoFramesTests(unittest.TestCase):
    """14.12 05:22: "עלול להתחיל בכל רגע" על פריים אחד, 28 דקות לפני הגשם"""

    def test_needs_the_previous_frame_too(self):
        self.assertFalse(alerts.close_two_frames({"last_house_dbz": 0.0}, 23.5, "b"))
        self.assertTrue(alerts.close_two_frames({"last_house_dbz": 21.0}, 23.5, "b"))
        st = {"last_house_dbz": 23.5, "last_house_radar": "b", "last_house_prev": 0.0}
        self.assertFalse(alerts.close_two_frames(st, 23.5, "b"))      # ריצה שנייה על אותו פריים

    def test_message_waits(self):
        r = alert(0.95, diag={"max_dbz_4km": 24.0})
        self.assertIn("בכל רגע", text(dict(r, close_ok=True)))
        self.assertNotIn("בכל רגע", text(dict(r, close_ok=False)))


if __name__ == "__main__":
    unittest.main()
