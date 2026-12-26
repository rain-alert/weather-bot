"""3.6: בדיקות מהשבת (4-5.12) ומהלילה של 6.12. בלי רשת.

RainViewer לבד לא קובע "יורד גשם" כשמכ"ם השירות לא רואה גשם מעל הבית, "גשם באזור" נעצר כשהחיזוי לנקודה
והתחזית לא תומכים, "בעוד דקות ספורות" על גל חדש אחרי שני פריימים יבשים, התחלת גשם זמנית לפי 4 ק"מ, ו"כבר
לא צפוי" כשהזמן שנאמר עבר והגשם נחלש"""
import os
import sys
import unittest
from datetime import datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, learn, live, stability, telegram  # noqa: E402
from rainbot.config import TZ, VERSION  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402

EAST = {"vx": 30.0, "vy": 0.0, "speed": 30.0, "consistent": True, "quality": 1.0}


def iso(t):
    return t.isoformat(timespec="seconds")


def res(stage="early", mid=40, house=0.0, score=3, **kw):
    r = {"stage": stage, "src": "system", "eta": (0, 0) if stage == "now" else (mid - 10, mid + 10),
         "eta_mid": 0 if stage == "now" else mid, "front_km": 6.0, "peak_dbz": 30.0, "score": score,
         "min_score": 3, "checks": {}, "motion": EAST, "motion_used": EAST, "trend": "steady",
         "forecast_agree": None, "watch": None, "nowcast": None, "cell": None, "diag": {"max_dbz_4km": house}}
    r.update(kw)
    return r


def wet_at(km, dbz=30.0):
    raw = np.zeros(XX.shape, dtype=float)
    raw[(np.abs(np.hypot(XX, YY) - km) < 0.6)] = dbz
    return raw


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertRegex(VERSION, r"^\d+\.\d+(\.\d+)?-beta$")


class RainViewerAloneTests(unittest.TestCase):
    """6.12 00:10: RainViewer ראה 22 dBZ מעל הבית בפריים אחד, מכ"ם השירות ראה גשם 3.2 ק"מ מכאן (25.8 dBZ)
    ולא מעל הבית. נשלח "יורד גשם", ובשעה 00:12 כתבת "יבש\""""
    CMP = {"rainviewer": {"age": 0.5, "near": 1.4, "at": True, "pk": 22.0, "ft": 1796508600},
           "ims": {"age": 10.5, "near": 3.2, "at": False, "pk": 25.8, "ft": 1796508000}}
    RT = datetime(2026, 12, 6, 0, 0, tzinfo=TZ)

    def test_single_rv_frame_rejected_when_ims_sees_rain_only_nearby(self):
        r = res(stage=None, score=0, eta=None, eta_mid=None)
        r = alerts.apply_sources(r, None, None, self.RT, self.CMP, state={})
        self.assertIsNone(r["stage"])
        self.assertTrue(r.get("rv_rejected"))

    def test_two_rv_frames_still_count(self):
        # 4.12 17:40: RainViewer ראה גשם מעל הבית גם בפריים 17:30, ומכ"ם השירות אישר ב-17:35.
        # 4.0: RainViewer גיבוי בלבד. כשמכ"ם השירות עדכני "יורד גשם" מחכה לו (כאן: הפריים של 17:35)
        st = {"rv_wet": [1796508600 - 600]}
        r = res(stage=None, score=0, eta=None, eta_mid=None)
        r = alerts.apply_sources(r, None, None, self.RT, self.CMP, state=st)
        self.assertIsNone(r["stage"])
        self.assertTrue(r.get("rv_rejected"))

    def test_ims_over_house_still_overrides(self):
        cmp = {"ims": {"age": 7.0, "near": 1.4, "at": True, "pk": 24.0}}
        r = alerts.apply_sources(res(stage=None, score=0, eta=None, eta_mid=None), None, None, self.RT, cmp, {})
        self.assertEqual(r["stage"], "now")

    def test_stale_ims_does_not_block(self):
        cmp = dict(self.CMP, ims=dict(self.CMP["ims"], age=25.0))
        r = alerts.apply_sources(res(stage=None, score=0, eta=None, eta_mid=None), None, None, self.RT, cmp, {})
        self.assertEqual(r["stage"], "now")


class NearbyForecastVetoTests(unittest.TestCase):
    """5.12 10:33: "גשם באזור" (26 dBZ 6 ק"מ מכאן), החיזוי לנקודה 10%, התחזית לא הסכימה, לא ירד גשם"""
    RT = datetime(2026, 12, 5, 10, 25, tzinfo=TZ)

    def nearby(self, p):
        return res(stage="early", score=1, nearby=True, eta=(0, 60), eta_mid=30,
                   nowcast={"p": p, "eta_mid": 40})

    def fc(self, wet):
        slot = (self.RT + timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M")
        return {"ok": True, "slots": [(slot, 1.0 if wet else 0.0)], "hourly": []}

    def test_vetoed_when_nowcast_low_and_forecast_dry(self):
        r = alerts.apply_sources(self.nearby(0.1), self.fc(False), None, self.RT)
        self.assertFalse(alerts.qualifies(r))
        self.assertEqual(r.get("nearby_veto"), "nowcast_forecast")

    def test_kept_when_forecast_agrees(self):
        # 2.12 13:12: החיזוי לנקודה 15%, התחזית הסכימה, ודיווחת "גשם" 4 דקות אחר כך
        r = alerts.apply_sources(self.nearby(0.15), self.fc(True), None, self.RT)
        self.assertTrue(alerts.qualifies(r))
        self.assertEqual(r["boost"], "nearby")

    def test_kept_when_nowcast_not_low(self):
        r = alerts.apply_sources(self.nearby(0.25), self.fc(False), None, self.RT)
        self.assertTrue(alerts.qualifies(r))

    def test_kept_without_forecast(self):
        r = alerts.apply_sources(self.nearby(0.1), None, None, self.RT)
        self.assertTrue(alerts.qualifies(r))


class NewWaveImminentTests(unittest.TestCase):
    """4.12: "יורד גשם" על פריים 21:05 (גל B), הגשם מעל הבית עד 21:50, ובפריים 22:00 "בעוד דקות ספורות"
    נחסם בהשתקה. הגשם (גל C) הגיע ב-22:05"""

    def setUp(self):
        self.st = {}
        t_now = datetime(2026, 12, 4, 21, 12, tzinfo=TZ)
        alerts.update_state(self.st, res("now", house=34.7), t_now, datetime(2026, 12, 4, 21, 5, tzinfo=TZ), True)
        # הגשם ממשיך מעל הבית עד פריים 21:50
        for hh, mm, house in ((21, 50, 30.0), (21, 55, 0.0)):
            rt = datetime(2026, 12, 4, hh, mm, tzinfo=TZ)
            stage = "now" if house >= 20 else None
            r = res(stage, house=house) if stage else res(None, house=house, score=0)
            alerts.update_state(self.st, r, rt + timedelta(minutes=7), rt, False)
        self.t = datetime(2026, 12, 4, 22, 7, tzinfo=TZ)
        self.frame = "2026-12-04T22:00:00+02:00"

    def test_imminent_after_two_dry_frames_is_new_wave(self):
        self.assertEqual(alerts.send_decision(self.st, "imminent", self.t, self.frame, 35.0, 0.0),
                         (True, "new_wave"))

    def test_early_still_waits(self):
        self.assertFalse(alerts.send_decision(self.st, "early", self.t, self.frame, 35.0, 0.0)[0])

    def test_drizzle_frame_waits(self):
        self.st["last_house_dbz"] = 16.0
        go, why = alerts.send_decision(self.st, "imminent", self.t, self.frame, 35.0, 0.0)
        self.assertNotEqual(why, "new_wave")

    def test_only_one_dry_frame_waits(self):
        frame = "2026-12-04T21:55:00+02:00"
        self.assertFalse(alerts.send_decision(self.st, "imminent", self.t, frame, 35.0, 0.0)[0])


class TentativeOnsetTests(unittest.TestCase):
    T = datetime(2026, 12, 5, 23, 0, tzinfo=TZ)

    def start(self):
        st = {}
        learn.observe(st, np.zeros(XX.shape), self.T)
        learn.observe(st, np.zeros(XX.shape), self.T + timedelta(minutes=35))
        self.assertIsNone(learn.observe(st, wet_at(3.5), self.T + timedelta(minutes=40)))
        self.assertIn("tent", st["learn"])
        return st

    def test_house_rain_sets_onset_time(self):
        # 5.12: 4 ק"מ ב-09:05, מעל הבית ב-09:15 (ואתה זוכר גשם ב-09:15)
        st = self.start()
        self.assertIsNone(learn.observe(st, wet_at(3.5), self.T + timedelta(minutes=45)))
        ev = learn.observe(st, wet_at(1.0), self.T + timedelta(minutes=50))
        self.assertEqual(ev["by"], "radar")
        self.assertEqual(ev["onset"][11:16], "23:47")
        self.assertNotIn("tent", st["learn"])

    def test_user_dry_drops_onset(self):
        # 6.12: 4 ק"מ ב-00:00, ו"יבש" שלך ב-00:12: לא נרשמת התחלת גשם
        st = self.start()
        learn.user_report(st, "dry", self.T + timedelta(minutes=50))
        n = len(st["learn"].get("events", []))
        self.assertIsNone(learn.observe(st, wet_at(3.5), self.T + timedelta(minutes=70)))
        self.assertEqual(len(st["learn"].get("events", [])), n)
        self.assertTrue(st["learn"]["user"][-1].get("tent_dropped"))

    def test_house_rain_after_user_dry_still_counts(self):
        # "יבש" שלך מבטל את ההתחלה הזמנית, אבל גשם שמגיע אחר כך מעל הבית עדיין נרשם
        st = self.start()
        learn.user_report(st, "dry", self.T + timedelta(minutes=42))
        self.assertIsNone(learn.observe(st, wet_at(3.5), self.T + timedelta(minutes=45)))
        ev = learn.observe(st, wet_at(1.0), self.T + timedelta(minutes=55))
        self.assertIsNotNone(ev)
        self.assertEqual(ev["by"], "radar")

    def test_ring_only_after_user_dry_never_counts(self):
        st = self.start()
        learn.user_report(st, "dry", self.T + timedelta(minutes=42))
        for k in range(45, 95, 5):
            self.assertIsNone(learn.observe(st, wet_at(3.5), self.T + timedelta(minutes=k)))

    def test_user_rain_sets_onset_time(self):
        st = self.start()
        out = learn.user_report(st, "rain", self.T + timedelta(minutes=48))
        self.assertEqual(out, "onset")
        self.assertEqual(st["learn"]["last_event"]["by"], "user")
        self.assertEqual(st["learn"]["last_event"]["onset"][11:16], "23:48")
        self.assertNotIn("tent", st["learn"])

    def test_without_confirmation_onset_stays_at_4km(self):
        st = self.start()
        ev = learn.observe(st, wet_at(3.5), self.T + timedelta(minutes=60))
        self.assertEqual(ev["by"], "radar4")
        self.assertEqual(ev["onset"][11:16], "23:37")

    def test_rain_over_house_at_once_is_immediate(self):
        st = {}
        learn.observe(st, np.zeros(XX.shape), self.T)
        ev = learn.observe(st, wet_at(1.0), self.T + timedelta(minutes=40))
        self.assertEqual(ev["by"], "radar")


class OverdueWeakTests(unittest.TestCase):
    """6.12: נאמר ~23:45, הגשם נחלש ונעצר 14 ק"מ מכאן (נשארו רק זיהוי מוקדם וחיזוי לנקודה של 40-60%),
    ושום עדכון לא נשלח עד "יורד גשם" השגוי של 00:10"""
    T0 = datetime(2026, 12, 5, 22, 57, tzinfo=TZ)

    def setUp(self):
        telegram.LAST.clear()
        telegram.LAST.update(id=11, kind="photo")
        self.st, self.sent, self.t = {}, [], self.T0
        first = res(mid=45)
        stability.track(self.st, first, self.t)
        live.remember(self.st, first, self.t, iso(self.t), True)

    def send(self, reply_to, text):
        self.sent.append(text)
        return "ok"

    def frame(self, r, step=5):
        self.t += timedelta(minutes=step)
        stability.track(self.st, r, self.t)
        return live.update(self.st, r, self.t, self.t, iso(self.t), send=self.send)

    def weak(self):
        return res(stage=None, score=0, eta=None, eta_mid=None, watch={"eta": [40, 80], "score": 2},
                   nowcast={"p": 0.5, "eta_mid": 60})

    def test_cancel_after_said_time_passed(self):
        out = [self.frame(self.weak()) for _ in range(12)]   # עד 23:57
        self.assertIn("cancel", out)
        i = out.index("cancel")
        self.assertGreaterEqual(self.t0_plus(i), 45 + 10)

    def t0_plus(self, i):
        return 5 * (i + 1)

    def test_cancel_even_with_narrow_window(self):
        # טווח צר (ודאות גבוהה): המעקב לא נגמר לפני שנשלח "כבר לא צפוי"
        self.setUp()
        first = res(mid=45, score=3, nowcast={"p": 0.95, "eta_mid": 45})
        self.st = {}
        stability.track(self.st, first, self.T0)
        live.remember(self.st, first, self.T0, iso(self.T0), True)
        self.t = self.T0
        out = [self.frame(self.weak()) for _ in range(14)]
        self.assertIn("cancel", out)

    def test_back_update_blocks_resume(self):
        self.st["live"].update(cancelled=True, cancelled_at=iso(self.T0 + timedelta(minutes=20)))
        self.st["cancelled_alert"] = iso(self.T0 + timedelta(minutes=20))
        self.st["last_alert"] = iso(self.T0)
        self.t = self.T0 + timedelta(minutes=20)
        self.assertEqual(self.frame(res(mid=20)), "back")
        self.assertFalse(live.resume(self.st, self.t + timedelta(minutes=5), "cooldown"))

    def test_no_cancel_before_said_time(self):
        out = [self.frame(self.weak()) for _ in range(8)]    # עד 23:37
        self.assertNotIn("cancel", out)

    def test_drizzle_near_house_no_cancel(self):
        w = self.weak()
        w["diag"] = {"max_dbz_4km": 18.0}
        out = [self.frame(w) for _ in range(12)]
        self.assertNotIn("cancel", out)


if __name__ == "__main__":
    unittest.main()


class CloseRainNearbyFrameTests(unittest.TestCase):
    """3.6.1: 6.12 03:18 "בדרך" (~04:15). ב-03:52 גשם של 20 dBZ עד 4 ק"מ, אבל הפריים זוהה כ"גשם באזור", ולא
    נשלח "עלול להתחיל בכל רגע". הגשם ירד ב-03:47"""

    def test_close_update_on_nearby_frame(self):
        telegram.LAST.clear()
        telegram.LAST.update(id=11, kind="photo")
        st, sent = {}, []
        t0 = datetime(2026, 12, 6, 3, 18, tzinfo=TZ)
        first = res(mid=57)
        stability.track(st, first, t0)
        live.remember(st, first, t0, iso(t0), True)
        t = t0 + timedelta(minutes=34)
        r = res(stage="early", score=2, nearby=True, eta=(0, 53), eta_mid=30, house=20.3, boost="nearby")
        out = live.update(st, r, t, t, iso(t), send=lambda *a: sent.append(a) or "ok")
        self.assertEqual(out, "close")
        self.assertEqual(len(sent), 1)


class EdgeGuardTests(unittest.TestCase):
    def test_off_by_default(self):
        from rainbot import config
        self.assertEqual(config.ETA_EDGE_GUARD, os.environ.get("ETA_EDGE_GUARD", "off"))

    def test_cap_and_avg(self):
        r = {"diag": {"upwind20_km": 8.6}, "motion": {"speed": 39.7, "consistent": True}}
        from unittest import mock
        with mock.patch.object(learn, "ETA_EDGE_GUARD", "cap"):
            self.assertAlmostEqual(learn._edge_guard(dict(r), 57.0), 8.6 / 39.7 * 60 + 15, places=3)
            self.assertEqual(learn._edge_guard(dict(r), 20.0), 20.0)
        with mock.patch.object(learn, "ETA_EDGE_GUARD", "avg"):
            self.assertAlmostEqual(learn._edge_guard(dict(r), 57.0), (57.0 + 8.6 / 39.7 * 60) / 2, places=3)
        with mock.patch.object(learn, "ETA_EDGE_GUARD", "off"):
            self.assertEqual(learn._edge_guard(dict(r), 57.0), 57.0)


class HeavyMidRainTests(unittest.TestCase):
    """3.6.1: 6.12 ערב. "מתחזק" ב-19:48 (47.6 dBZ), ואז רצועות של 49-51 dBZ ב-20:20 וב-20:51 בלי שום הודעה"""

    def setUp(self):
        self.st = {}
        d = datetime(2026, 12, 6, 19, 40, tzinfo=TZ)
        r = res("now", house=47.6, peak_dbz=47.6)
        alerts.update_state(self.st, r, d + timedelta(minutes=8), d, True)
        self.st["intensified"] = True
        self.st["last_alert_peak"] = 47.6
        for mm, house in ((45, 27.1), (50, 19.7), (55, 22.0), (60, 23.8), (65, 0.0)):
            rt = d + timedelta(minutes=mm - 40)
            alerts.update_state(self.st, res("now", house=house, peak_dbz=house), rt + timedelta(minutes=7), rt, False)

    def still_raining(self, t, frame):
        # הגשם נמשך ("יורד גשם" בפריים הקודם), כמו בערב של 6.12
        self.st["last_now_seen"] = (t - timedelta(minutes=5)).isoformat()
        self.st["last_now_radar"] = frame

    def test_heavy_band_imminent_mid_rain(self):
        t = datetime(2026, 12, 6, 20, 12, tzinfo=TZ)
        go, why = alerts.send_decision(self.st, "imminent", t, "2026-12-06T20:05:00+02:00", 46.0, 0.0,
                                       near={"d10": 37.9, "up": 5.8, "p": 1.0})
        self.assertEqual((go, why), (True, "heavy_soon"))

    def test_heavy_band_imminent_needs_sure_nowcast_and_far_core(self):
        # ארכיון 2-6.12: חיזוי לא בטוח, או 40+ כבר עד 10 ק"מ כשהבית יבש = תאים שעוברים ליד
        t = datetime(2026, 12, 6, 20, 12, tzinfo=TZ)
        for near in ({"d10": 37.9, "up": 5.8, "p": 0.28}, {"d10": 44.1, "up": 5.1, "p": 1.0}):
            go, why = alerts.send_decision(self.st, "imminent", t, "2026-12-06T20:05:00+02:00", 46.0, 0.0,
                                           near=near)
            self.assertEqual((go, why), (False, "cooldown"))

    def test_heavy_band_close_while_dry_now_stage(self):
        t = datetime(2026, 12, 6, 20, 48, tzinfo=TZ)
        self.still_raining(t, "2026-12-06T20:35:00+02:00")
        go, why = alerts.send_decision(self.st, "now", t, "2026-12-06T20:40:00+02:00", 20.0, 0.0,
                                       near={"d10": 50.7, "up": 5.1})
        self.assertEqual((go, why), (True, "heavy_soon"))

    def test_intensify_rearmed_after_weak_frames(self):
        t = datetime(2026, 12, 6, 20, 27, tzinfo=TZ)
        self.still_raining(t, "2026-12-06T20:15:00+02:00")
        go, why = alerts.send_decision(self.st, "now", t, "2026-12-06T20:20:00+02:00", 47.7, 47.7,
                                       near={"d10": 47.7, "up": 1.4})
        self.assertEqual((go, why), (True, "intensify"))

    def test_no_heavy_soon_twice_in_30_min(self):
        t = datetime(2026, 12, 6, 20, 12, tzinfo=TZ)
        r = res("imminent", house=0.0, peak_dbz=46.0)
        alerts.update_state(self.st, dict(r, sent_why="heavy_soon"), t, t - timedelta(minutes=7), True)
        self.st["heavy_soon_t"] = t.isoformat()
        t2 = t + timedelta(minutes=20)
        go, _ = alerts.send_decision(self.st, "imminent", t2, "2026-12-06T20:25:00+02:00", 48.0, 0.0,
                                     near={"d10": 48.0, "up": 5.0})
        self.assertFalse(go)

    def test_not_when_house_already_heavy(self):
        t = datetime(2026, 12, 6, 20, 12, tzinfo=TZ)
        go, why = alerts.send_decision(self.st, "imminent", t, "2026-12-06T20:05:00+02:00", 46.0, 33.0,
                                       near={"d10": 46.0, "up": 2.0})
        self.assertNotEqual(why, "heavy_soon")

    def test_weak_band_no_alert(self):
        t = datetime(2026, 12, 6, 20, 12, tzinfo=TZ)
        go, why = alerts.send_decision(self.st, "imminent", t, "2026-12-06T20:05:00+02:00", 30.0, 0.0,
                                       near={"d10": 30.0, "up": 5.8})
        self.assertFalse(go)

    def test_message_text(self):
        from rainbot import messages
        t = datetime(2026, 12, 6, 20, 42, tzinfo=TZ)
        r = res("now", house=0.0, peak_dbz=20.0)
        r["diag"]["max_dbz_10km"] = 50.7
        msg = messages.build_message(r, t, t, None, "heavy_soon")
        self.assertIn("ייתכן גשם חזק יותר", msg)
        self.assertIn("51 dBZ", msg)
        self.assertNotIn("יורד גשם", msg)
