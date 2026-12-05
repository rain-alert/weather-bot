"""בדיקות לתיקונים מהפקת הלקחים של 2.12 (טווחים רחבים, עריכות ישנות, "יורד גשם" חוזר). בלי רשת"""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, learn, live, messages, telegram, thresholds  # noqa: E402
from rainbot.config import TZ  # noqa: E402

T = datetime(2026, 12, 2, 8, 37, tzinfo=TZ)
M = {"vx": 22.0, "vy": 0.0, "speed": 22.0}


def iso(t):
    return t.isoformat(timespec="seconds")


def res(stage, eta=(10, 77), mid=18, **kw):
    r = {"stage": stage, "src": "system", "eta": (0, 0) if stage == "now" else eta,
         "eta_mid": 0 if stage == "now" else mid, "front_km": 4.0, "peak_dbz": 33.0, "score": 3, "min_score": 3,
         "checks": {}, "motion_used": M, "trend": "down", "forecast_agree": True, "watch": None, "nowcast": None,
         "diag": {"max_dbz_4km": 0.0}}
    r.update(kw)
    return r


class DisplayTests(unittest.TestCase):

    def test_window_is_median_plus_minus_at_most_10(self):
        # 08:37: p10-p90 של 10-77 דקות -> "בעוד ~18 דק'" וטווח של 20 דקות לכל היותר
        mid, lo, hi = messages.display_eta((10, 77), 18, 0)
        self.assertEqual((mid, lo, hi), (18, 8, 28))
        mid, lo, hi = messages.display_eta((15, 30), 22, 0)
        self.assertEqual(hi - lo, 10)                 # טווח צר מלכתחילה: 5 לכל צד
        self.assertEqual(messages.display_eta((10, 77), 18, 7)[0], 11)   # פריים בן 7 דקות

    def test_imminent_header_matches_time_line(self):
        msg = messages.build_message(res("imminent"), T, T)
        self.assertIn("בעוד דקות ספורות (~18 דק')", msg.splitlines()[0])
        self.assertIn("בעוד ~18 דק'", msg)
        self.assertIn("בין 08:45 ל-09:05", msg)
        self.assertNotIn("10-77", msg)

    def test_close_rain_says_any_moment(self):
        # 07:40: גשם 3 ק"מ מהבית, והחיזוי אמר 15-52 דקות. התחיל לרדת ב-07:44
        r = res("early", eta=(24, 68), mid=48, diag={"max_dbz_4km": 31.2}, nearby_thr=25.0)
        msg = messages.build_message(r, T, T)
        self.assertIn("עלול להתחיל בכל רגע", msg)
        self.assertIn("הגשם העיקרי", msg)

    def test_no_close_rain_override_when_weak_or_imminent(self):
        weak = messages.build_message(res("early", eta=(24, 68), mid=48, diag={"max_dbz_4km": 18.0}), T, T)
        self.assertNotIn("בכל רגע", weak)
        soon = messages.build_message(res("imminent", eta=(5, 20), mid=10, diag={"max_dbz_4km": 35.0}), T, T)
        self.assertNotIn("בכל רגע", soon)


class NowRepeatTests(unittest.TestCase):

    def state_after_now(self, t, peak=30.0):
        st = {}
        r = res("now", peak_dbz=peak)
        alerts.update_state(st, r, t, t, sent=True)
        return st

    def test_no_second_now_during_continuous_rain(self):
        t0 = datetime(2026, 12, 2, 1, 34, tzinfo=TZ)
        st = self.state_after_now(t0, peak=49.0)
        t = t0
        for k in range(1, 20):           # גשם רציף, פריים כל 5 דקות
            t = t0 + timedelta(minutes=5 * k)
            go, why = alerts.send_decision(st, "now", t, iso(t), 42.0)
            self.assertFalse(go, why)
            alerts.update_state(st, res("now", peak_dbz=42.0), t, t, sent=False)

    def test_now_again_after_a_break(self):
        t0 = datetime(2026, 12, 2, 1, 34, tzinfo=TZ)
        st = self.state_after_now(t0)
        t = t0 + timedelta(minutes=45)
        self.assertEqual(alerts.send_decision(st, "now", t, iso(t), 30.0), (True, "new_wave"))

    def test_intensify_only_once_per_rain(self):
        t0 = datetime(2026, 12, 2, 12, 22, tzinfo=TZ)
        st = self.state_after_now(t0, peak=30.0)
        t1 = t0 + timedelta(minutes=10)
        self.assertEqual(alerts.send_decision(st, "now", t1, iso(t1), 45.0), (True, "intensify"))
        r = res("now", peak_dbz=45.0, sent_why="intensify")
        alerts.update_state(st, r, t1, t1, sent=True)
        st["last_alert_peak"] = 30.0          # גם אם השיא ירד ועלה שוב
        t2 = t1 + timedelta(minutes=10)
        alerts.update_state(st, res("now"), t2, t2, sent=False)
        self.assertFalse(alerts.send_decision(st, "now", t2, iso(t2), 46.0)[0])


class LiveEditTests(unittest.TestCase):

    def setUp(self):
        telegram.LAST.clear()
        telegram.LAST.update(id=7, kind="photo")
        self.st = {}
        self.calls = []
        live.remember(self.st, res("imminent"), T, iso(T), True)

    def send(self, *a):
        self.calls.append(a)
        return "ok"

    def test_update_is_a_new_reply_not_an_edit(self):
        # 3.5: הגשם מקדים ומגיע בתוך 15 דקות: הודעה חדשה מיד, בתשובה להתראה של 08:37
        t = T + timedelta(minutes=5)
        self.assertEqual(live.update(self.st, res("imminent", mid=5, eta=(2, 9)), t, t, iso(t), send=self.send),
                         "urgent")
        self.assertEqual(self.calls[-1][0], 7)
        self.assertIn("שעת הגעה משוערת: 08:47", self.calls[-1][1])
        self.assertIn("מוקדם ב-8 דק'", self.calls[-1][1])

    def test_tracking_ends_after_window_when_no_rain_coming(self):
        # הטווח שהוצג נגמר ב-09:05. בלי גשם בדרך המעקב נגמר (לא כמו 08:37 שנערכה עד 10:07)
        t = T + timedelta(minutes=45)
        self.assertIsNone(live.update(self.st, res(None, eta=None, mid=None), t, t, iso(t), send=self.send))
        self.assertNotIn("live", self.st)
        self.assertEqual(self.calls, [])

    def test_overdue_rain_still_tracked_for_an_hour(self):
        # 3.5: גל 26 - נאמר 06:25, הגשם הגיע 07:27. כל עוד הגשם בדרך ממשיכים לעקוב עד שעה אחרי הטווח
        t = T + timedelta(minutes=45)
        self.assertEqual(live.update(self.st, res("early", eta=(5, 25), mid=12), t, t, iso(t), send=self.send),
                         "urgent")                     # נאמר 08:55, עכשיו 09:22 ועוד ~12 דק': "מתעכב"
        self.assertIn("מאוחר ב-", self.calls[-1][1])
        t2 = T + timedelta(minutes=150)
        self.assertIsNone(live.update(self.st, res("early", eta=(30, 60), mid=40), t2, t2, iso(t2), send=self.send))
        self.assertNotIn("live", self.st)

    def test_big_shift_is_confirmed_then_sent(self):
        t = T + timedelta(minutes=5)
        r = res("early", eta=(30, 70), mid=45)        # מ-08:55 ל-09:27
        self.assertEqual(live.update(self.st, r, t, t, iso(t), send=self.send), "pending")
        self.assertEqual(self.calls, [])
        t2 = t + timedelta(minutes=5)
        self.assertEqual(live.update(self.st, res("early", eta=(25, 65), mid=40), t2, t2, iso(t2), send=self.send),
                         "update")
        self.assertEqual(len(self.calls), 1)
        self.assertIn("live", self.st)


class IndicationTests(unittest.TestCase):

    def watch_res(self):
        r = res(None, eta=None, mid=None)
        r["watch"] = {"eta": (55, 95), "eta_mid": 75, "score": 2, "quality": 0.7, "cluster_km2": 400.0,
                      "trend": "steady", "forecast_agree": True, "peak_dbz": 35.0, "front_km": 35.0}
        return r

    def test_only_after_long_dry_spell(self):
        r = self.watch_res()
        self.assertTrue(alerts.watch_decision({}, r, T))
        rainy = {"learn": {"user": [{"t": iso(T - timedelta(hours=3)), "kind": "rain"}]}}
        self.assertFalse(alerts.watch_decision(rainy, r, T))
        old = {"learn": {"user": [{"t": iso(T - timedelta(hours=7)), "kind": "rain"}]},
               "last_now_seen": iso(T - timedelta(hours=7))}
        self.assertTrue(alerts.watch_decision(old, r, T))
        undone = {"learn": {"user": [{"t": iso(T - timedelta(hours=1)), "kind": "rain", "undone": True}]}}
        self.assertTrue(alerts.watch_decision(undone, r, T))

    def test_low_score_early_becomes_indication(self):
        # 1-2.12 בלילה: מערכת 20 ק"מ מכאן, "מוקדמת" בציון 2 (לא נשלחה)
        r = res("early", eta=(30, 80), mid=50, score=2, cluster_km2=500.0, motion={"quality": 0.6, **M}, trend="steady")
        alerts.indication_candidate(r)
        self.assertTrue(r["watch"]["from_early"])
        self.assertTrue(alerts.watch_ok(r))
        self.assertTrue(alerts.watch_decision({}, r, T))
        msg = messages.watch_message(r, T, T)
        self.assertIn("זיהוי מוקדם", msg.splitlines()[0])
        self.assertIn("בעוד כ-50 דק'", msg)

    def test_qualifying_early_is_not_indication(self):
        r = res("early", eta=(30, 80), mid=40)
        alerts.indication_candidate(r)
        self.assertIsNone(r["watch"])


class LearningFixTests(unittest.TestCase):

    def test_negative_during_rain_is_not_false_alarm(self):
        st = {"learn": {"user": [{"t": "2026-12-02T07:44:25+02:00", "kind": "rain"}], "thr": {}}}
        t = thresholds._thr(st)
        t["sig"] = [{"t": "2026-12-02T07:50:00+02:00", "wet": False, "nearby_dbz": 27.5},
                    {"t": "2026-12-02T11:00:00+02:00", "wet": False, "nearby_dbz": 26.0}]
        now = datetime(2026, 12, 2, 12, 40, tzinfo=TZ)
        out = thresholds._resolve_negatives(t, now, thresholds._rain_reports(st))
        self.assertEqual([c["t"] for _k, c in out], ["2026-12-02T11:00:00+02:00"])

    def test_repair_2dec_resets_spread_and_bad_negatives_once(self):
        st = {"learn": {"params": {"system": {"eta_scale": 0.99, "spread": 2.0}},
                        "user": [{"t": "2026-12-02T07:44:25+02:00", "kind": "rain"},
                                 {"t": "2026-12-02T08:33:10+02:00", "kind": "rain"}],
                        "thr": {"values": {"nearby_dbz": 28.0},
                                "cases": {"nearby_dbz": [
                                    {"t": "2026-12-02T07:50:00+02:00", "v": 27.5, "y": 0},
                                    {"t": "2026-12-02T08:50:00+02:00", "v": 26.4, "y": 0},
                                    {"t": "2026-11-30T21:55:00+02:00", "v": 29.8, "y": 0},
                                    {"t": "2026-12-02T10:25+02:00", "v": 26.9, "y": 1}], "solo_p": []}}}}
        fixed = learn.repair_2dec(st)
        self.assertIn("1.3", fixed)
        self.assertEqual(st["learn"]["params"]["system"]["spread"], 1.3)
        self.assertEqual(len(st["learn"]["thr"]["cases"]["nearby_dbz"]), 2)
        self.assertEqual(thresholds.current(st)["nearby_dbz"], 25.0)
        self.assertIsNone(learn.repair_2dec(st))

    def test_spread_uses_only_recent_short_lead_samples(self):
        base = datetime(2026, 12, 2, 10, 0, tzinfo=TZ)
        ss = [{"m": iso(base - timedelta(days=5)), "raw": 30, "inside": False},
              {"m": iso(base - timedelta(hours=1)), "raw": 90, "inside": False},
              {"m": iso(base), "raw": 20, "inside": True}]
        self.assertEqual(learn._recent_samples(ss), [ss[2]])


if __name__ == "__main__":
    unittest.main()


class CellNotOverHouseTests(unittest.TestCase):
    """20:07: "גשם חזק עכשיו" כשמרכז התא (41 dBZ) היה 10 ק"מ מכאן ולא ירד גשם עד 4 ק"מ"""

    def run_with_cell(self, field):
        import numpy as np
        from unittest import mock
        from rainbot import analysis
        times = [1764700000 + 600 * k for k in range(4)]
        fields = [field.astype(np.float32)] * 4
        cell = {"alert": {"stage": "now", "min_score": 2, "eta": (0, 0), "eta_mid": 0, "score": 3, "dist": 10.5,
                          "edge_km": 2.0, "peak": 41.0, "area_km2": 60.0, "vx": 39.0, "vy": 0.0, "speed": 39.0,
                          "n": 4, "adj": True, "popup": False, "trend": "up", "peaks": [30, 35, 41]},
                "dbg": {"why": "ok"}, "draw": []}
        with mock.patch.object(analysis, "analyze_cells", return_value=cell):
            return analysis.analyze(fields, times)

    def blob(self, cx, r, dbz):
        from rainbot.radar import XX, YY
        import numpy as np
        f = np.zeros(XX.shape, np.float32)
        f[(XX - cx) ** 2 + YY ** 2 <= r * r] = dbz
        return f

    def test_cell_without_rain_near_house_is_not_now(self):
        r = self.run_with_cell(self.blob(10.5, 3.0, 41.0))
        self.assertEqual(r["src"], "cell")
        self.assertEqual(r["stage"], "imminent")
        self.assertTrue(r["cell_not_over"])

    def test_cell_over_house_uses_house_strength(self):
        f = self.blob(10.5, 3.0, 41.0) + self.blob(0.0, 2.0, 25.0)
        r = self.run_with_cell(f)
        self.assertEqual(r["stage"], "now")
        self.assertEqual(r["peak_dbz"], 25.0)
        # 25 dBZ מעל הבית: לא "מתחזק", גם כשליבת התא 41
        st = {"last_alert": "2026-12-02T19:42:00+02:00", "last_stage": "now", "last_alert_peak": 32.0,
              "last_rain_seen": "2026-12-02T20:02:00+02:00", "last_now_seen": "2026-12-02T20:02:00+02:00"}
        t = datetime(2026, 12, 2, 20, 7, tzinfo=TZ)
        self.assertFalse(alerts.send_decision(st, "now", t, None, r["peak_dbz"])[0])


class RainEndUpwindTests(unittest.TestCase):

    def test_no_rain_end_while_fast_rain_approaches(self):
        t0 = datetime(2026, 12, 2, 18, 40, tzinfo=TZ)
        st = {"last_now_alert": iso(t0), "last_now_seen": iso(t0)}
        t = t0 + timedelta(minutes=50)
        base = {"stage": None, "diag": {"max_dbz_10km": 0.0, "upwind20_km": None},
                "motion": {"speed": 38.0, "vx": 38.0, "vy": 0.0}}
        self.assertTrue(alerts.rain_end_decision(st, base, t))
        coming = {**base, "diag": {"max_dbz_10km": 0.0, "upwind20_km": 17.0}}
        self.assertFalse(alerts.rain_end_decision(st, coming, t))
        slow = {**coming, "motion": {"speed": 10.0, "vx": 10.0, "vy": 0.0}}
        self.assertTrue(alerts.rain_end_decision(st, slow, t))


class NightWaveTests(unittest.TestCase):
    """2.12 23:12 "יורד גשם" על גשם קל בקצה, 23:15 כתבת "יבש", רצועה של 42 dBZ 5 ק"מ מכאן, וההתראה
    הבאה יצאה רק ב-23:33 (הגשם ב-23:35)"""

    def setUp(self):
        self.t_now = datetime(2026, 12, 2, 23, 12, tzinfo=TZ)
        self.st = {}
        alerts.update_state(self.st, res("now", peak_dbz=28.3), self.t_now,
                            datetime(2026, 12, 2, 23, 5, tzinfo=TZ), sent=True)
        self.t = datetime(2026, 12, 2, 23, 22, tzinfo=TZ)
        self.frame = "2026-12-02T23:15:00+02:00"

    def test_weak_now_then_stronger_band_is_new_wave(self):
        self.assertEqual(alerts.send_decision(self.st, "imminent", self.t, self.frame, 42.4, 0.0), (True, "new_wave"))

    def test_same_strength_or_rain_over_house_still_waits(self):
        # 3.6: הפריים של "יורד גשם" היה רטוב מעל הבית (28 dBZ עד 4 ק"מ): עוד אין שני פריימים יבשים
        self.st["last_house_dbz"] = 28.3
        self.assertFalse(alerts.send_decision(self.st, "imminent", self.t, self.frame, 33.0, 0.0)[0])
        self.assertFalse(alerts.send_decision(self.st, "imminent", self.t, self.frame, 42.4, 30.0)[0])

    def test_user_dry_after_now_is_new_wave(self):
        self.st["learn"] = {"user": [{"t": "2026-12-02T23:15:03+02:00", "kind": "dry"}]}
        self.assertEqual(alerts.send_decision(self.st, "imminent", self.t, self.frame, 30.0, 20.0), (True, "new_wave"))
        self.st["learn"]["user"][0]["undone"] = True
        self.assertFalse(alerts.send_decision(self.st, "imminent", self.t, self.frame, 30.0, 20.0)[0])
