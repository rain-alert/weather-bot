"""3.4: בדיקות מהגלים של 2-4.12 (21 גלים, סיכום של המשתמש). כל בדיקה מציינת את הגל ואת השעה. בלי רשת"""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from rainbot import alerts, analysis, config, family, live, main, messages, telegram, thresholds  # noqa: E402
from rainbot.config import TZ  # noqa: E402
import bot  # noqa: E402
from test_v31 import RunTests, blob  # noqa: E402
from test_v33 import RT, TIMES, cell  # noqa: E402

T = datetime(2026, 12, 3, 14, 0, tzinfo=TZ)
EAST = {"vx": 24.0, "vy": 0.0, "speed": 24.0, "consistent": True, "quality": 1.0}


def iso(t):
    return t.isoformat(timespec="seconds")


def res(stage, eta=(10, 30), mid=18, **kw):
    r = {"stage": stage, "src": "system", "eta": (0, 0) if stage == "now" else eta,
         "eta_mid": 0 if stage == "now" else mid, "front_km": 6.0, "peak_dbz": 33.0, "score": 3, "min_score": 3,
         "checks": {}, "motion_used": EAST, "trend": "down", "forecast_agree": True, "watch": None,
         "nowcast": None, "cell": None, "diag": {"max_dbz_4km": 0.0}}
    r.update(kw)
    return r


def nearby(**kw):
    return res("early", eta=(0, 60), mid=30, nearby=True, score=1, min_score=1, **kw)


def report(kind, t, src=None):
    u = {"kind": kind, "t": iso(t)}
    if src:
        u["src"] = src
    return u


class Wave15FamilyTests(unittest.TestCase):
    """גל 15, 15:35: לחיצה של המשפחה נשארה "ממתינה" ונמחקה, כי הגשם המסונן הקרוב היה 16.6 ק"מ
    בזמן שגשם חלש היה 1.4 ק"מ מהבית"""

    def test_weak_rain_over_house_is_not_quiet(self):
        st = {"last_near": {"t": iso(T), "km": 16.6, "raw_km": 1.4}}
        self.assertFalse(family._radar_quiet(st, T + timedelta(minutes=2)))

    def test_really_quiet_radar_still_holds(self):
        st = {"last_near": {"t": iso(T), "km": 16.6, "raw_km": 14.0}}
        self.assertTrue(family._radar_quiet(st, T + timedelta(minutes=2)))

    def test_old_state_without_raw_km(self):
        st = {"last_near": {"t": iso(T), "km": 16.6}}
        self.assertTrue(family._radar_quiet(st, T + timedelta(minutes=2)))


class Waves7_12_16NearbyTests(unittest.TestCase):
    """גלים 7, 12, 16 (11:07, 16:12, 17:12, 23:52): "גשם באזור" על גשם שזז בבירור הרחק מהבית"""

    def test_rain_moving_away_is_not_nearby(self):
        fields = [cell(x, 0.0, 30.0, 2.5) for x in (-1, 3, 7, 11)]      # 24 קמ"ש מזרחה, כבר מזרחית לבית
        r = analysis.analyze(fields, TIMES)
        self.assertFalse(r.get("nearby"))
        self.assertFalse(r.get("nearby_also"))
        self.assertIn(r.get("nearby_veto"), ("nowcast_miss", "moving_away"))
        self.assertFalse(alerts.qualifies(r) if r["stage"] else False)

    def test_wave1_hovering_rain_still_nearby(self):
        # גלים 1, 9 (הצלחה): גשם שעומד 9 ק"מ מהבית בלי תנועה ברורה עדיין נותן "גשם באזור"
        r = analysis.analyze([cell(9.0, 0.0) for _ in TIMES], TIMES)
        self.assertTrue(r.get("nearby"))
        self.assertIsNone(r.get("nearby_veto"))

    def test_approaching_cell_still_alerts(self):
        # גל 18 (הצלחה): תא שמגיע מהמערב נשאר התראת תא, הווטו נוגע רק ל"גשם באזור"
        r = analysis.analyze([cell(x, 0.0, 30.0, 3.0) for x in (-22, -18, -14, -10)], TIMES)
        self.assertIn(r["stage"], ("early", "imminent"))
        self.assertEqual(r["src"], "cell")

    def test_learned_threshold_floor_is_25(self):
        # הסף נסחף ל-23 כש"יבש" של המשתמש לא נספר כשלילי. 3.4: לא יורד מתחת ל-25
        self.assertGreaterEqual(config.THR_LEARN["nearby_dbz"]["range"][0], 25.0)
        self.assertGreaterEqual(thresholds.current({})["nearby_dbz"], 25.0)

    def test_moving_rain_text_says_approaching(self):
        # 04:18: "לא זז בכיוון ברור" כשהגשם נע ב-43 קמ"ש. 3.4: כיוון וזמן גס
        msg = messages.build_message(nearby(nearby_eta=15), T, T)
        head = msg.splitlines()[0]
        self.assertIn("גשם מתקרב מ", head)
        self.assertIn("מגיע <b>בעוד ~15 דק'</b>", msg)
        self.assertNotIn("לא זז בכיוון ברור", msg)

    def test_hovering_text_unchanged(self):
        msg = messages.build_message(nearby(motion_used=None), T, T)
        self.assertIn("גשם באזור", msg.splitlines()[0])


class Wave17RainViewerTests(unittest.TestCase):
    """גל 17, 20:20 ו-21:42: "יורד גשם" ו"מתחזק" לפי פריים אחד של RainViewer, כשמכ"ם השירות לא ראה
    כלום עד 4 ק"מ, והמשתמש כתב "יבש" באותה דקה"""

    FT = 1_764_790_800

    def cmp(self, ims_at=False, ims_pk=10.0):
        return {"ims": {"age": 4, "at": ims_at, "pk": ims_pk},
                "rainviewer": {"age": 6, "at": True, "pk": 28.0, "ft": self.FT}}

    def test_single_rainviewer_frame_rejected(self):
        r = res(None, eta=None, mid=None)
        alerts.apply_sources(r, None, None, T, self.cmp(), {})
        self.assertIsNone(r["stage"])
        self.assertTrue(r.get("rv_rejected"))

    def test_two_rainviewer_frames_accepted(self):
        # 4.0: RainViewer גיבוי בלבד - שני פריימים מתקבלים רק כשמכ"ם השירות לא עדכני
        st = {}
        alerts.remember_rv(st, {"rainviewer": {"at": True, "ft": self.FT - 600}})
        r = res(None, eta=None, mid=None)
        alerts.apply_sources(r, None, None, T, self.cmp(), st)
        self.assertIsNone(r["stage"])
        c = self.cmp()
        c["ims"]["age"] = 25
        r = res(None, eta=None, mid=None)
        alerts.apply_sources(r, None, None, T, c, st)
        self.assertEqual(r["stage"], "now")
        self.assertEqual(r["boost"], "radar_rainviewer")

    def test_ims_sees_rain_keeps_old_behaviour(self):
        r = res(None, eta=None, mid=None)
        alerts.apply_sources(r, None, None, T, self.cmp(ims_at=True, ims_pk=30.0), {})
        self.assertEqual(r["stage"], "now")

    def test_without_state_old_behaviour(self):
        # 4.0: גם בלי מצב, מכ"ם שירות עדכני גובר על RainViewer
        r = res(None, eta=None, mid=None)
        alerts.apply_sources(r, None, None, T, self.cmp())
        self.assertIsNone(r["stage"])


class Wave17UserRainTests(unittest.TestCase):
    """20:20: "יורד גשם" נשלח 49 דקות אחרי שהמשתמש כתב "גשם" (19:31)"""

    def state(self, *reports):
        return {"last_rain_seen": iso(T - timedelta(minutes=5)), "learn": {"user": list(reports)}}

    def test_user_rain_holds_now_alert(self):
        st = self.state(report("rain", T - timedelta(minutes=49)))
        self.assertEqual(alerts.send_decision(st, "now", T), (False, "user_rain"))

    def test_virtual_now_is_recorded(self):
        st = self.state(report("rain", T - timedelta(minutes=49)))
        alerts.update_state(st, res("now"), T, T, False, virtual=True)
        self.assertEqual(st["last_stage"], "now")
        self.assertEqual(st["last_now_alert"], T.isoformat())
        self.assertFalse(alerts.user_rain_recent(st, T + timedelta(minutes=5)))

    def test_dry_after_rain_allows_alert(self):
        st = self.state(report("rain", T - timedelta(minutes=40)), report("dry", T - timedelta(minutes=10)))
        self.assertFalse(alerts.user_rain_recent(st, T))
        self.assertNotEqual(alerts.send_decision(st, "now", T)[1], "user_rain")

    def test_old_or_family_report_ignored(self):
        self.assertFalse(alerts.user_rain_recent(self.state(report("rain", T - timedelta(minutes=90))), T))
        self.assertFalse(alerts.user_rain_recent(self.state(report("rain", T - timedelta(minutes=5), "family")), T))

    def test_approach_stages_not_affected(self):
        st = self.state(report("rain", T - timedelta(minutes=10)))
        self.assertNotEqual(alerts.send_decision(st, "imminent", T)[1], "user_rain")


class LiveTests(unittest.TestCase):

    def setUp(self):
        telegram.LAST.clear()
        telegram.LAST.update(id=7, kind="photo")
        self.st = {}
        self.sent = []

    def send(self, reply_to, text):
        self.sent.append(text)
        return "ok"

    def test_wave13_21_cell_alert_not_edited_to_nearby(self):
        # 23:52, 12:48: "תא גשם בעוד דקות ספורות" נערך ל"גשם באזור". 3.4: אחרי 2 פריימים "כבר לא צפוי"
        live.remember(self.st, res("imminent", src="cell", mid=6, eta=(3, 10)), T, iso(T), True)
        t1, t2 = T + timedelta(minutes=5), T + timedelta(minutes=10)
        self.assertIsNone(live.update(self.st, nearby(), t1, t1, iso(t1), send=self.send))
        self.assertEqual(self.sent, [])
        self.assertEqual(live.update(self.st, nearby(), t2, t2, iso(t2), send=self.send), "cancel")
        self.assertNotIn("גשם באזור", self.sent[-1])

    def test_nearby_that_becomes_approach_sends_update(self):
        # 3.4: "גשם באזור" שהפך לגשם בדרך מצלצל. 3.5: כהודעת עדכון עם זמן הגעה, בתשובה להתראה
        live.remember(self.st, nearby(), T, iso(T), True)
        t1 = T + timedelta(minutes=5)
        self.assertEqual(live.update(self.st, res("imminent", mid=8, eta=(4, 14)), t1, t1, iso(t1), send=self.send),
                         "kind_changed")
        self.assertIn("הגשם בדרך אלינו, צפוי בעוד ~8 דק'", self.sent[-1])
        self.assertEqual(self.st["live"]["mkind"], "approach")

    def test_nearby_boosted_timed_frame_is_not_kind_changed(self):
        # 4.1.2: 7.12 17:34 "גשם באזור", 18:04 "צפוי בעוד ~44 דק'" ממערכת שעברה את הסף רק בזכות "גשם באזור"
        live.remember(self.st, nearby(), T, iso(T), True)
        t1 = T + timedelta(minutes=5)
        r = res("early", mid=44, eta=(20, 81))
        r["boost"] = "nearby"
        self.assertIsNone(live.update(self.st, r, t1, t1, iso(t1), send=self.send))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.st["live"]["mkind"], "nearby")

    def test_close_rain_keeps_nearby_no_far_eta(self):
        # 4.1.3: 8.12 01:40 "צפוי בעוד ~50 דק'" כשהגשם היה 5.8 ק"מ, ירד אחרי 8 דק'
        live.remember(self.st, nearby(), T, iso(T), True)
        t1 = T + timedelta(minutes=5)
        r = res("early", mid=50, eta=(26, 82))
        r["diag"] = {"nearest15_km": 5.8, "nearest_km": 10.3, "max_dbz_4km": 7.0}
        self.assertIsNone(live.update(self.st, r, t1, t1, iso(t1), send=self.send))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.st["live"]["mkind"], "nearby")
        self.assertEqual(self.st["live"].get("miss", 0), 0)

    def test_far_rain_still_kind_changed(self):
        # 7.12 04:07: גשם 15.8 ק"מ, נאמר ~24 דק', ירד 04:27 - העדכון נשאר
        live.remember(self.st, nearby(), T, iso(T), True)
        t1 = T + timedelta(minutes=5)
        r = res("early", mid=31, eta=(25, 38))
        r["diag"] = {"nearest15_km": 15.8, "nearest_km": 15.8, "max_dbz_4km": 0.0}
        self.assertEqual(live.update(self.st, r, t1, t1, iso(t1), send=self.send), "kind_changed")

    def test_shift_later_needs_a_second_frame(self):
        # 3.5: 14:08 -> 14:50 בפריים אחד לא שולח. רק כשגם הפריים הבא מאשר שזה מתעכב
        live.remember(self.st, res("imminent", mid=8, eta=(4, 12)), T, iso(T), True)
        t1, t2 = T + timedelta(minutes=5), T + timedelta(minutes=10)
        self.assertEqual(live.update(self.st, res("early", mid=45, eta=(35, 55)), t1, t1, iso(t1), send=self.send),
                         "pending")
        self.assertEqual(self.sent, [])
        self.assertEqual(live.update(self.st, res("early", mid=40, eta=(30, 50)), t2, t2, iso(t2), send=self.send),
                         "update")
        self.assertIn("שעת הגעה משוערת: 14:50", self.sent[-1])
        self.assertIn("מאוחר ב-42 דק' ממה שנאמר קודם (14:08)", self.sent[-1])


class MessageTests(unittest.TestCase):

    def test_wave14_wide_window_at_medium_confidence(self):
        # גל 14: חלון צר בציון 2 פספס. 3.4: ציון מתחת ל-3 -> טווח רחב יותר
        mid, lo, hi = messages.display_eta((10, 77), 30, 0, wide=True)
        self.assertGreater(hi - lo, 20)
        self.assertTrue(messages.wide_window(res("early", score=2)))
        self.assertFalse(messages.wide_window(res("early", score=3)))
        self.assertFalse(messages.wide_window(res("early", score=2, nowcast={"p": 0.9})))

    def test_wave20_regular_alert_unchanged(self):
        msg = messages.build_message(res("imminent", mid=8, eta=(4, 12)), T, T)
        self.assertIn("גשם בעוד דקות ספורות (~8 דק')", msg.splitlines()[0])


class StaleFrameTests(unittest.TestCase):
    """גל 12, 11:07: "גשם באזור" נשלח על פריים מ-10:50. 3.4: לא שולחים התראת "בדרך" על פריים בן יותר מ-15 דק'"""

    radar, history, tearDown = RunTests.radar, RunTests.history, RunTests.tearDown

    def setUp(self):
        RunTests.setUp(self)
        self.patches.pop(-2).stop()        # בלי ביטול בדיקת הגיל: הפריימים בבדיקה ישנים (4.0: האחרון הוא AGE_AWARE)

    def test_old_frame_does_not_alert(self):
        fields = [blob(-37 - 30 * (3 - k) / 6, 0, 12, 35) for k in range(4)]
        _, p = self.radar(fields)
        ok = mock.Mock(status_code=200)
        with p, mock.patch.object(bot.requests, "post", return_value=ok) as post:
            self.assertEqual(main.run(), 0)
        self.assertEqual(post.call_count, 0)
        h = self.history()[-1]
        self.assertEqual((h["sent"], h["hold"]), (False, "stale_frame"))


class ResumeTests(unittest.TestCase):
    def test_wave16_nearby_does_not_resume_by_default(self):
        self.assertFalse(config.RESUME_NEARBY)


if __name__ == "__main__":
    unittest.main()
