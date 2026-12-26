"""5.1: זיכרון האירועים, הלמידה, המבחן והחזרה לאחור. בלי רשת."""
import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rainbot import autopsy, brain, config, learn, memory, messages  # noqa: E402
from rainbot.config import TZ  # noqa: E402

T0 = datetime(2026, 12, 28, 10, 0, tzinfo=TZ)
AGE = 7


def at(m):
    return T0 + timedelta(minutes=m)


def iso(m):
    return at(m).isoformat(timespec="seconds")


def row(m, wet=(60, 90), alert=20, eta=40, near=30.0, p=0.9, **kw):
    r = {"t": iso(m + AGE), "radar": iso(m), "radar_src": "ims", "stage": None, "sent": False, "nearest15_km": near,
         "speed": 35.0, "fc_prob": 60, "score": 3, "nc": {"p": p, "eta_mid": 40},
         "ims_cmp": {"ims": {"ft": int(at(m).timestamp()), "at": wet[0] <= m < wet[1]}}}
    if m == alert:
        r.update(stage="early", sent=True, sent_why="first", eta=[eta - 10, eta + 10], eta_mid=eta, src="system")
    return dict(r, **kw)


def rows(start=-240, end=400, **kw):
    return [row(m, **kw) for m in range(start, end, 5)]


def run(rs, m=400, state=None):
    st = state if state is not None else {}
    memory.update(st, at(m), rs)
    return st


class MemoryTests(unittest.TestCase):
    def test_wave_is_remembered_with_what_was_said_and_seen(self):
        e, = run(rows())["mem"]["events"]
        self.assertEqual((e["k"], e["c"], e["lead"], e["err1"]), ("wave", "good", 33, 0))
        self.assertEqual(e["snap"]["30"][:2], [30.0, 0.9])

    def test_repeated_runs_do_not_count_twice(self):
        st = run(rows())
        first = copy.deepcopy(st["mem"]["events"]), len(st["mem"]["groups"])
        run(rows(), 401, st)
        self.assertEqual((st["mem"]["events"], len(st["mem"]["groups"])), first)

    def test_old_events_stay_when_the_window_moves(self):
        st = run(rows())
        run([row(m, wet=(0, 0), alert=None) for m in range(6000, 6400, 5)], 6400, st)
        self.assertEqual(len(st["mem"]["events"]), 1)

    def test_every_event_weighs_the_same(self):
        ex = lambda n, dt, x: [[dt, None, [1.0, x] + [0.0] * 7]] * n
        few = brain.fit([ex(1, 30, 1.0), ex(1, None, 0.0)] * 15)
        many = brain.fit([ex(12, 30, 1.0), ex(1, None, 0.0)] * 15)
        for a, b in zip(few["chance"], many["chance"]):
            self.assertAlmostEqual(a, b, places=3)

    def test_late_report_and_undo_fix_the_memory(self):
        dry = rows(wet=(999, 999), alert=None, p=0.0)
        rep = {"t": iso(60), "kind": "rain"}
        st = run(dry, state={"learn": {"user": [rep]}})
        self.assertEqual([e["c"] for e in st["mem"]["events"]], ["popup"])
        rep["undone"] = True
        self.assertEqual(run(dry, 401, st)["mem"]["events"], [])

    def test_fresh_frames_wait_until_the_outcome_is_known(self):
        st = run(rows(end=200, wet=(999, 999), alert=None), 200)
        self.assertEqual(st["mem"]["events"], [])
        self.assertTrue(all(datetime.fromisoformat(g["t"]) <= at(80) for g in st["mem"]["groups"]))

    def test_gauge_is_kept_as_evidence(self):
        rs, hhmm = rows(), lambda m: at(m).strftime("%H:%M")
        rs[-10].update(gauges={"בית דגן": [hhmm(320), 0.0, 0.4, {hhmm(70): 0.4, hhmm(300): 2.0}], "הכפר הירוק": [hhmm(320), 0.0, 0.0, {}]})
        self.assertEqual(run(rs)["mem"]["events"][0]["g"], {"בית דגן": 0.4})

    def test_restored_from_the_backup(self):
        st = run(rows())
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "learning.json")
            with open(path, "w") as f:
                json.dump({"learning": {"params": {"system": {}}}, "mem": st["mem"]}, f)
            new = {}
            self.assertTrue(learn.restore_from_status(new, path))
        self.assertEqual(new["mem"]["events"], json.loads(json.dumps(st["mem"]["events"])))

    def test_failure_does_not_stop_the_bot(self):
        self.assertIsNone(memory.safe(memory.update, {}, at(0), [{"t": "x"}]))


class AutopsyTests(unittest.TestCase):
    def cause(self, **kw):
        return [e["c"] for e in run(rows(**kw))["mem"]["events"]]

    def test_causes(self):
        self.assertEqual(self.cause(eta=20), ["slowed"])
        self.assertEqual(self.cause(eta=20, near=6.0), ["stalled"])
        self.assertEqual(self.cause(eta=65), ["faster"])
        self.assertEqual(self.cause(alert=None), ["unsent"])
        self.assertEqual(self.cause(alert=None, p=0.1), ["popup"])
        self.assertEqual(self.cause(wet=(999, 999)), ["faded"])
        self.assertEqual(self.cause(wet=(999, 999), near=4.0), ["passed"])

    def test_missing_frames(self):
        rs = [r for r in rows() if not at(-40) < datetime.fromisoformat(r["radar"]) < at(55) or r["sent"]]
        self.assertEqual([e["c"] for e in run(rs)["mem"]["events"]], ["no_data"])

    def test_lesson_is_told_once_and_counts_repeats(self):
        st = run(rows(eta=20))
        with mock.patch.object(memory, "_load", return_value=[{"t": iso(-3000), "k": "wave", "c": "slowed"}]):
            text = "\n".join(memory.lesson_lines(st, at(120)))
        self.assertIn("האט", text)
        self.assertIn("(20 דק')", text)
        self.assertIn("הפעם ה-2", text)
        memory.mark_told(st, at(120))
        self.assertEqual(memory.lesson_lines(st, at(120)), [])

    def test_good_event(self):
        self.assertIn("נכונות", memory.lesson_lines(run(rows()), at(120))[0])


class ExamTests(unittest.TestCase):
    def groups(self, n, now, new, kind="chance", start=0):
        return [{"t": iso(start + k * 100), "wave": True, "x": {kind: [now, new + 0.001 * (k % 3)]}} for k in range(n)]

    def test_waits_for_ten_waves(self):
        self.assertEqual(brain.exam(self.groups(9, 0.3, 0.1))["chance"]["res"], "wait")
        self.assertEqual(brain.exam(self.groups(10, 0.3, 0.1))["chance"]["res"], "pass")

    def test_dry_hours_are_not_waves(self):
        g = [dict(x, wave=False) for x in self.groups(30, 0.3, 0.1)]
        self.assertEqual(brain.exam(g)["chance"]["res"], "wait")

    def test_worse_equal_or_lucky_does_not_pass(self):
        self.assertEqual(brain.exam(self.groups(20, 0.1, 0.3))["chance"]["res"], "fail")
        self.assertEqual(brain.exam(self.groups(20, 0.1, 0.1))["chance"]["res"], "fail")
        one = self.groups(19, 0.10, 0.11) + self.groups(1, 5.0, 0.1, start=5000)      # אירוע אחד לא מכריע
        self.assertEqual(brain.exam(one)["chance"]["res"], "fail")

    def test_nothing_turns_on_without_approval(self):
        mem = {}
        with mock.patch.object(brain, "LEARN_APPROVED", ()):
            self.assertEqual(brain.supervise(mem, self.groups(20, 0.3, 0.1), iso(0)), [])
        self.assertEqual((mem["on"], mem["exam"]["chance"]["res"]), ({}, "pass"))

    def test_approved_turns_on_and_goes_back_when_it_loses(self):
        with mock.patch.object(brain, "LEARN_APPROVED", ("chance",)):
            mem, g = {}, self.groups(12, 0.3, 0.1)
            self.assertEqual(brain.supervise(mem, g, iso(1200)), [("on", "chance")])
            self.assertEqual(brain.supervise(mem, g, iso(1201)), [])
            g += self.groups(6, 0.1, 0.4, start=1300)
            self.assertEqual(brain.supervise(mem, g, iso(2000)), [("back", "chance")])
            self.assertEqual(brain.supervise(mem, g, iso(2001)), [])      # צריך לעבור מבחן חדש
            self.assertEqual(mem["exam"]["chance"]["waves"], 0)


class ApplyTests(unittest.TestCase):
    MODEL = {"chance": [2.0] + [0.0] * 8, "eta": [6.0, 0.0], "band": [[-4, 10]] * 3, "n": 30}

    def res(self):
        return {"stage": "early", "src": "system", "eta": (20, 40), "eta_mid": 30, "score": 3, "boost": None,
                "nowcast": {"p": 0.7, "eta_mid": 30}, "diag": {"nearest15_km": 25.0}, "motion": {"speed": 35.0},
                "conf": {"level": "high"}, "learn_scale": 1.2}

    def predict(self, r):
        return brain.predict(self.MODEL, brain.seen(r, 50), messages.shown_now(r), 26.0)

    def test_records_both_sides(self):
        b = self.predict(self.res())
        self.assertEqual((b["raw"], b["e0"], b["eta"]), (25.0, 30.0, 31.0))
        self.assertAlmostEqual(b["p0"], messages.chance(0.7), places=2)

    def test_default_changes_nothing(self):
        self.assertEqual(config.LEARN_APPROVED, ())
        r = self.res()
        b, before = self.predict(r), copy.deepcopy(r)
        brain.apply(r, {"mem": {"on": {k: iso(0) for k in brain.KINDS}}}, b, 5)
        self.assertEqual(r, before)

    def test_active_values_reach_the_message(self):
        r = self.res()
        b = self.predict(r)
        with mock.patch.object(brain, "LEARN_APPROVED", brain.KINDS):
            brain.apply(r, {"mem": {"on": {k: iso(0) for k in brain.KINDS}}}, b, 5)
        self.assertEqual((r["eta_mid"], r["band"], r["stage"]), (31, tuple(b["b"]), "early"))
        self.assertEqual(messages.shown_eta(r, 5), (26, round(b["b"][0] - 5), round(b["b"][1] - 5)))
        self.assertIn("בשעה הקרובה", messages.nowcast_line(r["nowcast"], r["chance60"]))

    def test_no_prediction_far_from_rain(self):
        r = self.res()
        r["diag"]["nearest15_km"] = None
        self.assertIsNone(self.predict(r))

    def test_log_row_and_live_result_give_the_same_features(self):
        r = self.res()
        log = {"nc": r["nowcast"], "nearest15_km": 25.0, "speed": 35.0, "fc_prob": 50, "score": 3, "stage": "early"}
        self.assertEqual(brain.features(brain.seen(r, 50)), brain.features(log))


class SeedTests(unittest.TestCase):
    def test_seed_files(self):
        ev, ex = memory._load(memory.SEED_EVENTS, "events"), memory._load(memory.SEED_EXAMPLES, "groups")
        self.assertEqual(sum(e["k"] == "wave" for e in ev), 81)
        self.assertTrue(all(e["c"] in autopsy.WORDS for e in ev))
        self.assertTrue(all(len(x[2]) == 9 for g in ex for x in g))
        m = memory.model({})
        self.assertEqual((m["n"], len(m["chance"]), len(m["band"])), (len(ex), 9, 3))


if __name__ == "__main__":
    unittest.main()
