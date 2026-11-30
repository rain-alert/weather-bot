"""בדיקות לדיווחים שלך מטלגרם אחרי 29.11: "גשם" שני הוא אותו גשם, "יבש" באמצע סערה אינו התראת שווא,
ותיקון חד-פעמי של המצב שנשמר באותו ערב. בלי רשת"""
import copy
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import learn  # noqa: E402
from rainbot.config import TZ  # noqa: E402

T = datetime(2026, 11, 29, 17, 43, 51, tzinfo=TZ)

# המצב שנשמר ב-29.11 בערב (status.json), מקוצר לשדות שהתיקון נוגע בהם
SAVED_2911 = {
    "alerts": [{"t": "2026-11-29T18:10:45+02:00", "stage": "now"},
               {"t": "2026-11-29T19:00:39+02:00", "stage": "early", "boost": "nearby"}],
    "learn": {
        "params": {"system": {"eta_scale": 0.9042, "spread": 1.3, "n": 3, "rot": 0.0, "nv": 0},
                   "cell": {"eta_scale": 1.0, "spread": 1.0, "n": 0, "rot": 0.0, "nv": 0}},
        "samples": [
            {"m": "2026-11-29T15:30:00+02:00", "src": "system", "obs": 133.8, "pred": 83, "raw": 83, "err": 50.8,
             "inside": False, "alert": None},
            {"m": "2026-11-29T17:00:00+02:00", "src": "system", "obs": 43.9, "pred": 14, "raw": 15, "err": 29.9,
             "inside": False, "alert": None},
            {"m": "2026-11-29T17:50:00+02:00", "src": "system", "obs": 8.1, "pred": 32, "raw": 36, "err": -23.9,
             "inside": False, "alert": None}],
        "events": [
            {"onset": "2026-11-29T17:43+02:00", "n": 2, "alert_lead": None, "by": "user",
             "scale": [0.9, 0.9], "spread": [1.3, 1.3]},
            {"onset": "2026-11-29T17:58+02:00", "n": 1, "alert_lead": None, "by": "user",
             "scale": [0.9, 0.991], "spread": [1.3, 1.3]}],
        "false_alarms": 0, "misses": 2, "verify": [],
        "user": [{"t": "2026-11-28T22:48:02+02:00", "kind": "dry"},
                 {"t": "2026-11-29T17:43:51+02:00", "kind": "rain", "evaluated": True},
                 {"t": "2026-11-29T17:58:07+02:00", "kind": "rain", "evaluated": True},
                 {"t": "2026-11-29T19:05:05+02:00", "kind": "dry"}],
        "user_false": 1}}


class SecondRainReportTests(unittest.TestCase):
    def test_second_rain_report_is_same_rain(self):
        state = {}
        self.assertEqual(learn.user_report(state, "rain", T), "onset")
        self.assertEqual(learn.user_report(state, "rain", T + timedelta(minutes=15)), "continued")
        lr = state["learn"]
        self.assertEqual(len(lr["events"]), 1)
        self.assertEqual(lr["misses"], 1)
        self.assertTrue(lr["user"][-1]["evaluated"])

    def test_rain_after_dry_is_new_rain(self):
        state = {}
        learn.user_report(state, "rain", T)
        learn.user_report(state, "dry", T + timedelta(minutes=20))
        self.assertEqual(learn.user_report(state, "rain", T + timedelta(minutes=50)), "onset")
        self.assertEqual(len(state["learn"]["events"]), 2)

    def test_rain_long_after_is_new_rain(self):
        state = {}
        learn.user_report(state, "rain", T)
        self.assertEqual(learn.user_report(state, "rain", T + timedelta(minutes=120)), "onset")

    def test_radar_does_not_count_continued_report_again(self):
        state = {}
        learn.user_report(state, "rain", T)
        learn.user_report(state, "rain", T + timedelta(minutes=15))
        u = learn._recent_user(state["learn"], "rain", T + timedelta(minutes=25))
        self.assertTrue(u.get("evaluated"))


class DryInStormTests(unittest.TestCase):
    def test_dry_during_storm_is_not_false_alarm(self):
        state = {}
        learn.user_report(state, "rain", T)
        alert = T + timedelta(minutes=77)
        self.assertEqual(learn.user_report(state, "dry", T + timedelta(minutes=82), [alert]), "paused")
        self.assertEqual(state["learn"].get("user_false", 0), 0)

    def test_dry_without_recent_rain_is_still_false_alarm(self):
        state = {}
        self.assertEqual(learn.user_report(state, "dry", T, [T - timedelta(minutes=20)]), "false_alarm")
        self.assertEqual(state["learn"]["user_false"], 1)


class RepairTests(unittest.TestCase):
    def test_repair_29_11_state(self):
        state = copy.deepcopy(SAVED_2911)
        self.assertIsNotNone(learn.repair(state))
        lr = state["learn"]
        self.assertEqual([e["onset"] for e in lr["events"]], ["2026-11-29T17:43+02:00"])
        self.assertEqual(lr["misses"], 1)
        self.assertEqual(lr["user_false"], 0)
        self.assertEqual(len(lr["samples"]), 2)            # הדגימה של 17:50 (מול 17:58) נמחקה
        self.assertEqual(lr["last_event"]["onset"], "2026-11-29T17:43+02:00")

    def test_repair_runs_once(self):
        state = copy.deepcopy(SAVED_2911)
        learn.repair(state)
        after = copy.deepcopy(state)
        self.assertIsNone(learn.repair(state))
        self.assertEqual(state, after)

    def test_repair_keeps_separate_rains(self):
        state = copy.deepcopy(SAVED_2911)
        state["learn"]["user"].insert(3, {"t": "2026-11-29T17:50:00+02:00", "kind": "dry"})
        learn.repair(state)
        self.assertEqual(len(state["learn"]["events"]), 2)
        self.assertEqual(state["learn"]["misses"], 2)

    def test_repair_on_empty_state(self):
        self.assertIsNone(learn.repair({}))


if __name__ == "__main__":
    unittest.main()


class LullTests(unittest.TestCase):
    """30.11: "גשם" ב-19:34, הפוגה, "גשם" ב-20:03 נענה "אותו גשם". זה היה גשם חדש"""
    T1 = datetime(2026, 11, 30, 19, 34, 8, tzinfo=TZ)

    def test_rain_after_half_hour_lull_is_new_rain(self):
        state = {"last_now_radar": "2026-11-30T19:35:00+02:00"}
        learn.user_report(state, "rain", self.T1)
        self.assertEqual(learn.user_report(state, "rain", self.T1 + timedelta(minutes=29)), "onset")
        self.assertEqual(len(state["learn"]["events"]), 2)

    def test_rain_soon_after_is_still_same_rain(self):
        state = {}
        learn.user_report(state, "rain", self.T1)
        self.assertEqual(learn.user_report(state, "rain", self.T1 + timedelta(minutes=20)), "continued")

    def test_rain_while_radar_still_sees_rain_over_house_is_same_rain(self):
        state = {"last_now_radar": "2026-11-30T19:55:00+02:00"}
        learn.user_report(state, "rain", self.T1)
        self.assertEqual(learn.user_report(state, "rain", self.T1 + timedelta(minutes=29)), "continued")

    def test_repair_recounts_tonights_report_once(self):
        state = {"alerts": [{"t": "2026-11-30T19:22:04+02:00"}, {"t": "2026-11-30T19:42:06+02:00"}]}
        learn.user_report(state, "rain", self.T1)
        st = state["learn"]
        st["user"].append({"t": "2026-11-30T20:03:03+02:00", "kind": "rain", "evaluated": True,
                           "same_as": "2026-11-30T19:34:08+02:00"})
        st["repaired"] = 1
        self.assertEqual(learn.repair(state), "גשם חדש 20:03")
        self.assertEqual([e["onset"][11:16] for e in st["events"]], ["19:34", "20:03"])
        self.assertNotIn("same_as", st["user"][-1])
        self.assertIsNone(learn.repair(state))


class EveningSummaryTests(unittest.TestCase):
    """30.11: הסיכום אמר "ההתראה הראשונה יצאה 41 דק' לפני" - ההתראה של 19:22 נספרה לגשם של 20:03"""
    T1 = datetime(2026, 11, 30, 19, 34, 8, tzinfo=TZ)
    ALERTS = [datetime(2026, 11, 30, 19, 22, 4, tzinfo=TZ), datetime(2026, 11, 30, 19, 42, 6, tzinfo=TZ)]

    def evening(self):
        state = {}
        learn.user_report(state, "rain", self.T1, self.ALERTS[:1])
        learn.user_report(state, "dry", self.T1 + timedelta(minutes=12))
        learn.user_report(state, "rain", self.T1 + timedelta(minutes=29), self.ALERTS)
        return state

    def test_alert_of_the_previous_rain_does_not_count(self):
        ev = self.evening()["learn"]["events"]
        self.assertEqual([e["alert_lead"] for e in ev], [12, None])

    def test_summary_lists_both_rains(self):
        lines = learn.summary_lines(self.evening())
        self.assertTrue(any("19:34" in x and "12 דק'" in x for x in lines))
        self.assertTrue(any("20:03" in x and "פספוס" in x for x in lines))

    def test_repair_fixes_saved_lead(self):
        state = self.evening()
        lr = state["learn"]
        lr["events"][-1]["alert_lead"] = 41
        lr["misses"] -= 1
        lr["repaired"] = 2
        state["alerts"] = [{"t": a.isoformat()} for a in self.ALERTS]
        self.assertEqual(learn.repair(state), "התראה לגשם 20:03")
        self.assertIsNone(lr["events"][-1]["alert_lead"])
        self.assertIsNone(learn.repair(state))


class UndoTests(unittest.TestCase):
    """30.11 23:53: "גשם" על ענן קטן וזניח. "בטל" בטלגרם מבטל את הדיווח האחרון"""
    T1 = datetime(2026, 11, 30, 23, 53, 50, tzinfo=TZ)

    def test_undo_rain_removes_event_and_miss(self):
        state = {}
        learn.user_report(state, "rain", self.T1 - timedelta(hours=4))
        lr = state["learn"]
        before = (len(lr["events"]), lr["misses"], lr["params"]["system"]["spread"])
        learn.user_report(state, "rain", self.T1)
        self.assertEqual(len(lr["events"]), before[0] + 1)
        self.assertEqual(learn.undo_report(state, self.T1 + timedelta(minutes=6)), "undone")
        self.assertEqual((len(lr["events"]), lr["misses"], lr["params"]["system"]["spread"]), before)
        self.assertTrue(lr["user"][-1]["undone"])
        self.assertEqual(lr["last_event"]["onset"], lr["events"][-1]["onset"])

    def test_undone_report_is_not_the_previous_rain(self):
        state = {}
        learn.user_report(state, "rain", self.T1)
        learn.undo_report(state, self.T1 + timedelta(minutes=2))
        self.assertEqual(learn.user_report(state, "rain", self.T1 + timedelta(minutes=10)), "onset")

    def test_undo_dry_false_alarm(self):
        state = {}
        learn.user_report(state, "dry", self.T1, [self.T1 - timedelta(minutes=10)])
        self.assertEqual(state["learn"]["user_false"], 1)
        learn.undo_report(state, self.T1 + timedelta(minutes=1))
        self.assertEqual(state["learn"]["user_false"], 0)

    def test_nothing_to_undo(self):
        state = {}
        learn.user_report(state, "rain", self.T1 - timedelta(hours=13))
        self.assertEqual(learn.undo_report(state, self.T1), "nothing")

    def test_repair_undoes_2353_once(self):
        state = {}
        learn.user_report(state, "rain", self.T1)
        state["learn"]["repaired"] = 3
        self.assertEqual(learn.repair(state), "ביטול 'גשם' 23:53")
        self.assertEqual(state["learn"]["events"], [])
        self.assertIsNone(learn.repair(state))

    def test_telegram_word(self):
        from rainbot import feedback
        self.assertEqual(feedback.classify("בטל"), "undo")
        self.assertEqual(feedback.classify("גשם"), "rain")


class UndoPromoteTests(unittest.TestCase):
    """1.12: אחרי "גשם" 23:53 (בוטל) הגיעו לחיצת משפחה 00:07 ו"גשם" 00:09, שנרשמו כ"אותו גשם\""""
    T1 = datetime(2026, 11, 30, 23, 53, 50, tzinfo=TZ)

    def test_next_report_becomes_the_onset(self):
        state = {}
        learn.user_report(state, "rain", self.T1)
        lr = state["learn"]
        lr["user"].append({"t": "2026-12-01T00:07:57+02:00", "kind": "rain", "src": "family", "evaluated": True,
                           "same_as": "2026-11-30T23:53:50+02:00"})
        lr["user"].append({"t": "2026-12-01T00:09:06+02:00", "kind": "rain", "evaluated": True,
                           "same_as": "2026-12-01T00:07:57+02:00"})
        self.assertEqual(learn.undo_report(state, self.T1 + timedelta(minutes=1), "2026-11-30T23:53:50+02:00"),
                         "undone")
        self.assertEqual([(e["onset"][11:16], e["by"]) for e in lr["events"]], [("00:07", "family")])
        self.assertNotIn("same_as", lr["user"][-2])
        self.assertEqual(lr["user"][-1]["same_as"], "2026-12-01T00:07:57+02:00")
        self.assertEqual(lr["misses"], 1)


class NowAlertIsNotAWarningTests(unittest.TestCase):
    """1.12: "יורד גשם" נשלחה ב-00:03, ולחיצת המשפחה ב-00:07 נרשמה "התראה 4 דק' לפני\""""

    def test_now_alert_does_not_count_as_lead(self):
        t = datetime(2026, 12, 1, 0, 7, 57, tzinfo=TZ)
        a = datetime(2026, 12, 1, 0, 3, 59, tzinfo=TZ)
        state = {"alerts": [{"t": a.isoformat(timespec="seconds"), "stage": "now"}]}
        learn.user_report(state, "rain", t, [a])
        self.assertIsNone(state["learn"]["events"][-1]["alert_lead"])
        self.assertEqual(state["learn"]["misses"], 1)

    def test_early_alert_still_counts(self):
        t = datetime(2026, 12, 1, 0, 7, 57, tzinfo=TZ)
        a = datetime(2026, 12, 1, 0, 3, 59, tzinfo=TZ)
        state = {"alerts": [{"t": a.isoformat(timespec="seconds"), "stage": "early"}]}
        learn.user_report(state, "rain", t, [a])
        self.assertEqual(state["learn"]["events"][-1]["alert_lead"], 4)
