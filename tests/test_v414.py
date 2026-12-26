"""4.1.4: לקחי 8-9.12, בלי לגעת בהצלחות של 9.12 (13:04, 13:59, 23:34). בלי רשת."""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import live, main, messages, telegram  # noqa: E402
from rainbot.config import TZ, VERSION  # noqa: E402


def T(h, m, d=9):
    return datetime(2026, 12, d, h, m, tzinfo=TZ)


def iso(t):
    return t.isoformat(timespec="seconds")


def approach(eta=(17, 27), mid=22, src="cell", stage="imminent", **diag):
    return {"stage": stage, "eta": eta, "eta_mid": mid, "src": src, "score": 3, "min_score": 3, "peak_dbz": 25.0,
            "conf": {"level": "high", "why": []}, "nowcast": {"p": 0.9}, "diag": dict(diag)}


def nothing(**diag):
    return {"stage": None, "eta": None, "score": 0, "min_score": 3, "nowcast": {"p": 0.03}, "diag": dict(diag)}


class Sent:
    def __init__(self):
        self.texts = []

    def __call__(self, _id, text):
        self.texts.append(text)
        return "ok"


def live_state(t, arr, stage="imminent", **kw):
    return {"live": {"id": 1, "t": iso(t), "radar": "x", "stage": stage, "miss": 0, "cancelled": False,
                     "mkind": "approach", "src": "cell", "n_upd": 0, "arr": iso(arr),
                     "until": iso(arr + timedelta(minutes=30)), **kw}}


class VersionTest(unittest.TestCase):
    def test_version(self):
        self.assertRegex(VERSION, r"^\d+\.\d+(\.\d+)?-beta$")


class HeaderTests(unittest.TestCase):
    """9.12 23:18: "הגשם מקדים, צפוי בעוד ~17 דק'" ואחריו "מאוחר ב-29 דק'" """

    def test_late_urgent_says_late(self):
        now = T(23, 18)
        txt = messages.update_message("urgent_late", now, T(23, 10), now + timedelta(minutes=17), T(23, 7))
        self.assertIn("הגשם מתעכב", txt)
        self.assertNotIn("מקדים", txt)
        self.assertIn("מאוחר ב-28 דק'", txt)

    def test_live_overdue_update_uses_late_header(self):
        st = live_state(T(22, 52), T(23, 7))
        st["live"]["last_upd"] = iso(T(23, 7))
        snd = Sent()
        res = approach(eta=(15, 54), mid=25, src="system", nearest15_km=5.8, max_dbz_4km=0.0)
        out = live.update(st, res, T(23, 10), T(23, 18), iso(T(23, 10)), send=snd)
        self.assertEqual(out, "urgent")
        self.assertIn("הגשם מתעכב", snd.texts[0])

    def test_early_urgent_keeps_early_header(self):
        st = live_state(T(12, 0), T(12, 40))
        snd = Sent()
        res = approach(eta=(8, 12), mid=10, src="system", nearest15_km=6.0, max_dbz_4km=0.0)
        out = live.update(st, res, T(12, 20), T(12, 25), iso(T(12, 20)), send=snd)
        self.assertEqual(out, "urgent")
        self.assertIn("הגשם מקדים", snd.texts[0])


class WeakEchoHoldTests(unittest.TestCase):
    """9.12 05:42: ביטול לפני 05:47 כשהד של 12-16 dBZ היה 3-6 ק"מ מהבית"""

    def test_weak_echo_holds_cancel(self):
        lv = live_state(T(5, 34), T(5, 47))["live"]
        self.assertTrue(live._early_cancel_hold(lv, nothing(nearest_km=33.1, nearest15_km=3.2), T(5, 42)))

    def test_far_weak_echo_does_not_hold(self):
        lv = live_state(T(5, 34), T(5, 47))["live"]
        self.assertFalse(live._early_cancel_hold(lv, nothing(nearest_km=33.1, nearest15_km=17.0), T(5, 42)))

    def test_after_said_time_cancel_allowed(self):
        # 10.12 00:42: נאמר ~00:31, ביטול אחרי הזמן (לא משתנה)
        lv = live_state(T(0, 27, 10), T(0, 31, 10))["live"]
        self.assertFalse(live._early_cancel_hold(lv, nothing(nearest_km=7.1, nearest15_km=7.1), T(0, 42, 10)))


class RepeatCancelTests(unittest.TestCase):
    """9.12 גל D: ביטול 05:42, "שוב בדרך" 05:52, ביטול 06:07, "שוב בדרך" 06:18, ביטול 06:52"""

    def _cancelled(self, cancels, at):
        st = live_state(T(5, 34), T(6, 35), cancelled=True, cancelled_at=iso(at))
        st["cancelled_alert"] = iso(at)
        st["last_alert"] = iso(T(5, 34))
        st["cancels"] = [iso(c) for c in cancels]
        return st

    def test_second_back_blocked(self):
        st = self._cancelled([T(5, 42), T(6, 7)], T(6, 7))
        snd = Sent()
        res = approach(eta=(21, 32), mid=25, nearest15_km=9.1, max_dbz_4km=11.8)
        self.assertIsNone(live.update(st, res, T(6, 10), T(6, 18), iso(T(6, 10)), send=snd))
        self.assertEqual(snd.texts, [])

    def test_back_allowed_when_rain_close(self):
        st = self._cancelled([T(5, 42), T(6, 7)], T(6, 7))
        snd = Sent()
        res = approach(eta=(3, 8), mid=5, nearest15_km=2.0, max_dbz_4km=24.0)
        self.assertEqual(live.update(st, res, T(6, 10), T(6, 18), iso(T(6, 10)), send=snd), "back")

    def test_first_back_still_allowed(self):
        st = self._cancelled([T(5, 42)], T(5, 42))
        snd = Sent()
        res = approach(eta=(27, 41), mid=30, nearest15_km=5.1, max_dbz_4km=7.4)
        self.assertEqual(live.update(st, res, T(5, 45), T(5, 52), iso(T(5, 45)), send=snd), "back")

    def test_resume_blocked_after_two_cancels(self):
        st = self._cancelled([T(5, 42), T(6, 7)], T(6, 7))
        st.pop("live")
        self.assertFalse(live.resume(st, T(6, 40), "cooldown"))

    def test_resume_after_one_cancel_unchanged(self):
        # 10.12 00:42 ביטול, 01:12 "הגשם חזר" (resumed) - נשאר כמו שהיה
        st = {"cancelled_alert": iso(T(0, 42, 10)), "last_alert": iso(T(0, 27, 10)), "cancels": [iso(T(0, 42, 10))]}
        self.assertTrue(live.resume(st, T(1, 12, 10), "cooldown"))

    def test_old_cancels_expire(self):
        st = {"cancels": [iso(T(5, 42)), iso(T(6, 7))]}
        self.assertTrue(live.repeated_cancels(st, T(7, 0)))
        self.assertFalse(live.repeated_cancels(st, T(8, 30)))

    def test_new_episode_resets(self):
        # 9.12 07:55 "גשם בדרך" (אירוע חדש) אחרי שלושה ביטולים: ההצלחה של 08:45 לא נפגעת
        st = {"cancels": [iso(T(5, 42)), iso(T(6, 7)), iso(T(6, 52))]}
        telegram.LAST.clear()
        telegram.LAST.update(id=5, kind="photo")
        res = approach(eta=(27, 107), mid=40, src="system", stage="early")
        res["sent_why"] = "new_episode"
        live.remember(st, res, T(7, 55), iso(T(7, 45)), True)
        self.assertNotIn("cancels", st)
        self.assertFalse(live.repeated_cancels(st, T(8, 0)))

    def test_cancel_is_counted(self):
        st = live_state(T(0, 27, 10), T(0, 31, 10))
        st["live"]["miss"] = 1
        snd = Sent()
        out = live.update(st, nothing(nearest_km=7.1, nearest15_km=7.1), T(0, 35, 10), T(0, 42, 10),
                          iso(T(0, 35, 10)), send=snd)
        self.assertEqual(out, "delayed")       # 5.0: גשם 7 ק"מ מכאן: "מתעכב", ונספר כמו ביטול
        self.assertTrue(live.told(st, T(0, 43, 10))["delayed"])
        self.assertEqual(st["cancels"], [iso(T(0, 42, 10))])
        st = live_state(T(0, 27, 10), T(0, 31, 10))
        st["live"]["miss"] = 1
        out = live.update(st, nothing(nearest_km=14.0, nearest15_km=14.0), T(0, 35, 10), T(0, 42, 10),
                          iso(T(0, 35, 10)), send=snd)
        self.assertEqual(out, "cancel")


class HeavierSoonWaveTests(unittest.TestCase):
    """8.12: "גשם חזק יותר בדרך" (20:33, באמצע גשם) נספר כ"התראה 84 דק' לפני" הגשם של 21:57"""

    def test_heavier_soon_does_not_open_wave(self):
        st = {}
        telegram.LAST.clear()
        telegram.LAST.update(id=9, kind="photo")
        res = approach(eta=(18, 56), mid=27, src="system", stage="early")
        res["sent_why"] = "heavier_soon"
        live.remember(st, res, T(20, 33, 8), iso(T(20, 25, 8)), True)
        self.assertIn("live", st)
        self.assertIsNone((st.get("learn") or {}).get("wave"))

    def test_regular_alert_opens_wave(self):
        st = {}
        telegram.LAST.clear()
        telegram.LAST.update(id=9, kind="photo")
        res = approach(eta=(19, 30), mid=24, src="cell")
        res["sent_why"] = "new_wave"
        live.remember(st, res, T(13, 42), iso(T(13, 35)), True)
        self.assertIsNotNone(st["learn"]["wave"])


class BackupTests(unittest.TestCase):
    """8.12 22:35: "תא מגיע ממש עכשיו" לפי RainViewer, p=0.0"""

    def test_backup_low_p_needs_second_frame(self):
        st = {}
        res = approach(eta=(0, 18), mid=6)
        res["nowcast"] = {"p": 0.0}
        self.assertTrue(main.backup_unconfirmed(res, "rainviewer", st, iso(T(22, 30, 8))))
        self.assertTrue(main.backup_unconfirmed(res, "rainviewer", st, iso(T(22, 30, 8))))   # אותו פריים
        self.assertFalse(main.backup_unconfirmed(res, "rainviewer", st, iso(T(22, 40, 8))))

    def test_ims_or_confident_backup_unchanged(self):
        st = {}
        res = approach()
        res["nowcast"] = {"p": 0.0}
        self.assertFalse(main.backup_unconfirmed(res, "ims", st, iso(T(22, 30, 8))))
        res["nowcast"] = {"p": 0.9}
        self.assertFalse(main.backup_unconfirmed(res, "rainviewer", st, iso(T(22, 30, 8))))

    def test_ims_frame_resets(self):
        st = {}
        res = approach()
        res["nowcast"] = {"p": 0.0}
        main.backup_unconfirmed(res, "rainviewer", st, iso(T(22, 30, 8)))
        main.backup_unconfirmed(res, "ims", st, iso(T(22, 35, 8)))
        self.assertTrue(main.backup_unconfirmed(res, "rainviewer", st, iso(T(22, 40, 8))))


if __name__ == "__main__":
    unittest.main()
