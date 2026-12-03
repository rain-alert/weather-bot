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
        st = {}
        alerts.remember_rv(st, {"rainviewer": {"at": True, "ft": self.FT - 600}})
        r = res(None, eta=None, mid=None)
        alerts.apply_sources(r, None, None, T, self.cmp(), st)
        self.assertEqual(r["stage"], "now")
        self.assertEqual(r["boost"], "radar_rainviewer")

    def test_ims_sees_rain_keeps_old_behaviour(self):
        r = res(None, eta=None, mid=None)
        alerts.apply_sources(r, None, None, T, self.cmp(ims_at=True, ims_pk=30.0), {})
        self.assertEqual(r["stage"], "now")

    def test_without_state_old_behaviour(self):
        r = res(None, eta=None, mid=None)
        alerts.apply_sources(r, None, None, T, self.cmp())
        self.assertEqual(r["stage"], "now")


class Wave17UserRainTests(unittest.TestCase):
    """20:20: "יורד גשם" נשלח 49 דקות אחרי שהמשתמש כתב "גשם" (19:31)"""

    def state(self, *reports):
        return {"last_rain_seen": iso(T - timedelta(minutes=5)), "learn": {"user": list(reports)}}

    def test_user_rain_holds_now_alert(self):
        st = self.state(report("rain", T - timedelta(minutes=49)))
        self.assertEqual(alerts.send_decision(st, "now", T), (False, "user_rain"))

    def test_virtual_now_is_recorded(self):
        st = self.state(report("rain", T - timedelta(minutes=49)))
        st["realert"] = iso(T)
        alerts.update_state(st, res("now"), T, T, False, virtual=True)
        self.assertEqual(st["last_stage"], "now")
        self.assertEqual(st["last_now_alert"], T.isoformat())
        self.assertNotIn("realert", st)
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

    def send(self, mid, kind, text):
        self.sent.append(text)
        return "ok"

    def test_wave13_21_cell_alert_not_edited_to_nearby(self):
        # 23:52, 12:48: "תא גשם בעוד דקות ספורות" נערך ל"גשם באזור". 3.4: לא עורכים, ואחרי 2 פריימים מבטלים
        live.remember(self.st, res("imminent", src="cell", mid=6, eta=(3, 10)), T, iso(T), True)
        t1, t2 = T + timedelta(minutes=5), T + timedelta(minutes=10)
        self.assertIsNone(live.update(self.st, nearby(), t1, t1, iso(t1), send=self.send))
        self.assertEqual(self.sent, [])
        self.assertEqual(live.update(self.st, nearby(), t2, t2, iso(t2), send=self.send), "cancel")
        self.assertNotIn("גשם באזור", self.sent[-1])

    def test_nearby_that_becomes_approach_rings(self):
        live.remember(self.st, nearby(), T, iso(T), True)
        t1 = T + timedelta(minutes=5)
        self.assertEqual(live.update(self.st, res("imminent", mid=8, eta=(4, 14)), t1, t1, iso(t1), send=self.send),
                         "kind_changed")
        self.assertNotIn("live", self.st)
        self.assertIn("realert", self.st)
        self.assertEqual(self.sent, [])

    def test_wave18_header_stays_cell(self):
        # 20:52: "תא גשם מגיע" נערך ל"גשם בעוד" כשהחישוב עבר מהתא למערכת
        c = {"dbz": 35.0, "popup": False}
        live.remember(self.st, res("imminent", src="cell", cell=c, mid=8, eta=(4, 14)), T, iso(T), True)
        t1 = T + timedelta(minutes=5)
        self.assertEqual(live.update(self.st, res("imminent", mid=4, eta=(2, 9)), t1, t1, iso(t1), send=self.send),
                         "edit")
        self.assertIn("תא גשם", self.sent[-1].splitlines()[0])

    def test_user_dry_note_in_edit(self):
        # 14:17, 20:53: המשתמש כתב "יבש" בזמן שההתראה פעילה
        live.remember(self.st, res("early", mid=25, eta=(15, 35)), T, iso(T), True)
        self.st["learn"] = {"user": [report("dry", T + timedelta(minutes=3))]}
        t1 = T + timedelta(minutes=5)
        self.assertEqual(live.update(self.st, res("early", mid=20, eta=(10, 30)), t1, t1, iso(t1), send=self.send),
                         "edit")
        self.assertIn("עדיין לא הגיע אצלך (דיווחת 14:03)", self.sent[-1])

    def test_family_dry_has_no_note(self):
        self.assertIsNone(live._user_dry_after({"learn": {"user": [report("dry", T, "family")]}}, T - timedelta(1)))

    def test_change_text(self):
        self.assertEqual(live.change_text(T, T + timedelta(minutes=6)), "נדחה ב-6 דק'")
        self.assertEqual(live.change_text(T, T - timedelta(minutes=8)), "הוקדם ב-8 דק'")
        self.assertIsNone(live.change_text(T, T + timedelta(minutes=2)))

    def test_shift_sets_direction(self):
        live.remember(self.st, res("imminent", mid=8, eta=(4, 12)), T, iso(T), True)
        t1 = T + timedelta(minutes=5)
        self.assertEqual(live.update(self.st, res("early", mid=45, eta=(35, 55)), t1, t1, iso(t1), send=self.send),
                         "shifted")
        self.assertEqual(self.st["realert_dir"], "later")


class MessageTests(unittest.TestCase):

    def test_wave14_wide_window_at_medium_confidence(self):
        # גל 14: חלון צר בציון 2 פספס. 3.4: ציון מתחת ל-3 -> טווח רחב יותר
        mid, lo, hi = messages.display_eta((10, 77), 30, 0, wide=True)
        self.assertGreater(hi - lo, 20)
        self.assertTrue(messages.wide_window(res("early", score=2)))
        self.assertFalse(messages.wide_window(res("early", score=3)))
        self.assertFalse(messages.wide_window(res("early", score=2, nowcast={"p": 0.9})))

    def test_wave4_correction_header(self):
        # 02:35: הודעת תיקון נראתה כמו עוד התראה רגילה
        msg = messages.build_message(res("early", mid=40, eta=(30, 50), shift_dir="later"), T, T, None,
                                     "forecast_changed")
        self.assertIn("עדכון: הגשם הקרוב חלף או מתעכב", msg.splitlines()[0])
        self.assertIn("14:40", msg.splitlines()[0])

    def test_wave20_regular_alert_unchanged(self):
        msg = messages.build_message(res("imminent", mid=8, eta=(4, 12)), T, T)
        self.assertIn("גשם בעוד דקות ספורות (~8 דק')", msg.splitlines()[0])


class StaleFrameTests(unittest.TestCase):
    """גל 12, 11:07: "גשם באזור" נשלח על פריים מ-10:50. 3.4: לא שולחים התראת "בדרך" על פריים בן יותר מ-15 דק'"""

    radar, history, tearDown = RunTests.radar, RunTests.history, RunTests.tearDown

    def setUp(self):
        RunTests.setUp(self)
        self.patches.pop().stop()          # בלי ביטול בדיקת הגיל: הפריימים בבדיקה ישנים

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
