"""3.5: בדיקות מהגלים 22-28 (4.12) ומהגלים הטובים 9, 11, 19, 20 (3.12). בלי רשת.

עדכונים כהודעות חדשות (בלי עריכה), "זמן הגעה לא ברור", "גשם חזק יותר בדרך" בזמן טפטוף,
גשם עד 4 ק"מ = "בכל רגע", סינון מהירות חריגה, ולמידה ל1-ל5"""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, learn, live, messages, stability, telegram  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402

T = datetime(2026, 12, 4, 5, 48, tzinfo=TZ)
EAST = {"vx": 24.0, "vy": 0.0, "speed": 24.0, "consistent": True, "quality": 1.0}


def iso(t):
    return t.isoformat(timespec="seconds")


def res(stage="early", mid=40, eta=None, house=0.0, speed=None, **kw):
    m = dict(EAST, speed=speed) if speed else EAST
    r = {"stage": stage, "src": "system", "eta": (0, 0) if stage == "now" else (eta or (mid - 10, mid + 10)),
         "eta_mid": 0 if stage == "now" else mid, "front_km": 6.0, "peak_dbz": 33.0, "score": 3, "min_score": 3,
         "checks": {}, "motion": m, "motion_used": m, "trend": "steady", "forecast_agree": True, "watch": None,
         "nowcast": None, "cell": None, "diag": {"max_dbz_4km": house}}
    r.update(kw)
    return r


class Replay:
    """מריץ רצף פריימים (כל 5 דקות) דרך stability.track ו-live.update, כמו הבוט החי"""

    def __init__(self, first, t0=T):
        telegram.LAST.clear()
        telegram.LAST.update(id=11, kind="photo")
        self.st, self.sent, self.t = {}, [], t0
        stability.track(self.st, first, t0)
        live.remember(self.st, first, t0, iso(t0), True)

    def send(self, reply_to, text):
        self.sent.append((reply_to, text))
        return "ok"

    def frame(self, r, step=5):
        self.t += timedelta(minutes=step)
        stability.track(self.st, r, self.t)
        return live.update(self.st, r, self.t, self.t, iso(self.t), send=self.send)


class NoEditTests(unittest.TestCase):
    """הבקשה: לא לערוך את ההודעה הקיימת. כל עדכון = הודעה חדשה בתשובה להתראה"""

    def test_updates_never_edit(self):
        rp = Replay(res(mid=40))
        with mock.patch.object(telegram, "edit_message") as edit:
            for mid in (38, 15, 12):
                rp.frame(res(mid=mid))
            edit.assert_not_called()
        self.assertTrue(rp.sent)
        self.assertTrue(all(reply_to == 11 for reply_to, _ in rp.sent))

    def test_send_update_replies_and_keeps_alert_id(self):
        class R:
            status_code = 200

            def json(self):
                return {"result": {"message_id": 99}}
        telegram.LAST.clear()
        telegram.LAST.update(id=11, kind="photo")
        with mock.patch.object(telegram.requests, "post", return_value=R()) as post:
            self.assertEqual(telegram.send_update(11, "x"), "ok")
        self.assertEqual(post.call_args.kwargs["json"]["reply_parameters"],
                         {"message_id": 11, "allow_sending_without_reply": True})
        self.assertEqual(telegram.LAST, {"id": 11, "kind": "photo"})

    def test_update_text_format(self):
        now = datetime(2026, 12, 4, 7, 5, tzinfo=TZ)
        msg = messages.update_message("update", now, now, now + timedelta(minutes=25), now + timedelta(minutes=40))
        self.assertIn("עדכון: הגשם צפוי בעוד ~25 דק'</b> (שעת הגעה משוערת: 07:30)", msg)
        self.assertIn("מוקדם ב-15 דק' ממה שנאמר קודם (07:45)", msg)


class UpdatePolicyTests(unittest.TestCase):

    def test_small_changes_send_nothing(self):
        # גל 27 (07:55): זמן ההגעה זז ב-2-5 דקות בכל פריים. שום הודעה
        rp = Replay(res(mid=30))
        for mid in (27, 23, 19, 14):       # הזמן בשעון כמעט לא זז
            rp.frame(res(mid=mid))
        self.assertEqual(rp.sent, [])

    def test_one_frame_jump_is_not_sent(self):
        rp = Replay(res(mid=30))
        self.assertEqual(rp.frame(res(mid=55)), "pending")      # קפיצה של פריים אחד
        self.assertIsNone(rp.frame(res(mid=22)))                 # חזר למקום
        self.assertEqual(rp.sent, [])

    def test_confirmed_later_is_sent_once(self):
        rp = Replay(res(mid=30))
        rp.frame(res(mid=50))
        self.assertEqual(rp.frame(res(mid=45)), "update")
        self.assertIsNone(rp.frame(res(mid=40)))
        self.assertEqual(len(rp.sent), 1)
        self.assertIn("מאוחר ב-", rp.sent[0][1])

    def test_urgent_earlier_is_immediate(self):
        # הגשם מקדים ומגיע בתוך 15 דקות: לא מחכים לפריים מאשר
        rp = Replay(res(mid=40))
        self.assertEqual(rp.frame(res(stage="imminent", mid=10)), "urgent")
        self.assertIn("הגשם מקדים", rp.sent[0][1])
        self.assertIn("☂️", rp.sent[0][1])

    def test_rate_limit_ten_minutes(self):
        rp = Replay(res(mid=60))
        rp.frame(res(mid=85))
        self.assertEqual(rp.frame(res(mid=80)), "update")          # 06:13 -> 06:58
        rp.frame(res(mid=40))                                      # פריים 1 של שינוי חדש
        self.assertEqual(rp.frame(res(mid=35), step=2), "wait")    # מאושר, אבל רק 7 דק' מהעדכון
        self.assertEqual(rp.frame(res(mid=32), step=3), "update")
        self.assertEqual(len(rp.sent), 2)

    def test_threshold_is_quarter_of_remaining(self):
        # הגשם בעוד 80 דק': שינוי של 12 דק' קטן מרבע (20) -> לא שולחים
        rp = Replay(res(mid=80))
        rp.frame(res(mid=87))
        rp.frame(res(mid=82))
        self.assertEqual(rp.sent, [])


class Wave26UnclearTests(unittest.TestCase):
    """גל 26, 05:48-07:37: החזית עמדה 5-8 ק"מ מהבית, זמן ההגעה קפץ 44/49/10/49/22/47/14/49/80/53 דק',
    ונשלחו 10 הודעות עם צלצול. הגשם התחיל 07:30"""

    JUMPS = (49, 10, 49, 22, 47, 14, 49, 80, 53)

    def test_jumping_eta_gives_one_unclear_message(self):
        rp = Replay(res(mid=44))
        acts = [rp.frame(res(mid=m), step=10) for m in self.JUMPS]
        sent = [a for a in acts if a not in (None, "pending", "wait")]
        self.assertLessEqual(len(sent), 3, acts)
        self.assertIn("unclear", sent)
        self.assertTrue(any("זמן ההגעה לא ברור" in x for _, x in rp.sent))

    def test_close_rain_breaks_the_silence(self):
        rp = Replay(res(mid=44))
        for m in (49, 10, 49):
            rp.frame(res(mid=m), step=10)
        self.assertTrue(rp.st["live"]["unclear"])
        self.assertEqual(rp.frame(res(mid=47, house=22.0), step=10), "close")
        self.assertIn("עלול להתחיל בכל רגע", rp.sent[-1][1])

    def test_settled_time_is_announced(self):
        rp = Replay(res(mid=44))
        for m in (49, 10, 49):
            rp.frame(res(mid=m), step=10)
        acts = [rp.frame(res(mid=m), step=5) for m in (30, 25, 20, 15)]
        self.assertIn("settled", acts)
        self.assertIn("זמן ההגעה התבהר", rp.sent[-1][1])

    def test_alert_message_shows_range_when_unclear(self):
        st = {}
        for k, m in enumerate((44, 10, 49)):
            r = res(mid=m)
            stability.track(st, r, T + timedelta(minutes=10 * k))
        msg = messages.build_message(r, T + timedelta(minutes=20), T + timedelta(minutes=20))
        self.assertIn("זמן ההגעה לא ברור", msg)
        self.assertNotIn("בעוד ~", msg)


class Wave26OverdueTests(unittest.TestCase):
    """גל 26: נאמר 06:25 והמעקב נגמר ב-06:45. הגשם הגיע 07:27 בלי שום עדכון (ב-3.5 בהרצה הראשונה על הלוגים)"""

    def test_overdue_later_sent_without_waiting(self):
        rp = Replay(res(stage="imminent", mid=10))       # 05:48: "05:58"
        rp.frame(res(stage="imminent", mid=5))            # 05:53: עדיין 05:58
        rp.frame(res(stage="imminent", mid=3))            # 05:58: 06:01 (שינוי קטן)
        a = rp.frame(res(stage="imminent", mid=12))       # 06:03: הזמן שנאמר עבר, עכשיו 06:15
        self.assertEqual(a, "urgent")
        self.assertIn("מאוחר ב-17 דק'", rp.sent[-1][1])

    def test_no_later_update_when_drizzle_at_the_door(self):
        # 07:27: החיזוי קפץ ל-80 דק' כשהגשם היה 3 דקות מאיתנו (13-16 dBZ עד 4 ק"מ)
        rp = Replay(res(stage="imminent", mid=10))
        rp.frame(res(stage="imminent", mid=5))
        rp.frame(res(stage="imminent", mid=3))
        self.assertIsNone(rp.frame(res(mid=20, house=16.0)))
        self.assertIsNone(rp.frame(res(mid=20, house=16.0)))
        self.assertEqual(rp.sent, [])

    def test_only_one_unclear_message_per_alert(self):
        rp = Replay(res(mid=44))
        for m in (49, 10, 49, 25, 20, 15, 60, 10, 55):
            rp.frame(res(mid=m), step=10)
        self.assertEqual(sum("זמן ההגעה לא ברור" in x for _, x in rp.sent), 1)


class Wave22ResumeTests(unittest.TestCase):
    """ההתראה של 23:48 בוטלה ב-23:57 והמעקב נגמר. התא של 00:48 (גל 22) נחסם בהשתקה"""

    def test_resume_after_tracking_ended(self):
        t0 = datetime(2026, 12, 3, 23, 48, tzinfo=TZ)
        st = {"last_alert": iso(t0), "cancelled_alert": iso(t0 + timedelta(minutes=9))}
        t = datetime(2026, 12, 4, 0, 48, tzinfo=TZ)
        self.assertTrue(live.resume(st, t, "cooldown"))
        st["last_alert"] = iso(t0 + timedelta(minutes=20))       # כבר נשלחה התראה אחרי הביטול
        self.assertFalse(live.resume(st, t, "cooldown"))

    def test_heavier_allowed_again_after_rain_arrived(self):
        st = {}
        r = res(stage="now", sent_why="escalation")
        st["heavier_sent"] = True
        alerts.update_state(st, r, T, T, True)
        self.assertNotIn("heavier_sent", st)


class Wave25CloseRainTests(unittest.TestCase):
    """גל 25, 03:57: "תא גשם בעוד ~19 דק'" כשהמכ"ם הראה 27 dBZ עד 4 ק"מ. גל 26: 20-24 dBZ ב-3-4 ק"מ"""

    def test_twenty_dbz_within_4km_is_close(self):
        self.assertTrue(messages.close_rain(res(house=20.0)))
        self.assertFalse(messages.close_rain(res(house=18.0)))
        msg = messages.build_message(res(mid=19, house=21.0), T, T)
        self.assertIn("עלול להתחיל בכל רגע", msg)


class DrizzleTests(unittest.TestCase):
    """גלים 23, 24, 27: "גל חדש" 9-18 דקות אחרי "יורד גשם" כשעוד טפטף (15-20 dBZ ליד הבית)"""

    def state(self, house_prev):
        t0 = T - timedelta(minutes=25)
        return {"last_alert": iso(t0), "last_stage": "now", "last_now_alert": iso(t0), "last_now_seen": iso(t0),
                "last_now_radar": iso(t0), "last_rain_seen": iso(T), "last_alert_peak": 30.0,
                "last_house_dbz": house_prev}

    def test_heavier_soon_once_while_drizzling(self):
        st = self.state(17.0)
        self.assertEqual(alerts.send_decision(st, "early", T, iso(T), 40.0, 16.0), (True, "heavier_soon"))
        alerts.update_state(st, res(mid=20, house=16.0, sent_why="heavier_soon"), T, T, True)
        t2 = T + timedelta(minutes=10)
        st["last_stage"] = "now"          # נניח שבינתיים הגיע עוד "יורד גשם" באותו גל
        st["last_now_seen"] = iso(T - timedelta(minutes=25))
        self.assertEqual(alerts.send_decision(st, "early", t2, iso(t2), 40.0, 16.0), (False, "drizzle"))

    def test_heavier_message_wording(self):
        msg = messages.build_message(res(mid=20), T, T, None, "heavier_soon")
        self.assertIn("עכשיו מטפטף, וגשם חזק יותר בדרך", msg.splitlines()[0])
        self.assertIn("הגשם החזק יותר מגיע", msg)

    def test_dry_house_is_still_a_new_wave(self):
        st = self.state(5.0)
        self.assertEqual(alerts.send_decision(st, "early", T, iso(T), 40.0, 3.0), (True, "new_wave"))

    def test_user_dry_report_wins(self):
        st = self.state(17.0)
        st["learn"] = {"user": [{"kind": "dry", "t": iso(T - timedelta(minutes=5))}]}
        self.assertEqual(alerts.send_decision(st, "early", T, iso(T), 40.0, 16.0), (True, "new_wave"))


class SpeedOutlierTests(unittest.TestCase):
    """גל 24: פריים אחד עם 65 קמ"ש כשהפריימים סביבו היו 30-40, וזמן ההגעה התקצר"""

    def test_outlier_speed_keeps_normal_eta(self):
        st = {}
        for k, sp in enumerate((32.0, 36.0)):
            stability.track(st, res(mid=30, speed=sp), T + timedelta(minutes=5 * k))
        r = res(mid=16, eta=(10, 22), speed=65.0)
        stability.track(st, r, T + timedelta(minutes=10))
        self.assertEqual(r["speed_outlier"], [65, 34])
        self.assertAlmostEqual(r["eta_mid"], round(16 * 65 / 34), delta=1)
        self.assertEqual(r["stage"], "early")

    def test_normal_speed_untouched(self):
        st = {}
        for k, sp in enumerate((32.0, 36.0, 40.0)):
            r = res(mid=30, speed=sp)
            stability.track(st, r, T + timedelta(minutes=5 * k))
        self.assertNotIn("speed_outlier", r)
        self.assertEqual(r["eta_mid"], 30)

    def test_new_speed_accepted_after_three_frames(self):
        st = {}
        for k, sp in enumerate((30.0, 30.0, 60.0, 60.0, 60.0)):
            r = res(mid=20, speed=sp)
            stability.track(st, r, T + timedelta(minutes=5 * k))
        self.assertNotIn("speed_outlier", r)


class LearningTests(unittest.TestCase):

    def wet_at(self, km):
        raw = np.zeros(XX.shape, dtype=float)
        raw[(np.abs(np.hypot(XX, YY) - km) < 0.6)] = 30.0
        return raw

    def test_l2_onset_within_4km(self):
        # 00:55, 04:00, 07:30: הגשם עבר 3-4 ק"מ מהבית ולא נרשם כהתחלה
        st = {}
        dry = np.zeros(XX.shape)
        learn.observe(st, dry, T)
        # 3.6: 4 ק"מ בלי גשם מעל הבית = התחלה זמנית, שנרשמת אחרי 20 דקות (אם לא דיווחת "יבש")
        self.assertIsNone(learn.observe(st, self.wet_at(3.5), T + timedelta(minutes=40)))
        ev = learn.observe(st, self.wet_at(3.5), T + timedelta(minutes=60))
        self.assertIsNotNone(ev)
        self.assertEqual(ev["by"], "radar4")
        st = {}
        learn.observe(st, dry, T)
        self.assertIsNone(learn.observe(st, self.wet_at(6.0), T + timedelta(minutes=40)))

    def samples(self, lead, obs, n, t0):
        return [{"m": iso(t0 + timedelta(minutes=k)), "src": "system", "obs": obs, "pred": lead, "raw": lead,
                 "err": obs - lead, "inside": True} for k in range(n)]

    def test_l3_scale_per_lead_bucket(self):
        lr = {"samples": self.samples(15, 15, 12, T) + self.samples(60, 78, 12, T), "params": {}, "verify": []}
        learn._refit(lr, update_spread=False)
        p = learn.params({"learn": lr})["system"]
        self.assertGreater(p["b"]["l"], p["b"]["s"])
        self.assertGreater(learn.scale_for(p, 60), learn.scale_for(p, 15))
        r = res(mid=60)
        learn.apply(r, {"learn": lr})
        self.assertEqual(r["learn_scale"], round(p["b"]["l"], 3))

    def test_l4_spread_needs_two_waves(self):
        bad = [dict(s, inside=False) for s in self.samples(30, 50, 8, T)]
        lr = {"samples": bad, "params": {"system": {"spread": 1.3}}, "verify": []}
        learn._refit(lr, onset=T)
        self.assertEqual(lr["params"]["system"]["spread"], 1.3)            # גל אחד: רק "הצבעה"
        learn._refit(lr, onset=T + timedelta(minutes=20))
        self.assertEqual(lr["params"]["system"]["spread"], 1.3)            # אותו גל (20 דק')
        learn._refit(lr, onset=T + timedelta(minutes=90))
        self.assertAlmostEqual(lr["params"]["system"]["spread"], 1.3 * 1.15, places=3)

    def test_l5_unclear_frames_skip_spread(self):
        ss = [dict(s, unc=True) for s in self.samples(30, 30, 8, T)]
        self.assertEqual(learn._recent_samples(ss), [])
        st = {}
        learn.record(st, res(mid=30, unclear=(T, T + timedelta(minutes=40))), T, False)
        self.assertTrue(st["learn"]["pending"][-1]["unc"])

    def test_l1_scorecard_hit(self):
        # התראה 06:00 "07:00", עדכון 06:40 "07:25", הגשם 07:30
        st = {}
        t0 = T.replace(hour=6, minute=0)
        learn.wave_note(st, "alert", t0, t0 + timedelta(minutes=60))
        learn.wave_note(st, "update", t0 + timedelta(minutes=40), t0 + timedelta(minutes=85))
        learn.user_report(st, "rain", t0 + timedelta(minutes=90), [t0])
        c = st["learn"]["cards"][-1]
        self.assertEqual((c["res"], c["lead"], c["first_err"], c["last_err"], c["msgs"]), ("hit", 90, 30, 5, 2))
        lines = learn.summary_lines(st)
        self.assertTrue(any("גל 07:30" in x and "התראה 90 דק' לפני" in x and "2 הודעות" in x for x in lines))

    def test_l1_scorecard_false_after_window(self):
        st = {}
        learn.wave_note(st, "alert", T, T + timedelta(minutes=30))
        learn.wave_note(st, "cancel", T + timedelta(minutes=15))
        learn.observe(st, np.zeros(XX.shape), T + timedelta(minutes=160))
        c = st["learn"]["cards"][-1]
        self.assertEqual((c["res"], c["cancel"], c["msgs"]), ("false", True, 2))

    def test_cards_are_backed_up(self):
        st = {}
        learn.wave_note(st, "alert", T, T + timedelta(minutes=30))
        learn.user_report(st, "rain", T + timedelta(minutes=30), [T])
        self.assertTrue(learn.public(st)["cards"])


class GoodWavesUnchangedTests(unittest.TestCase):
    """גלים 9, 11, 19, 20 (3.12) הצליחו: התראה אחת עם זמן נכון, בלי עדכונים. 3.5 לא מוסיף להם הודעות"""

    def test_steady_approach_no_updates(self):
        rp = Replay(res(stage="imminent", mid=14))
        for mid in (10, 5):
            rp.frame(res(stage="imminent", mid=mid))
        self.assertEqual(rp.sent, [])

    def test_regular_alert_unchanged(self):
        msg = messages.build_message(res(stage="imminent", mid=8, eta=(4, 12)), T, T)
        self.assertIn("גשם בעוד דקות ספורות (~8 דק')", msg.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
