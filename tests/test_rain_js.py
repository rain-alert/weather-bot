"""הדפדפן (docs/rain.js) והמנוע (outlook/calib.py) חייבים לתת אותה תשובה לאותם נתונים"""
import json
import os
import shutil
import subprocess
import unittest

import numpy as np

from outlook.calib import Calib

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
RUN = """
const Rain = require(process.argv[1]); let s = ''; process.stdin.on('data', d => s += d).on('end', () => {
  const {cal, cases} = JSON.parse(s); Rain.use(cal);
  console.log(JSON.stringify(cases.map(c => { const r = Rain.ask(c.mm, c.a, c.b, {prev: c.prev, daysAhead: c.days}); return r; })));
});"""


def node(cases, cal):
    r = subprocess.run(["node", "-e", RUN, os.path.join(ROOT, "docs", "rain.js")], input=json.dumps({"cal": cal.d, "cases": cases}),
                       capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr[-800:])
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "אין node")
class RainJsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cal = Calib()
        rng = np.random.default_rng(5)
        cls.cases = []
        for _ in range(400):
            M = np.zeros((10, 60))
            if rng.random() > .1:
                c, w = rng.integers(0, 60), rng.integers(1, 9)
                for i in range(10):
                    if rng.random() < rng.choice([.2, .5, .9, 1]):
                        h = np.arange(60)
                        M[i] = np.round(rng.gamma(.7, 2.5) * np.exp(-((h - c - rng.normal(0, 3)) / w) ** 2), 2)
            for i in rng.choice(10, rng.integers(0, 7), False):
                M[i, rng.integers(10, 60):] = np.nan
            a = int(rng.integers(0, 58))
            b = int(min(60, a + rng.integers(1, 25)))
            enc = lambda X: {f"m{i}": [None if np.isnan(x) else int(round(x * 100)) for x in X[i]] for i in range(10)}  # noqa: E731
            cls.cases.append(dict(M=M, mm=enc(M), prev=enc(np.roll(M, 3, 1)), a=a, b=b, days=int(rng.integers(0, 7))))
        cls.got = node([{k: v for k, v in c.items() if k != "M"} for c in cls.cases], cls.cal)

    def test_same_answer(self):
        kinds = set()
        for c, g in zip(self.cases, self.got):
            f = self.cal.features(c["M"], c["a"], c["b"])
            p = self.cal.chance(f)
            kinds.add(g["answer"])
            self.assertEqual(g["n"], f["n"])
            self.assertEqual(g["answer"], self.cal.answer(p))
            if p is None:
                continue
            self.assertAlmostEqual(g["p"], p, 6)
            q, e = self.cal.amount(f), self.cal.exceed(f, p)
            self.assertEqual(set(g["q"]), set(q))
            for k in q:
                self.assertAlmostEqual(g["q"][k], q[k], 5)
            for k in e:
                self.assertAlmostEqual(g["ex"][k], e[k], 6)
            for x, y in zip(g["hours"], self.cal.hourly(c["M"], c["a"], c["b"])):
                self.assertEqual(x["p"] is None, y is None)
                if y is not None:
                    self.assertAlmostEqual(x["p"], y, 6)
        self.assertEqual(kinds, {"yes", "no", "maybe", None})

    def test_same_numbers(self):
        """המספרים של הנוסחה כתובים גם בדף עצמו. הם חייבים להיות זהים למנוע"""
        js = "console.log(JSON.stringify(require(process.argv[1]).cal))"
        r = subprocess.run(["node", "-e", js, os.path.join(ROOT, "docs", "rain.js")], capture_output=True, text=True, timeout=30)
        self.assertEqual(json.loads(r.stdout), self.cal.d)

    def test_more_rain_never_lowers_the_chance(self):
        """יותר גשם במודל אחד, או חלון שמכיל את הקודם, אף פעם לא מורידים את הסיכוי"""
        rng = np.random.default_rng(7)
        for c in self.cases:
            f = self.cal.features(c["M"], c["a"], c["b"])
            if self.cal.chance(f) is None:
                continue
            more = c["M"].copy()
            more[f["who"][int(rng.integers(0, f["n"]))], int(rng.integers(c["a"], c["b"]))] += float(rng.gamma(.7, 2))
            self.assertGreaterEqual(self.cal.chance(self.cal.features(more, c["a"], c["b"])), self.cal.chance(f) - 1e-9)
            wide = self.cal.features(c["M"], max(0, c["a"] - 2), c["b"])
            if wide["who"] == f["who"]:
                self.assertGreaterEqual(self.cal.chance(wide), self.cal.chance(f) - 1e-9)

    def test_shape_of_the_answer(self):
        for c, g in zip(self.cases, self.got):
            if g["p"] is None:
                continue
            self.assertEqual(len(g["hours"]), c["b"] - c["a"])
            self.assertEqual(len(g["models"]), 10)
            self.assertEqual(sum(m["mm"] is not None for m in g["models"]), g["n"])
            for x, y in g["spans"]:
                self.assertTrue(c["a"] <= x < y <= c["b"])
            self.assertIn(g["agree"]["level"], ("high", "most", "split"))
            if g["answer"] == "maybe":
                self.assertEqual(g["doubt"], "high")
            if g["change"] and g["change"]["answer"] != g["answer"]:
                self.assertTrue(g["change"]["big"])

    def test_words(self):
        js = """const R = require(process.argv[1]), CAL = {yes: .7, no: .1}; console.log(JSON.stringify([
          [0, .049, .05, .1, .11, .5, .69, .7, .93, .95, 1].map(R.use(CAL).pct),
          [[.1, .3, .6], [.2, 2, 6.4], [3.2, 9, 17.6], [8, 24, 52], [4.4, 4.4, 4.4]].map(([a, b, c]) => { const q = {'0.1': a, '0.5': b, '0.9': c}; return [R.range(q), R.middle(q)]; })]))"""
        a, b = json.loads(subprocess.run(["node", "-e", js, os.path.join(ROOT, "docs", "rain.js")], capture_output=True, text=True, timeout=30).stdout)
        # 11% ו-69% הם עוד אי-ודאות, ולכן לא מתעגלים ל-10% (לא צפוי) ול-70% (צפוי)
        self.assertEqual(a, ["פחות מ-5%", "פחות מ-5%", "5%", "10%", "15%", "50%", "65%", "70%", "95%", "מעל 95%", "מעל 95%"])
        self.assertEqual(b, [["פחות ממ״מ אחד", "פחות ממ״מ"], ["עד 6 מ״מ", "2 מ״מ"], ["3 עד 18 מ״מ", "9 מ״מ"], ["8 עד 50 מ״מ", "25 מ״מ"], ["בערך 4 מ״מ", "4 מ״מ"]])


if __name__ == "__main__":
    unittest.main()
