"""5.0, שלב 5: מצב אחד לאתר (view.py), סטטיסטיקה מהמדד הרשמי (season.py), וגיבוי בקובץ נפרד. בלי רשת."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rainbot import config, learn, memory, season, storage, view, wave  # noqa: E402
from rainbot.config import TZ  # noqa: E402

T0 = datetime(2026, 12, 28, 10, 0, tzinfo=TZ)


def at(m):
    return T0 + timedelta(minutes=m)


def iso(m):
    return at(m).isoformat(timespec="seconds")


def told(**kw):
    return dict({"t": iso(-10), "kind": "approach", "stage": "early", "mid": iso(30), "lo": iso(20), "hi": iso(40),
                 "cancelled": False}, **kw)


class ViewTests(unittest.TestCase):
    def state_of(self, state=None, res={}, **status):
        return view.build(state or {}, res, dict({"stage": None}, **status), T0)["state"]

    def test_states(self):
        self.assertEqual(self.state_of(), "quiet")
        self.assertEqual(self.state_of(res=None, radar_down_since=iso(-40)), "blind")
        self.assertEqual(self.state_of(watch={"eta": [60, 90]}), "watch")
        self.assertEqual(self.state_of(told=told()), "early")
        self.assertEqual(self.state_of(told=told(mid=iso(15))), "imminent")
        self.assertEqual(self.state_of(told=told(stalled=True)), "stalled")
        self.assertEqual(self.state_of(told=told(cancelled=True, cancelled_at=iso(-3))), "quiet")

    def test_alert_stays_when_one_frame_shows_nothing(self):
        """בטלפון עומדת התראה: האתר מראה אותה עם אותה שעה, גם כשהפריים האחרון ריק"""
        out = view.build({}, {}, {"stage": None, "told": told()}, T0)
        self.assertEqual((out["state"], out["eta"]["mid"]), ("early", iso(30)))

    def test_delay_lasts_as_long_as_the_message_said(self):
        """28.12: אחרי "הגשם מתעכב... אם לא יתחיל עד 07:33" האתר חזר ל"אין התראה" אחרי 4 דקות, ואחרי "הגשם נגמר" הוא
        המשיך להראות "מתעכב". ההודעה האחרונה בטלפון היא שקובעת"""
        late = lambda m, **kw: dict({"delayed_alert": iso(-m), "cancelled_alert": iso(-m), "last_alert": iso(-m - 30)}, **kw)
        after = told(cancelled=True, delayed=True, cancelled_at=iso(-4))
        self.assertEqual(self.state_of(late(4), told=after), "delayed")
        self.assertEqual(self.state_of(late(4)), "delayed")                     # הבוט כבר לא עוקב אחרי ההתראה
        self.assertEqual(self.state_of(late(44)), "delayed")
        self.assertEqual(self.state_of(late(46)), "quiet")                      # עבר הזמן שנאמר
        self.assertEqual(self.state_of(late(20, rain_ended_at=iso(-5)), told=after), "quiet")      # נאמר "הגשם נגמר"
        self.assertEqual(self.state_of(late(20, last_now_seen=iso(-10))), "quiet")                 # כבר ירד, והפסיק
        self.assertEqual(self.state_of(late(20, last_alert=iso(-10))), "quiet")                    # התראה חדשה, שגם היא נגמרה
        self.assertEqual(self.state_of(dict(late(20), cancelled_alert=None)), "quiet")             # נאמר "שוב בדרך"
        self.assertEqual(self.state_of(late(20), told=told()), "early")
        self.assertEqual(self.state_of({"delayed_alert": None, "cancelled_alert": iso(-4)}), "quiet")      # "כבר לא צפוי"

    def test_rain_over_the_house_wins(self):
        st = {}
        wave.track(st, at(-10), "ims", True, 30.0)
        out = view.build(st, {}, {"stage": None, "told": told()}, T0)
        self.assertEqual((out["state"], out["since"], out["eta"]), ("now", iso(-10), None))
        for m in range(-5, 11, 5):
            wave.track(st, at(m), "ims", False, 0.0)
        self.assertNotEqual(view.build(st, {}, {"stage": None}, at(12))["state"], "now")


class SeasonTests(unittest.TestCase):
    def rows(self, start=-240, wet=(60, 90), alert=20):
        out = []
        for m in range(start, 200, 5):
            t = at(m)
            r = {"t": iso(m + 7), "radar": iso(m), "stage": None, "sent": False,
                 "ims_cmp": {"ims": {"ft": int(t.timestamp()), "at": wet[0] <= m < wet[1]}}}
            if m == alert:
                r.update(stage="early", sent=True, sent_why="first", eta=[30, 50], eta_mid=40, src="system")
            out.append(r)
        return out

    def test_counts_match_the_official_score(self):
        st = {}
        season.update(st, at(200), self.rows())
        p = season.public(st)
        self.assertEqual((p["waves"], p["alerts"], p["false"], p["cards"][0]["lead"]), (1, 1, 0, 33))

    def test_repeated_runs_do_not_count_twice(self):
        st = {}
        for k in range(3):
            season.update(st, at(200 + k), self.rows())
        self.assertEqual(season.public(st)["waves"], 1)

    def test_old_waves_stay_when_the_window_moves(self):
        st = {}
        season.update(st, at(200), self.rows())
        later = [dict(r, t=(datetime.fromisoformat(r["t"]) + timedelta(days=4)).isoformat(timespec="seconds"))
                 for r in self.rows(wet=(999, 999), alert=None)]
        season.update(st, at(200) + timedelta(days=4), later)
        self.assertEqual(season.public(st)["waves"], 1)

    def test_wave_keeps_its_alert_when_the_window_passes_it(self):
        """31.12: ההתראה יצאה מהחלון לפני הגשם שלה, והגל נשמר לתמיד כ"בלי התראה". 13 מ-20 גלים נרשמו כך"""
        st, rows = {}, self.rows()
        for k in range(len(rows) - 20):         # החלון זז תמונה אחת בכל פעם, עד שעבר גם את הגשם
            season.update(st, at(200), rows[k:])
        p = season.public(st)
        self.assertEqual((p["waves"], p["cards"][0]["lead"], p["alerts"], p["false"]), (1, 33, 1, 0))
        mem = {}
        for k in range(len(rows) - 20):
            memory.update(mem, at(200), rows[k:])
        self.assertEqual([(e["k"], e["lead"]) for e in mem["mem"]["events"]], [("wave", 33)])

    def test_same_minute_is_counted_once(self):
        """גל ב-60:50 וחלון שמתחיל ב-60:20: הגל נספר פעם אחת"""
        st = {"season": {"v": season.RECOUNT, "cards": [{"t": at(60).isoformat(timespec="minutes"), "lead": 5}]}}
        rows = self.rows(start=-120)
        rows[0]["t"] = (at(60) - timedelta(hours=season.WARMUP_H) + timedelta(seconds=20)).isoformat(timespec="seconds")
        season.update(st, at(200), rows)
        self.assertEqual(season.public(st)["waves"], 1)

    def test_old_count_is_fixed_once_from_the_whole_log(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(config, "HISTORY_FILE", os.path.join(d, "h.jsonl")):
            with open(config.HISTORY_FILE, "w") as f:
                f.writelines(json.dumps(r) + "\n" for r in self.rows())
            later, st = at(200) + timedelta(hours=60), {"season": {"cards": []}}
            self.assertEqual(len(season.read_rows(later, st)), len(self.rows()))
            season.update(st, later)
            self.assertEqual(season.read_rows(later, st), [])
            self.assertEqual(season.public(st)["cards"][0]["lead"], 33)

    def test_totals_are_the_official_ones(self):
        self.assertEqual(season.totals({}), {"false": 59, "missed": 16})
        self.assertEqual(season.totals({"season": {"cards": [{"lead": None}, {"lead": 5}], "false": ["x"]}}), {"false": 60, "missed": 17})

    def test_fresh_alert_is_not_yet_false(self):
        st, rows = {}, self.rows(wet=(999, 999), alert=190)
        season.update(st, at(200), rows)
        self.assertEqual((season.public(st)["alerts"], season.public(st)["false"]), (1, 0))


class FilesTests(unittest.TestCase):
    def test_light_status_and_full_backup(self):
        lr = {"params": {"system": {"eta_scale": 1.0, "spread": 1.0, "bb": {"m": 1.16}}, "cell": {"eta_scale": 1.1, "spread": 1.0}},
              "samples": [{"t": iso(0), "err": 1.0, "lead": 20}] * 200, "events": [],
              "user": [{"t": iso(k), "kind": "rain", "evaluated": True} for k in range(100)]}
        st = {"learn": lr, "season": {"cards": [], "messages": []}}
        d = tempfile.mkdtemp()
        with mock.patch.object(config, "STATUS_DIR", d), mock.patch.object(storage, "read_trend", return_value=[]):
            out = storage.write_status(None, {}, st, None, T0)
        self.assertEqual(out["learning"]["applied"]["system"]["m"], 1.16)
        self.assertNotIn("samples", out["learning"])
        self.assertLess(len(json.dumps(out)), 15000)
        self.assertEqual(os.listdir(d), ["public.json"])
        new = {}
        self.assertTrue(learn.restore(new, storage.backup(st, T0)))
        self.assertEqual(len(new["learn"]["samples"]), 200)
        self.assertEqual(new["season"], st["season"])

    def test_season_file_for_the_site(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rainbot", "data", "season_seed.json")) as f:
            s = json.load(f)
        self.assertEqual(s["until"], season.SINCE)
        self.assertEqual(sum(e["waves"] for e in s["eras"]), len(s["cards"]))


if __name__ == "__main__":
    unittest.main()
