"""30.11: גל שני אחרי הפוגה. ההתראה הראשונה ("מוקדמת" 19:22, "כעת" 19:42) הצליחה, אבל גל שני
שהגיע ל-4 ק"מ (29 dBZ) בפריים 19:50 לא הותרע: הציון היה 1 (low_score), ו"כעת" נחשב לפי זמן
הריצה (19:47) ולא לפי הפריים (19:35), אז גם השתקת "גל חדש" חסמה"""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import numpy as np  # noqa: E402

from rainbot import alerts, analysis  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402

T0 = datetime(2026, 11, 30, 19, 20, tzinfo=TZ)
TIMES = [int((T0 + timedelta(minutes=10 * k)).timestamp()) for k in range(4)]


def cell(cx, dbz, r):
    return np.where((XX - cx) ** 2 + YY ** 2 <= r * r, dbz, 0.0).astype(np.float32)


def at(s):
    return datetime.fromisoformat(s).replace(tzinfo=TZ)


def res_for(stage, score=3, min_score=3):
    return {"stage": stage, "score": score, "min_score": min_score, "src": "system",
            "eta": (0, 0) if stage == "now" else (5, 5), "checks": {}}


def night_of_30_11():
    """המצב כפי שנשמר: "כעת" נשלח 19:42 על פריים 19:35, וזוהה עד הריצה של 19:47 (אותו פריים)"""
    st = {}
    alerts.update_state(st, res_for("now", 2, 2), at("2026-11-30T19:42:06"), at("2026-11-30T19:35:00"), sent=True)
    for t in ("19:43:44", "19:45:27", "19:47:04"):
        alerts.update_state(st, res_for("now", 2, 2), at("2026-11-30T" + t), at("2026-11-30T19:35:00"), sent=False)
    return st


class SecondWaveTests(unittest.TestCase):

    def test_new_wave_counts_dry_radar_frames_not_run_times(self):
        st = night_of_30_11()
        self.assertEqual(st["last_now_radar"], "2026-11-30T19:35:00+02:00")
        # ריצה 19:57 על פריים 19:50: 3 פריימים בלי גשם מעל הבית (19:40, 19:45, 19:50)
        self.assertEqual(alerts.send_decision(st, "imminent", at("2026-11-30T19:57:08"), "2026-11-30T19:50:00+02:00"),
                         (True, "new_wave"))

    def test_two_dry_frames_are_still_the_same_wave(self):
        st = night_of_30_11()
        self.assertEqual(alerts.send_decision(st, "imminent", at("2026-11-30T19:55:28"), "2026-11-30T19:45:00+02:00"),
                         (False, "cooldown"))

    def test_old_state_without_frame_time_keeps_run_time_rule(self):
        st = night_of_30_11()
        del st["last_now_radar"]
        self.assertEqual(alerts.send_decision(st, "imminent", at("2026-11-30T19:57:08"), "2026-11-30T19:50:00+02:00"),
                         (False, "cooldown"))

    def test_rain_nearby_is_checked_even_when_motion_gives_a_stage(self):
        # תא של 29 dBZ מתקרב: 25 -> 20 -> 15 -> 10 ק"מ. החישוב לפי תנועה נותן "מיידית",
        # ו"גשם באזור" (25+ dBZ עד 10 ק"מ בשני פריימים) נבדק גם הוא, בלי לדרוס את זמן ההגעה
        res = analysis.analyze([cell(x, 29.0, 4.5) for x in (25.0, 20.0, 15.0, 10.0)], TIMES)
        self.assertEqual(res["stage"], "imminent")
        self.assertTrue(res.get("nearby_also"))
        self.assertFalse(res.get("nearby"))
        self.assertNotEqual(res["eta"], (0, 60))

    def test_rain_nearby_lets_a_low_score_motion_stage_alert(self):
        res = dict(res_for("imminent", score=1), nearby_also=True)
        r = alerts.apply_sources(res, None, None, at("2026-11-30T19:50:00"))
        self.assertEqual(r["boost"], "nearby")
        self.assertTrue(alerts.qualifies(r))

    def test_low_score_motion_stage_without_rain_nearby_still_waits(self):
        r = alerts.apply_sources(res_for("imminent", score=1), None, None, at("2026-11-30T19:50:00"))
        self.assertFalse(alerts.qualifies(r))


if __name__ == "__main__":
    unittest.main()
