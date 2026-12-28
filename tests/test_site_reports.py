"""5.6: דיווח "ירד גשם" מהאתר האישי (site_reports.py, reports.timed_report): עכשיו, לפני כמה דקות או בשעה מסוימת.
נבדק מול אותו דיווח בטלגרם, מול המדד הרשמי, ומול ביטול. בלי רשת"""
import copy
import os
import random
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, cards, config, learn, live, main, mirror, private_store, scorecard, site_reports, storage, wave  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402

T = datetime(2026, 12, 28, 18, 0, 0, tzinfo=TZ)
R2 = XX ** 2 + YY ** 2
AGE = 8        # תמונת מכ"ם מגיעה בערך 8 דקות אחרי שנמדדה


def m(n):
    return timedelta(minutes=n)


def doc(t, at, mode="ago", **kw):
    """מסמך כמו שהדף יוצר. השעות ב-UTC, כמו שהן חוזרות מהמסד"""
    return {"kind": "rain", "t": t.astimezone(timezone.utc), "at": at.astimezone(timezone.utc), "mode": mode, "about": False,
            "done": False, **kw}


def undo(of, at):
    return {"kind": "undo", "of": of, "at": at.astimezone(timezone.utc), "done": False}


class Bot:
    """הבוט, תמונה כל 5 דקות: מה שהמכ"ם רואה (wet: זמן -> איפה יורד: "house", "near" = 3-4 ק"מ מהבית, או None),
    חיזויים, התראות ודיווחים"""

    def __init__(self, wet=lambda t: None, preds=None, alert=None, start=T - m(120)):
        self.state = {"learn": {"last_frame": (start - m(5)).isoformat(timespec="seconds")}, "alerts": []}
        self.wet, self.preds, self.alert, self.t = wet, preds or {}, alert or {}, start
        self.n = 0

    def times(self):
        return [storage.parse_ts(a["t"]) for a in self.state["alerts"]]

    def to(self, end):
        """כל התמונות שהגיעו לבוט עד end"""
        while self.t + m(AGE) <= end:
            t, now = self.t, self.t + m(AGE)
            raw, where = np.zeros(XX.shape, np.float32), self.wet(t)
            if where:
                raw[(R2 <= 16) & (R2 > (9 if where == "near" else -1))] = 30.0
            wave.track(self.state, t, "ims", learn.point_wet(raw), 30.0 if where else 0.0)
            sent = t in self.alert
            if sent:
                self.state["alerts"].append({"t": now.isoformat(timespec="seconds"), "stage": "early"})
                learn.wave_note(self.state, "alert", now, t + m(self.preds[t]))
            learn.observe(self.state, raw, t, self.times())
            if t in self.preds:
                p = self.preds[t]
                learn.record(self.state, {"stage": "early", "src": "system", "eta": (max(0, p - 8), p + 8), "eta_mid": p,
                                          "eta_method": "blend", "eta_blend": float(p)}, t, sent)
            self.t += m(5)
        return self

    def site(self, now, *docs):
        out = site_reports.poll(self.state, now, self.times(), [(d.pop("id", f"d{self.n + k}"), d) for k, d in enumerate(docs)])
        self.n += len(docs)
        return out

    @property
    def lr(self):
        return self.state["learn"]

    def onsets(self):
        return [(e["onset"][11:16], e.get("by")) for e in self.lr["events"]]


def rain(a, b, where="house"):
    return lambda t: where if a <= t < b else None


def ahead(onset, first=60, last=10):
    """חיזויים נכונים: בכל תמונה, כמה דקות נשארו עד onset"""
    left = {T - m(k): round((onset - T).total_seconds() / 60) + k for k in range(-60, 121, 5)}
    return {t: k for t, k in left.items() if last <= k <= first}


def strip(lr):
    """מצב הלמידה בלי מה שרק מתאר את מקור הדיווח"""
    lr = copy.deepcopy(lr)
    for u in lr["user"]:
        for k in ("src", "id", "at", "how"):
            u.pop(k, None)
    return lr


class SameAsTelegramTests(unittest.TestCase):
    """דיווח על עכשיו מהאתר = "גשם" בטלגרם: בלמידה, ובכל מה שההתראות בודקות"""

    def pair(self, wet, report, preds=None, alert=None):
        a, b = Bot(wet, preds, alert).to(report), Bot(wet, preds, alert).to(report)
        told = learn.user_report(a.state, "rain", report, a.times())
        self.assertEqual(b.site(report + m(3), doc(report, report, "now")), [told])
        return a, b, told

    def test_before_the_radar(self):
        a, b, what = self.pair(rain(T + m(5), T + m(40)), T, ahead(T), {T - m(40): 1})
        self.assertEqual(what, "onset")
        self.assertEqual(strip(a.lr), strip(b.lr))
        self.assertTrue(all(s.get("rep") for s in b.lr["samples"]) and len(b.lr["samples"]) > 5)
        for x in (a, b):
            x.to(T + m(60))
        self.assertEqual(strip(a.lr), strip(b.lr))
        self.assertEqual(b.onsets(), [("18:00", "user")])

    def test_after_the_radar_only_the_lag(self):
        a, b, what = self.pair(rain(T - m(20), T + m(40)), T, ahead(T - m(20)))
        self.assertEqual(what, "radar_already")
        self.assertEqual(strip(a.lr), strip(b.lr))
        self.assertGreater(b.lr["user"][-1]["radar_lag"], 15)

    def test_second_rain_after_a_short_break(self):
        a, b, what = self.pair(rain(T - m(35), T - m(20)), T)          # המכ"ם ראה גשם קצר שנגמר, ועכשיו יורד שוב
        self.assertEqual(what, "onset")
        self.assertEqual(strip(a.lr), strip(b.lr))
        a, b = Bot().to(T), Bot().to(T)
        for x in (a, b):
            learn.user_report(x.state, "rain", T - m(25))
        learn.user_report(a.state, "rain", T, a.times())
        self.assertEqual(b.site(T + m(3), doc(T, T, "now")), ["onset"])
        self.assertEqual(strip(a.lr), strip(b.lr))

    def test_alert_decisions_see_the_same(self):
        a, b, _ = self.pair(rain(T + m(5), T + m(40)), T, ahead(T), {T - m(40): 1})
        for now in (T + m(3), T + m(30), T + m(61), T + m(200), T + m(500)):
            for s in (a.state, b.state):
                s["live"] = {"t": (T - m(32)).isoformat()}
            self.assertEqual(*[alerts.user_rain_recent(s, now) for s in (a.state, b.state)])
            self.assertEqual(*[alerts.dry_spell(s, now) for s in (a.state, b.state)])
            self.assertEqual(*[live._user_rain_since(s, T - m(32)) for s in (a.state, b.state)])
        self.assertTrue(alerts.user_rain_recent(b.state, T + m(3)))

    def test_nothing_happens_without_reports(self):
        s = {"learn": {"user": []}}
        self.assertEqual(site_reports.poll(s, T), [])
        self.assertEqual(s, {"learn": {"user": []}})


class PastTimeTests(unittest.TestCase):
    """דיווח על שעה שעברה נספר כאילו נשלח אז"""

    def test_rain_the_radar_did_not_see(self):
        b = Bot(preds={**ahead(T), T + m(5): 20}, alert={T - m(40): 1, T + m(5): 1}).to(T + m(40))
        self.assertEqual(b.site(T + m(40), doc(T, T + m(39))), ["onset"])
        self.assertEqual(b.onsets(), [("18:00", "user")])
        self.assertEqual(b.lr["events"][0]["alert_lead"], 32)       # ההתראה שיצאה אחרי שכבר ירד לא נספרת כהתראה מראש
        self.assertEqual(b.lr["misses"], 0)
        self.assertTrue(b.lr["samples"] and all(s["rep"] and abs(s["err"]) < 1 for s in b.lr["samples"]))
        self.assertIsNone(wave.current(b.state))                    # לפני 40 דקות: לא יודעים אם עוד יורד

    def test_a_few_minutes_ago_opens_the_wave_at_that_time(self):
        b = Bot().to(T)
        b.site(T + m(6), doc(T, T + m(5)))
        self.assertEqual(wave.current(b.state)["start"], T.isoformat(timespec="seconds"))

    def test_exact_time_corrects_the_radar(self):
        wet, preds = rain(T, T + m(40)), ahead(T - m(8))
        b = Bot(wet, preds, {min(preds): 1}).to(T + m(30))
        self.assertEqual([by for _, by in b.onsets()], ["radar"])
        n, before = len(b.lr["samples"]), [s["obs"] for s in b.lr["samples"]]
        self.assertTrue(n > 5 and not any(s.get("rep") for s in b.lr["samples"]))
        self.assertEqual(b.site(T + m(30), doc(T - m(8), T + m(29), "hour")), ["radar_already"])
        self.assertEqual(b.onsets(), [("17:52", "user")])           # אותו גשם, בשעה הנכונה. לא גשם נוסף
        self.assertEqual(len(b.lr["samples"]), n)
        self.assertTrue(all(s["rep"] and s["err"] == 0 and s["inside"] for s in b.lr["samples"]))
        self.assertTrue(all(x - s["obs"] > 5 for x, s in zip(before, b.lr["samples"])))
        self.assertEqual(b.lr["last_event"]["onset"][11:16], "17:52")
        self.assertEqual(b.lr["last_event"]["err_med"], 0)
        b.to(T + m(90))
        self.assertEqual(b.onsets(), [("17:52", "user")])

    def test_later_than_the_radar_by_up_to_a_quarter_hour(self):
        b = Bot(rain(T, T + m(60)), ahead(T)).to(T + m(50))
        on = storage.parse_ts(b.lr["events"][0]["onset"])
        b.site(T + m(50), doc(on + m(26), T + m(49), "hour"))
        self.assertEqual(b.lr["events"][0]["onset"], (on + m(15)).isoformat(timespec="minutes"))      # כמו במדד הרשמי
        self.assertEqual(b.lr["user"][0]["radar_lag"], 26)

    def test_alert_that_left_after_the_rain_began_is_a_miss(self):
        b = Bot(rain(T, T + m(40)), {T - m(5): 5}, {T - m(5): 1}).to(T + m(30))
        self.assertEqual((b.lr["misses"], b.lr["events"][0]["alert_lead"] is None), (1, True))        # ההתראה יצאה ב-18:03
        b.site(T + m(30), doc(T + m(6), T + m(29)))
        self.assertEqual((b.lr["misses"], b.lr["events"][0]["alert_lead"]), (0, 3))
        self.assertEqual([(c["res"], c.get("lead")) for c in b.lr["cards"]], [("hit", 3)])

    def test_middle_of_rain_the_radar_saw_is_not_new_rain(self):
        b = Bot(rain(T - m(60), T + m(5))).to(T + m(30))
        n, misses = len(b.lr["events"]), b.lr["misses"]
        self.assertEqual(b.site(T + m(30), doc(T, T + m(29))), ["radar_already"])
        self.assertEqual((len(b.lr["events"]), b.lr["misses"]), (n, misses))

    def test_old_report_changes_only_the_score_and_the_memory(self):
        b = Bot(preds=ahead(T)).to(T + m(180))
        before = strip(b.lr)
        self.assertEqual(b.site(T + m(180), doc(T, T + m(179), "hour")), ["saved"])
        after = strip(b.lr)
        self.assertEqual(after.pop("user"), [{"t": T.isoformat(timespec="seconds"), "kind": "rain", "evaluated": True}])
        before.pop("user")
        self.assertEqual(after, before)

    def test_newer_rain_is_not_disturbed(self):
        b = Bot(rain(T, T + m(20))).to(T + m(40))
        last = dict(b.lr["last_event"])
        self.assertEqual(b.site(T + m(40), doc(T - m(70), T + m(39))), ["saved"])
        self.assertEqual(b.lr["last_event"], last)
        self.assertEqual(len(b.lr["events"]), 1)
        # גם לא התחלה זמנית (גשם 4 ק"מ מהבית) ששייכת לגשם של עכשיו
        b = Bot(rain(T, T + m(20), "near")).to(T + m(15))
        self.assertIn("tent", b.lr)
        self.assertEqual(b.site(T + m(15), doc(T - m(70), T + m(14))), ["saved"])
        self.assertIn("tent", b.lr)

    def test_false_alarm_that_was_rain(self):
        b = Bot(preds=ahead(T, 40, 40), alert={T - m(40): 1}).to(T + m(100))
        self.assertEqual(b.lr["false_alarms"], 1)
        self.assertEqual(b.site(T + m(100), doc(T, T + m(99), "hour")), ["onset"])
        self.assertEqual((b.lr["false_alarms"], b.lr["misses"], b.lr["events"][0]["alert_lead"]), (0, 0, 32))
        self.assertEqual([c["res"] for c in b.lr["cards"]], ["hit"])

    def test_list_stays_in_time_order(self):
        b = Bot().to(T)
        learn.user_report(b.state, "rain", T - m(200))
        learn.user_report(b.state, "dry", T - m(100))
        b.site(T, doc(T - m(150), T))
        ts = [u["t"] for u in b.lr["user"]]
        self.assertEqual(ts, sorted(ts))
        self.assertTrue(alerts._user_dry_since(b.state, T - m(160)))       # "יבש" אחרון, אף שהדיווח מהאתר נשלח אחריו

    def test_now_that_was_read_late_is_a_past_time(self):
        b = Bot(rain(T + m(5), T + m(20))).to(T + m(45))              # המסד לא ענה 45 דקות, והגשם כבר נרשם ונגמר
        self.assertEqual(b.site(T + m(45), doc(T, T, "now")), ["radar_already"])
        self.assertEqual(b.onsets(), [("18:00", "user")])

    def test_phone_clock_ahead_and_very_old(self):
        b = Bot().to(T)
        b.site(T, doc(T + m(1), T, "now"))
        self.assertEqual(b.lr["user"][0]["t"], T.isoformat(timespec="seconds"))
        self.assertEqual(b.site(T, doc(T - timedelta(hours=50), T)), ["late"])
        self.assertEqual(len(b.lr["user"]), 1)


class OfficialScoreTests(unittest.TestCase):
    """המדד הרשמי והזיכרון נבנים מהרשימה הזאת. דיווח על שעה שעברה נותן בדיוק מה שהיה נותן דיווח בזמן אמת"""

    def score(self, reports, wet):
        rows = [{"t": (T + m(k + AGE)).isoformat(), "radar": (T + m(k)).isoformat(), "stage": None,
                 "ims_cmp": {"ims": {"ft": int((T + m(k)).timestamp()), "at": wet(T + m(k)) is not None}}} for k in range(-240, 240, 5)]
        return [(c["t"], c["by"], c["lead"]) for c in scorecard.score(rows, reports, T - m(235))["cards"]]

    def test_same_as_on_time(self):
        for wet in (rain(T, T + m(40)), rain(T + m(120), T + m(130))):
            for t in (T - m(10), T + m(5), T + m(28), T + m(90)):
                on_time, late = Bot(wet).to(t), Bot(wet).to(t + m(150))
                learn.user_report(on_time.state, "rain", t)
                late.site(t + m(150), doc(t, t + m(149), "hour"))
                self.assertEqual(self.score(on_time.lr["user"], wet), self.score(late.lr["user"], wet))


class Close(unittest.TestCase):
    def close(self, a, b):
        """זהה, חוץ משבר דקה: שעת אירוע נשמרת בדיוק של דקה"""
        if isinstance(a, dict):
            self.assertEqual(set(a), set(b))
            for k in a:
                self.close(a[k], b[k])
        elif isinstance(a, list):
            self.assertEqual(len(a), len(b), (a, b))
            for x, y in zip(a, b):
                self.close(x, y)
        elif isinstance(a, float):
            self.assertAlmostEqual(a, b, delta=0.6)
        else:
            self.assertEqual(a, b)


class SecondReportTests(Close):
    def test_earlier_than_the_family(self):
        b = Bot(preds=ahead(T)).to(T + m(10))
        learn.user_report(b.state, "rain", T + m(10))
        b.lr["user"][0]["src"] = b.lr["events"][0]["by"] = "family"
        n = len(b.lr["samples"])
        self.assertEqual(b.site(T + m(14), doc(T, T + m(13))), ["onset"])
        self.assertEqual(b.onsets(), [("18:00", "user")])
        self.assertEqual([(u.get("src"), u.get("same_as")) for u in b.lr["user"]], [("site", None), ("family", b.lr["user"][0]["t"])])
        self.assertEqual({s["err"] for s in b.lr["samples"][:n]}, {0.0})
        self.assertEqual(b.site(T + m(15), doc(T - m(4), T + m(15))), ["onset"])
        self.assertEqual(b.state["_answers"], {"d0": "continued", "d1": "onset"})       # הראשון כבר לא ההתחלה
        self.assertEqual(b.site(T + m(16), undo("d1", T + m(16))), ["undone"])
        self.assertEqual(b.state["_answers"], {"d0": "onset", "d1": "undone", "d2": "undone"})
        # ביטול: השעה של המשפחה חוזרת
        self.assertEqual(b.site(T + m(20), undo("d0", T + m(20))), ["undone"])
        self.assertEqual(b.onsets(), [("18:10", "family")])
        self.assertNotIn("same_as", b.lr["user"][1])
        self.assertEqual({s["err"] for s in b.lr["samples"]}, {10.0})

    def test_cancel_in_any_order(self):
        """כמה דיווחים על אותו גשם, וביטול של כולם בסדר אקראי: הלמידה חוזרת למה שהמכ"ם לבדו קבע"""
        rnd = random.Random(7)
        for wet, choice in ((rain(T, T + m(40)), (-28, -20, -12, -5, 0, 3, 11, 16, 24)), (lambda t: None, (-12, -8, -5, 0, 3, 11, 16))):
            for _ in range(60):
                b = Bot(wet, ahead(T - m(9), 60, 30), {T - m(45): 1}).to(T + m(45))
                before = strip(b.lr)
                now, ids = T + m(45), []
                for k in rnd.sample(choice, rnd.randint(1, 5)):
                    b.site(now, doc(T + m(k), now, rnd.choice(("ago", "hour")), id=f"x{k}"))
                    ids.append(f"x{k}")
                self.assertEqual(len(b.lr["events"]), 1, ids)
                first = min(int(x[1:]) for x in ids)
                on = storage.parse_ts(b.lr["events"][0]["onset"])
                radar = storage.parse_ts(before["events"][0]["onset"]) if before["events"] else None
                self.assertEqual(on, min(T + m(first), radar + m(15)) if radar else T + m(first), ids)
                rnd.shuffle(ids)
                for k, x in enumerate(ids):
                    b.site(now, undo(x, now))
                    left = [int(y[1:]) for y in ids[k + 1:]]
                    if left:
                        want = min(T + m(min(left)), radar + m(15)) if radar else T + m(min(left))
                        self.assertEqual([storage.parse_ts(e["onset"]) for e in b.lr["events"]], [want], (ids, k))
                after = strip(b.lr)
                self.assertTrue(all(u["undone"] for u in after["user"]))
                keys = ("events", "misses", "samples", "false_alarms", "cards") if radar else ("events", "misses")
                for s in after["samples"]:
                    self.assertFalse(s.pop("rep", False))
                for k in keys:
                    self.close(after.get(k) or [], before.get(k) or [])

    def test_later_is_the_same_rain(self):
        b = Bot().to(T)
        b.site(T, doc(T, T, "now"))
        self.assertEqual(b.site(T + m(20), doc(T + m(10), T + m(20))), ["continued"])
        self.assertEqual(b.onsets(), [("18:00", "user")])
        self.assertEqual(b.lr["misses"], 1)


class UndoTests(Close):
    def undone(self, wet, t, mode):
        """מצב הלמידה לפני דיווח ואחרי שבוטל, וגם מה שהיה באמצע"""
        b = Bot(wet, ahead(T - m(8), 60, 25), {T - m(45): 1}).to(T + m(25))
        before = strip(b.lr)
        b.site(T + m(25), doc(t, T + m(24), mode))
        mid = strip(b.lr)
        self.assertEqual(b.site(T + m(30), undo("d0", T + m(29))), ["undone"])
        after = strip(b.lr)
        self.assertEqual([u.get("undone") for u in after["user"]], [True])
        self.assertFalse(alerts.user_rain_recent(b.state, T + m(30)))
        for x in (before, mid, after):
            x.pop("user", None)
        return before, mid, after

    def test_corrected_time_goes_back(self):
        before, mid, after = self.undone(rain(T, T + m(40)), T - m(8), "hour")
        self.assertNotEqual(mid["events"], before["events"])
        self.assertGreater(len(before["samples"]), 5)
        self.assertTrue(after["events"][0].get("was") is None and not any(s.pop("rep") for s in after["samples"]))
        self.close(after, before)

    def test_new_rain_goes_away(self):
        before, mid, after = self.undone(lambda t: None, T, "ago")
        self.assertEqual((len(mid["events"]), len(after["events"])), (1, 0))
        for k in ("misses", "false_alarms", "events", "samples", "last_event"):
            self.assertEqual(after.get(k), before.get(k), k)
        self.assertFalse(after.get("cards"))

    def test_now_during_radar_rain_changed_nothing(self):
        before, mid, after = self.undone(rain(T, T + m(40)), T + m(24), "now")
        self.assertEqual(mid, before)
        self.assertEqual(after, before)

    def test_cancelled_before_the_bot_read_it(self):
        b = Bot().to(T)
        self.assertEqual(b.site(T + m(2), doc(T, T, id="a"), undo("a", T + m(1))), ["undone", "nothing"])
        self.assertEqual(b.lr.get("user"), [])
        self.assertEqual(b.state["_answers"]["a"], "undone")

    def test_telegram_word_cancels_the_last_one_sent(self):
        b = Bot().to(T)
        learn.user_report(b.state, "rain", T - m(100))
        b.site(T, doc(T - m(300), T, "hour"))
        b.state.pop("_answers")
        self.assertEqual(learn.undo_report(b.state, T + m(1)), "undone")
        self.assertEqual([u.get("undone") for u in b.lr["user"]], [True, None])      # של האתר, שנשלח אחרון
        b.site(T + m(5))
        self.assertEqual(b.state["_answers"], {"d0": "undone"})                       # וגם הדף יודע

    def test_cancelled_rain_is_not_in_the_summary(self):
        b = Bot().to(T)
        b.site(T, doc(T, T, "now"))
        self.assertEqual(len(cards.card_lines(b.lr)), 1)
        b.site(T + m(5), undo("d0", T + m(5)))
        self.assertEqual(cards.card_lines(b.lr), [])

    def test_unknown(self):
        self.assertEqual(Bot().to(T).site(T, undo("zz", T)), ["nothing"])


class SafetyTests(unittest.TestCase):
    def test_read_twice_counts_once(self):
        b = Bot().to(T)
        b.site(T, doc(T, T, "now", id="a"))
        saved = copy.deepcopy(b.lr)
        self.assertEqual(b.site(T + m(5), doc(T, T, "now", id="a")), [])
        self.assertEqual(b.lr, saved)
        self.assertEqual(b.state["_answers"], {"a": "onset"})          # התשובה לא הגיעה בפעם הקודמת: נכתבת שוב

    def test_a_bug_leaves_nothing_behind(self):
        b = Bot().to(T)
        before = copy.deepcopy(b.lr)
        with mock.patch.object(learn, "_card_onset", side_effect=ValueError("x")):
            self.assertEqual(b.site(T, doc(T, T, "now")), ["failed"])
        self.assertEqual(b.lr, before)
        self.assertEqual(b.site(T, doc(T, T, "now")), ["onset"])

    def test_answer_only_after_the_state_is_saved(self):
        order, state = [], {"_answers": {"a": "onset"}, "x": 1}
        with mock.patch.object(storage, "save_state", side_effect=lambda s: order.append(("state", dict(s)))), \
                mock.patch.object(mirror, "safe", side_effect=lambda *a: order.append(a)):
            main.save(state)
        self.assertEqual(order, [("state", {"x": 1}), ("answer", {"a": "onset"})])
        with mock.patch.object(storage, "save_state", side_effect=OSError), mock.patch.object(mirror, "safe") as put:
            self.assertRaises(OSError, main.save, {"_answers": {"a": "onset"}})
            put.assert_not_called()

    def test_slow_or_broken_database_does_not_delay_the_bot(self):
        class Slow(private_store.Store):
            def find(self, *a):
                time.sleep(1)
                return [("a", {})]

        class Broken(private_store.Store):
            def find(self, *a):
                raise OSError("x")
        with tempfile.TemporaryDirectory() as d:
            t = time.monotonic()
            self.assertEqual(mirror.Mirror(Slow(project="p", emulator="x"), os.path.join(d, "a")).reports()(0.05), [])
            self.assertLess(time.monotonic() - t, 0.5)
            self.assertEqual(mirror.Mirror(Broken(project="p", emulator="x"), os.path.join(d, "b")).reports()(), [])

    def test_the_run_reads_them_next_to_the_others(self):
        state = Bot().to(T).state
        with mock.patch.object(main.feedback, "poll", return_value=[]), mock.patch.object(main.family, "poll", return_value=["confirm"]), \
                mock.patch.object(mirror, "safe", return_value=lambda: [("a", doc(T, T, "now"))]):
            self.assertEqual(main.read_reports(state, T + m(1)), [("family", "confirm"), ("site", "onset")])
        with mock.patch.object(main.feedback, "poll", return_value=[]), mock.patch.object(main.family, "poll", return_value=[]):
            self.assertEqual(main.read_reports({}, T), [])          # בלי אתר אישי


class StoreTests(unittest.TestCase):
    def test_query(self):
        class Reply:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return [{"document": {"name": "projects/p/databases/(default)/documents/reports/abc",
                                      "fields": {"kind": {"stringValue": "rain"}, "t": {"timestampValue": "2026-12-28T16:00:00Z"}}}},
                        {"readTime": "2026-12-28T16:00:00Z"}]
        s = private_store.Store(project="p", emulator="x")
        with mock.patch.object(s, "call", return_value=Reply()) as call:
            self.assertEqual(s.find("reports", "done", False), [("abc", {"kind": "rain", "t": T.astimezone(timezone.utc)})])
        q = call.call_args.kwargs["json"]["structuredQuery"]
        self.assertEqual((q["from"], q["where"]["fieldFilter"]["value"]), ([{"collectionId": "reports"}], {"booleanValue": False}))


if __name__ == "__main__":
    unittest.main()
