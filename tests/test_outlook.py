"""מנוע התחזית (outlook/): הנוסחה, מיזוג הריצות, הקבצים לאתר והאימות. בלי רשת"""
import datetime as dt
import gzip
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import numpy as np

from outlook import build as B
from outlook import ims_city, verify
from outlook.calib import Calib
from outlook.config import HOURS, MODELS, load
from outlook.source import UTC, Source, groups, hour_of, spread

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
quiet = lambda *a: None  # noqa: E731


def utc(*a):
    return dt.datetime(*a, tzinfo=UTC)


class FakeSource(Source):
    """מודלים מומצאים: rain(מודל, ריצה, שעה עולמית) -> מ"מ, reach = כמה שעות כל ריצה מכסה"""

    def __init__(self, newest, rain, reach=400, missing=()):
        super().__init__(log=quiet)
        self.newest, self.rain, self.reach, self.missing, self.reads = newest, rain, reach, set(missing), []

    def latest(self, m):
        if m in self.missing:
            raise OSError("אין")
        return self.newest, None

    def read(self, m, run, cells):
        self.reads.append((m, run))
        if (m, run) in self.missing:
            return None
        n = self.reach(m, run) if callable(self.reach) else self.reach
        h0 = hour_of(run)
        return ({tuple(c): i for i, c in enumerate(cells)},
                {h0 + i: np.full(len(cells), self.rain(m, run, h0 + i), np.float32) for i in range(n)})


class CalibTest(unittest.TestCase):
    def setUp(self):
        self.c = Calib()

    def window(self, per_model):
        """כל מודל נותן סכום אחד, בשעתיים מתוך 6. שלוש שעות יבשות מכל צד"""
        M = np.zeros((len(per_model), 12), np.float32)
        M[:, 5:7] = np.array(per_model)[:, None] / 2
        return self.c.features(M, 3, 9)

    def test_dry_and_wet(self):
        p0, p1 = self.c.chance(self.window([0] * 10)), self.c.chance(self.window([8] * 10))
        self.assertLess(p0, .02)
        self.assertGreater(p1, .93)
        self.assertEqual((self.c.answer(p0), self.c.answer(p1)), ("no", "yes"))

    def test_share_of_models_is_not_the_chance(self):
        """5 מתוך 10 מודלים עם מעט גשם: בפועל ירד בערך ברבע מהמקרים, לא במחצית"""
        p = self.c.chance(self.window([.5] * 5 + [0] * 5))
        self.assertTrue(.1 < p < .4, p)
        self.assertEqual(self.c.answer(p), "maybe")

    def test_more_rain_never_lowers_the_chance(self):
        last = 0
        for k in range(11):
            p = self.c.chance(self.window([3] * k + [0] * (10 - k)))
            self.assertGreaterEqual(p, last)
            last = p

    def test_too_few_models(self):
        M = np.full((10, 12), np.nan, np.float32)
        M[:4] = 1
        f = self.c.features(M, 3, 9)
        self.assertEqual(f["n"], 4)
        self.assertIsNone(self.c.chance(f))
        self.assertIsNone(self.c.answer(None))

    def test_model_that_ends_inside_the_window_is_not_counted(self):
        M = np.zeros((10, 12), np.float32)
        M[0, 8:] = np.nan
        f = self.c.features(M, 3, 9)
        self.assertEqual((f["n"], 0 in f["who"]), (9, False))

    def test_amounts_grow_and_exceedance_is_ordered(self):
        f = self.window([5, 9, 12, 3, 7, 8, 15, 4, 6, 10])
        q = list(self.c.amount(f).values())
        self.assertEqual(q, sorted(q))
        p = self.c.chance(f)
        e = list(self.c.exceed(f, p).values())
        self.assertEqual(e, sorted(e, reverse=True))
        self.assertLessEqual(e[0], p)


class SourceTest(unittest.TestCase):
    def test_spread(self):
        ref = 3600 * 1000
        t = [ref + 3600, ref + 7200, ref + 3600 * 5, ref + 3600 * 11]
        out = spread(np.array(t), ref, np.array([[1., 2., 3., 12.]]))
        self.assertEqual([round(float(out[1000 + i][0]), 3) for i in range(11)], [1, 2, 1, 1, 1] + [2] * 6)

    def test_groups(self):
        self.assertEqual(groups([(5, 1), (5, 3), (5, 40), (2, 7)]), [[2, 7, 7], [5, 1, 3], [5, 40, 40]])

    def test_merge_prefers_the_new_run_and_completes_from_older_ones(self):
        """ריצת 18Z של ICON מגיעה 120 שעות. ההמשך מ-12Z, והשעות שעברו היום מריצה שהתחילה לפניהן"""
        run18 = utc(2026, 12, 26, 18)
        s = FakeSource(run18, lambda m, r, h: r.hour + 1, lambda m, r: 180 if r.hour in (0, 12) else 120)
        t0 = hour_of(utc(2026, 12, 25, 22))
        A, used = s.merged("dwd_icon_global_native", run18, [(0, 5)], t0)
        self.assertEqual([r.hour for r in used], [18, 12, 18])
        self.assertEqual(used[2], utc(2026, 12, 25, 18))
        at = lambda t: float(A[0, hour_of(t) - t0])  # noqa: E731
        self.assertEqual(at(utc(2026, 12, 26, 20)), 19)            # הריצה החדשה
        self.assertEqual(at(utc(2027, 1, 1, 6)), 13)               # מעבר ל-120 שעות: ריצת 12Z
        self.assertEqual(at(utc(2026, 12, 26, 3)), 19)             # לפנות בוקר: ריצת 18Z של אתמול
        self.assertFalse(np.isnan(A[0, :160]).any())

    def test_missing_run_falls_back(self):
        run = utc(2026, 12, 26, 12)
        s = FakeSource(run, lambda m, r, h: 1, missing=[("ncep_gfs013", run)])
        A, used = s.merged("ncep_gfs013", run, [(0, 0)], hour_of(run))
        self.assertEqual(used[0], utc(2026, 12, 26, 6))
        self.assertFalse(np.isnan(A).any())


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.now = utc(2026, 12, 26, 21, 30)
        for name in ("fetch", "fetch_warnings"):
            self.addCleanup(setattr, ims_city, name, getattr(ims_city, name))
            setattr(ims_city, name, lambda log=print: None)

    def out(self, name="out"):
        return os.path.join(self.d, name)

    def test_files(self):
        s = FakeSource(utc(2026, 12, 26, 12), lambda m, r, h: .5 if m.startswith("ec") else 0, lambda m, r: 100 if m == "cma_grapes_global" else 400)
        ix = B.build(self.out(), now=self.now, source=s, log=quiet)
        self.assertEqual(len(ix["places"]), len(load("grid.json")["places"]))
        self.assertEqual(ix["days"][0], ["2026-12-26", 0, 24])
        self.assertEqual(len(ix["days"]), 8)
        with open(os.path.join(self.out(), "p", "58.json"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("NaN", text)
        p = json.loads(text)
        self.assertEqual((p["name"], len(p["now"]), len(p["now"]["ecmwf_ifs"])), ("גבעת שמואל", len(MODELS), HOURS))
        self.assertEqual(p["now"]["ecmwf_ifs"][30], 50)             # מאיות מ"מ
        self.assertIsNone(p["now"]["cma_grapes_global"][-1])
        self.assertEqual(set(p["prev"]), set(MODELS))
        self.assertNotIn("ims", p)
        self.assertEqual(len(ix["places"][0][4]), 8)
        self.assertTrue(all(len(x) == 4 for x in ix["places"][0][4]))
        self.assertEqual((ix["places"][0][5], ix["places"][0][6]), ([None] * 8, 118))     # ירושלים: אין תחזית רשמית, אזור האזהרות שלה

    def test_extra_point_takes_the_official_forecast_of_its_neighbour(self):
        extra = load("extra.json")[0]
        ims_city.fetch = lambda log=print: {"places": {str(extra[4]): {"d": [["2026-12-27", 9, 18, 1560, 3]], "h0": 1}}, "text": {}}
        ix = B.build(self.out(), now=self.now, source=FakeSource(utc(2026, 12, 26, 12), lambda m, r, h: 0), log=quiet)
        with open(os.path.join(self.out(), "p", f"{extra[0]}.json"), encoding="utf-8") as f:
            p = json.load(f)
        self.assertEqual(p["ims"]["of"], next(x[1] for x in load("grid.json")["places"] if x[0] == extra[4]))
        place = next(x for x in ix["places"] if x[0] == extra[0])
        self.assertEqual(place[5][:3], [None, [9, 18, 1560], None])

    def test_warnings_are_published_without_a_new_forecast(self):
        s = FakeSource(utc(2026, 12, 26, 12), lambda m, r, h: 0)
        ims_city.fetch = lambda log=print: {"places": {}, "text": {}}
        w = {"level": 2, "from": 1, "to": 2, "text": "אזהרה כתומה", "regions": [106]}
        read = lambda d: B.read_json(os.path.join(self.out(d), "warn.json"))  # noqa: E731
        ims_city.fetch_warnings = lambda log=print: []
        B.build(self.out(), now=self.now, source=s, log=quiet)
        self.assertEqual(read("out")["list"], [])
        ims_city.fetch_warnings = lambda log=print: [w]
        self.assertTrue(B.build(self.out("b"), last=self.out(), now=self.now + dt.timedelta(minutes=10), source=s, log=quiet) is None)
        self.assertEqual(read("b")["list"], [w])
        self.assertTrue(os.path.exists(os.path.join(self.out("b"), "p", "58.json")))      # כל שאר הקבצים מתפרסמים שוב כמו שהיו
        self.assertTrue(B.build(self.out("c"), last=self.out("b"), now=self.now + dt.timedelta(minutes=20), source=s, log=quiet) is None)
        self.assertFalse(os.path.exists(self.out("c")))
        ims_city.fetch_warnings = lambda log=print: None                                    # השירות לא עונה: נשארת השעה הישנה
        s.newest = utc(2026, 12, 26, 18)
        B.build(self.out("d"), last=self.out("b"), now=self.now + dt.timedelta(minutes=25), source=s, log=quiet)
        self.assertEqual(read("d"), read("b"))

    def test_nothing_new_writes_nothing(self):
        s = FakeSource(utc(2026, 12, 26, 12), lambda m, r, h: 0)
        ims_city.fetch = lambda log=print: {"places": {}, "text": {}}
        B.build(self.out(), now=self.now, source=s, log=quiet)
        later = self.now + dt.timedelta(minutes=20)
        self.assertTrue(B.build(self.out("b"), last=self.out(), now=later, source=s, log=quiet) is None)
        self.assertFalse(os.path.exists(self.out("b")))
        path = os.path.join(self.out(), "index.json")               # הנוסחה השתנתה: בונים שוב גם בלי ריצות חדשות
        with open(path, encoding="utf-8") as f:
            ix = json.load(f)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(ix, formula="אחרת"), f)
        self.assertEqual(B.build(self.out("f"), last=self.out(), now=later, source=s, log=quiet)["formula"], ix["formula"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(ix, f)
        s.newest = utc(2026, 12, 26, 18)
        self.assertIsNotNone(B.build(self.out("c"), last=self.out(), now=later, source=s, log=quiet))
        s.newest = utc(2026, 12, 26, 12)                            # אחרי חצות בונים מחדש גם בלי ריצה חדשה
        self.assertIsNotNone(B.build(self.out("e"), last=self.out(), now=self.now + dt.timedelta(hours=1), source=s, log=quiet))

    def test_accuracy_numbers_belong_to_the_formula(self):
        now, seed = Calib().id, load("proof.json")
        self.assertEqual(seed["formula"], now)                      # מי שמחליף נוסחה מחליף גם את מספרי הדיוק שלה
        s = FakeSource(utc(2026, 12, 26, 12), lambda m, r, h: 0)
        old, new, fresh = {"formula": "אחרת", "no": [9, 1]}, {"formula": now, "no": [9, 8]}, {"formula": now, "no": [9, 9]}
        for i, (last, out, want) in enumerate(((None, None, seed), (old, None, seed), ({"no": [9, 1]}, None, seed), (new, None, new), (new, fresh, fresh))):
            for name, x in ((f"last{i}", last), (f"out{i}", out)):
                os.makedirs(self.out(name))
                if x:
                    B.write_json(os.path.join(self.out(name), "proof.json"), x)
            self.assertEqual(B.build(self.out(f"out{i}"), last=self.out(f"last{i}"), now=self.now, source=s, log=quiet)["proof"], want)
            self.assertEqual(B.read_json(os.path.join(self.out(f"out{i}"), "proof.json")), want)

    def test_too_few_or_old_models_do_not_publish(self):
        s = FakeSource(utc(2026, 12, 26, 12), lambda m, r, h: 0, missing=list(MODELS)[:6])
        with self.assertRaises(SystemExit):
            B.build(self.out(), now=self.now, source=s, log=quiet)
        s = FakeSource(utc(2026, 12, 24, 12), lambda m, r, h: 0)
        with self.assertRaises(SystemExit):
            B.build(self.out(), now=self.now, source=s, log=quiet)
        self.assertFalse(os.path.exists(os.path.join(self.out(), "index.json")))

    def test_ims_outage_keeps_the_last_reading(self):
        s = FakeSource(utc(2026, 12, 26, 12), lambda m, r, h: 0)
        ims = {"places": {"58": {"d": [["2026-12-26", 1, 2, 1220, 3]], "h0": 1}}, "text": {"2026-12-26": ["שמש", "x"]}}
        ims_city.fetch = lambda log=print: ims
        B.build(self.out(), now=self.now, source=s, log=quiet)
        ims_city.fetch = lambda log=print: None
        s.newest = utc(2026, 12, 26, 18)
        ix = B.build(self.out("b"), last=self.out(), now=self.now + dt.timedelta(hours=5), source=s, log=quiet)
        self.assertEqual(ix["text"]["2026-12-26"][0], "שמש")
        s.newest = utc(2026, 12, 28, 0)
        ix = B.build(self.out("c"), last=self.out("b"), now=self.now + dt.timedelta(hours=31), source=s, log=quiet)
        self.assertEqual(ix["text"], {})                            # אחרי 30 שעות עדיף לא להציג

    def test_clock_change_days(self):
        days, _ = B.day_edges(utc(2027, 3, 24, 12))
        self.assertEqual([b - a for _, a, b in days][:4], [24, 24, 23, 24])       # 26.3.2027 בישראל: 23 שעות
        days, _ = B.day_edges(utc(2026, 10, 23, 12))
        self.assertEqual([b - a for _, a, b in days][:4], [24, 24, 25, 24])       # 25.10.2026: 25 שעות


class ImsTest(unittest.TestCase):
    def test_parse(self):
        hour = lambda h, t: {"forecast_time": f"2026-12-27 {h:02d}:00:00", "precise_temperature": t, "heat_stress": "11", "relative_humidity": "80",  # noqa: E731
                             "gust_speed": "20", "wind_speed": "9", "weather_code": "1560", "rain_chance": None, "rain": "0.44"}
        day = {"country": {"description": "גשם \n", "created": "2026-12-26 17:25:04"},
               "daily": {"minimum_temperature": "11", "maximum_temperature": "17", "weather_code": "1140", "maximum_uvi": None},
               "hourly": {"00:00": hour(0, "12.36"), "02:00": hour(2, "12")}}
        d = ims_city.parse({"data": {"info": {str(i): {"2026-12-27": day} for i in range(60)}}})
        p = d["places"]["7"]
        self.assertEqual(p["d"], [["2026-12-27", 11, 17, 1140, None]])
        self.assertEqual(p["h0"], hour_of(utc(2026, 12, 26, 22)))
        self.assertEqual((p["t"], p["pop"], p["mm"][0], p["code"][0]), ([12.4, None, 12], [None] * 3, .4, 1560))
        self.assertEqual(d["text"], {"2026-12-27": ["גשם", "2026-12-26 17:25:04"]})
        with self.assertRaises(ValueError):
            ims_city.parse({"data": {"info": {"1": {"2026-12-27": day}}}})


    def test_warnings(self):
        w = {"wid": "1", "severity_id": "4", "warning_type_id": "7", "valid_from": "2026-12-28 06:00:00", "valid_to": "2026-12-28 18:00:00",
             "full_he": " עדכון: אזהרה כתומה על הצפות  במישור החוף ", "groups": ["18"], "regions": ["106", "101"]}
        other = [dict(w, wid="2", warning_type_id="42"), dict(w, wid="3", groups=["17"]), dict(w, wid="4", severity_id="0")]
        d = {"data": {"full_warnings_data": {"2026-12-28": {"r-106": {x["wid"]: x for x in [w, *other]}, "r-101": {"1": w}}}}}
        self.assertEqual(ims_city.parse_warnings(d), [{"level": 2, "from": int(utc(2026, 12, 28, 4).timestamp()), "to": int(utc(2026, 12, 28, 16).timestamp()),
                                                      "text": "אזהרה כתומה על הצפות במישור החוף", "regions": [101, 106]}])
        self.assertEqual(ims_city.parse_warnings({"data": {"full_warnings_data": []}}), [])


class VerifyTest(unittest.TestCase):
    def setUp(self):
        self.now = utc(2026, 12, 26, 9)

    def truth(self, mm):
        """גשם רק בין 6 ל-12 בבוקר, בכל התחנות"""
        def f(t0, hours, log):
            v = np.zeros(hours)
            v[6:12] = mm / 6
            return {s: v.copy() for s in verify.STATIONS}
        return f

    def src(self, rain):
        s = FakeSource(None, rain)
        s.forget = quiet
        return s

    def test_hit_day(self):
        t0 = hour_of(verify.midnight(dt.date(2026, 12, 25)))
        s = self.src(lambda m, r, h: 2 if 6 <= h - t0 < 12 else 0)
        rows = verify.run([], 1, self.now, s, log=quiet, measured=self.truth(12))
        r, n = rows[0], len(verify.STATIONS)
        self.assertEqual((r["d"], r["mm"]), ("2026-12-25", [12, 12, 12, 3]))
        self.assertEqual(r["site"]["1"]["ans"][0], n)               # "צפוי" בבוקר, וירד
        self.assertEqual(r["site"]["1"]["ans"][5], 3 * n)           # "לא צפוי" בשאר היום, ויבש
        self.assertEqual(sum(r["site"]["1"]["ans"]), 4 * n)
        self.assertEqual(r["models"]["3"][0], [n, 0, 0, 3 * n, 12.0 * n, 12.0 * n, 0])
        self.assertEqual(sum(x[0][0] for x in r["area"].values()), n)
        self.assertEqual(r["size"]["2"][0], [n, 0])
        self.assertGreater(r["home"]["1"][0], 90)
        self.assertEqual({x[1] for x in s.reads}, {utc(2026, 12, 25 - k, 12) for k in range(1, 7)})     # הריצה של הערב שלפני

    def test_miss_and_false_alarm(self):
        t0 = hour_of(verify.midnight(dt.date(2026, 12, 25)))
        rows = verify.run([], 1, self.now, self.src(lambda m, r, h: 2 if 18 <= h - t0 < 24 else 0), log=quiet, measured=self.truth(12))
        n = len(verify.STATIONS)
        a = rows[0]["site"]["1"]["ans"]
        self.assertEqual((a[0], a[1]), (0, n))
        self.assertEqual(rows[0]["models"]["1"][0][:4], [0, n, n, 2 * n])

    def test_only_missing_days_and_outage(self):
        s = self.src(lambda m, r, h: 0)
        rows = verify.run([], 3, self.now, s, log=quiet, measured=self.truth(0))
        self.assertEqual([r["d"] for r in rows], ["2026-12-23", "2026-12-24", "2026-12-25"])
        s.reads.clear()
        self.assertEqual(verify.run(rows, 3, self.now, s, log=quiet, measured=self.truth(0)), rows)
        self.assertEqual(s.reads, [])
        self.assertEqual(verify.run([], 3, self.now, s, log=quiet, measured=lambda *a: None), [])
        k = verify.summary(rows, "ab")
        self.assertEqual(k["formula"], "ab")
        self.assertEqual((k["from"], k["to"], k["no"]), ("2026-12-23", "2026-12-25", [3 * 3 * 4 * len(verify.STATIONS)] * 2))

    def test_measurements_survive_a_service_that_misses_a_call(self):
        calls, waits, day = [], [], utc(2026, 12, 25)

        class Reply:
            def __init__(self, ids):
                self.ids = ids

            def raise_for_status(self):
                pass

            def json(self):
                return {"data": {"records": [{"sid": s, "date": f"{day + dt.timedelta(minutes=10 * k):%d/%m/%Y %H:%M}", "Rain": 0.1 if k < 6 else 0}
                                             for s in self.ids for k in range(144)]}}

        def get(url, answers=3, **kw):
            calls.append(url)
            if calls.count(url) < answers:
                raise verify.requests.ConnectionError("לא עונה")
            return Reply(url.split("time_range/")[1].split("/")[0].split("&"))
        with mock.patch.object(verify.time, "sleep", waits.append):
            with mock.patch.object(verify.requests, "get", get):
                mm = verify.rain(day, 24, quiet)
            self.assertEqual((set(mm), {round(v[0], 2) for v in mm.values()}, {v[1:].sum() for v in mm.values()}), (set(verify.STATIONS), {.6}, {0}))
            self.assertEqual(sorted(waits), [3] * 5 + [10] * 5)
            calls.clear()
            with mock.patch.object(verify.requests, "get", lambda url, **kw: get(url, answers=99)):
                self.assertIsNone(verify.rain(day, 24, quiet))
            self.assertEqual(max(calls.count(u) for u in calls), 3)

    def test_official_forecast_is_kept_once_every_evening(self):
        class Store:
            def __init__(self):
                self.docs = {}

            def get(self, path):
                return self.docs.get(path)

            def write(self, path, data):
                return path, data

            def commit(self, writes, timeout=None):
                self.docs.update(writes)

        def ims(at, places=("84", "1", "31")):
            p = {"d": [["2026-12-27", 9, 18, 1560, 3]], "h0": 5, "code": [1560], "pop": [40], "mm": [.4], "t": [12]}
            with open(path, "w") as f:
                json.dump({"at": int(at.timestamp()), "places": {k: p for k in places}, "text": {}}, f)
        with tempfile.TemporaryDirectory() as d:
            path, s, day = os.path.join(d, "ims.json"), Store(), utc(2026, 12, 27)
            keep = lambda now: verify.keep_official(s, path, now, log=quiet)
            self.assertFalse(keep(day.replace(hour=17)))                             # אין קובץ
            ims(day.replace(hour=15))
            self.assertFalse(keep(day.replace(hour=15, minute=30)))                  # 17:30, עוד לא ערב
            self.assertFalse(keep(day.replace(hour=16, minute=30)))                  # ערב, אבל הקריאה מ-17:00
            ims(day.replace(hour=16, minute=20))
            self.assertTrue(keep(day.replace(hour=16, minute=30)))
            self.assertFalse(keep(day.replace(hour=18)))                             # כבר נרשם היום
        self.assertEqual(list(s.docs), ["official/2026-12-27"])
        got = json.loads(gzip.decompress(s.docs["official/2026-12-27"]["gz"]))
        self.assertEqual(set(got), set(verify.STATIONS))
        self.assertEqual({k: got["23"][k] for k in ("of", "code", "pop", "mm", "h0")}, {"of": 1, "code": [1560], "pop": [40], "mm": [.4], "h0": 5})     # ירושלים
        self.assertLess(got["23"]["km"], 10)
        self.assertEqual(got["178"]["of"], 84)                                      # חוף תל אביב

    def test_rows_follow_the_model_list(self):
        old = ["gone"] + list(MODELS)[1:]
        r = {"models": {"1": [[i] for i in range(10)]}, "area": {"x": [[i] for i in range(10)]}, "size": {"0": [[i] for i in range(10)]}}
        new = verify.reorder([json.loads(json.dumps(r))], old)[0]
        self.assertEqual((new["models"]["1"][0], new["models"]["1"][3], new["area"]["x"][0]), (None, [3], [0] * 4))


class GridTest(unittest.TestCase):
    def test_every_place_has_every_model(self):
        g = load("grid.json")
        self.assertEqual(set(g["idx"]), set(MODELS))
        for m in MODELS:
            ny, nx = MODELS[m]["shape"]
            for p in g["places"]:
                y, x = g["idx"][m][f"p{p[0]}"]
                self.assertTrue(0 <= y < ny and 0 <= x < nx)
            for s in verify.STATIONS:
                self.assertIn(f"s{s}", g["idx"][m])


if __name__ == "__main__":
    unittest.main()
