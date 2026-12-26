"""בטא 3.5.1: זמן הגעה = ממוצע הדיסקה והחיזוי לנקודה, כיול לפי מרחק רק מדיווחי "גשם\""""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from rainbot import learn  # noqa: E402
from rainbot.config import TZ, VERSION  # noqa: E402

T = datetime(2026, 12, 4, 5, 48, tzinfo=TZ)


def iso(t):
    return t.isoformat(timespec="seconds")


def res(mid=40, blend=None, src="system", **kw):
    r = {"stage": "early", "src": src, "eta": (mid - 10, mid + 10), "eta_mid": mid, "nowcast": None,
         "cell": None}
    if blend is not None:
        r["eta_blend"] = blend
    r.update(kw)
    return r


def samples(braw, obs, n, t0, rep=True, meth="blend"):
    out = []
    for k in range(n):
        s = {"m": iso(t0 + timedelta(minutes=k)), "src": "system", "obs": obs, "pred": braw, "raw": 50,
             "braw": braw, "err": obs - braw, "inside": True, "meth": meth}
        if rep:
            s["rep"] = True
        out.append(s)
    return out


class BlendTests(unittest.TestCase):
    def test_version(self):
        self.assertRegex(VERSION, r"^\d+\.\d+(\.\d+)?-beta$")

    def test_system_uses_blend_unscaled(self):
        r = res(mid=50, blend=36.0)
        learn.apply(r, {})
        self.assertEqual(r["eta_method"], "blend")
        self.assertEqual(r["eta_mid"], 36)
        self.assertEqual(r["eta_mid_raw"], 50)
        self.assertEqual(r["eta"], (29, 43))          # הטווח זז באותו יחס
        self.assertEqual(r["learn_scale"], 1.0)

    def test_blend_can_make_imminent(self):
        r = res(mid=30, blend=8.0)
        learn.apply(r, {})
        self.assertEqual(r["stage"], "imminent")

    def test_no_blend_keeps_old_path(self):
        r = res(mid=40)
        learn.apply(r, {})
        self.assertNotIn("eta_method", r)
        self.assertEqual(r["learn_scale"], round(learn.scale_for(learn.params({})["system"], 40), 3))

    def test_cell_edge_off(self):
        r = res(mid=40, src="cell", eta_edge=12.0)
        learn.apply(r, {})
        self.assertNotEqual(r.get("eta_method"), "edge")
        self.assertEqual(r["eta_mid"], 40)

    def test_record_keeps_blend_base(self):
        st = {}
        r = res(mid=50, blend=36.0)
        learn.apply(r, st)
        e = learn.record(st, r, T, False)
        self.assertEqual(e["meth"], "blend")
        self.assertEqual(e["braw"], 36.0)
        self.assertEqual(e["lead"], 36)

    def test_bb_learned_only_from_reports(self):
        # מכ"ם עד 4 ק"מ (בלי דיווח) לא משנה את הכיול, גם כשהוא אומר "מוקדם יותר"
        lr = {"samples": samples(30, 22, 12, T, rep=False), "params": {}, "verify": []}
        learn._refit(lr, update_spread=False)
        self.assertEqual(learn.params({"learn": lr})["system"]["bb"], {})
        self.assertEqual(learn.blend_scale({"learn": lr}, 30), 1.0)
        # דיווחי "גשם": הגשם הגיע מאוחר מהממוצע -> הכיול עולה
        lr = {"samples": samples(30, 39, 12, T), "params": {}, "verify": []}
        learn._refit(lr, update_spread=False)
        bb = learn.params({"learn": lr})["system"]["bb"]
        self.assertGreater(bb["m"], 1.0)
        self.assertLess(bb["m"], 1.3)                 # מכווץ לכיוון 1
        r = res(mid=50, blend=30.0)
        learn.apply(r, {"learn": lr})
        self.assertEqual(r["learn_scale"], round(bb["m"], 3))
        self.assertGreater(r["eta_mid"], 30)

    def test_bb_ignores_old_method(self):
        lr = {"samples": samples(30, 39, 12, T, meth=None), "params": {}, "verify": []}
        learn._refit(lr, update_spread=False)
        self.assertEqual(learn.params({"learn": lr})["system"]["bb"], {})


if __name__ == "__main__":
    unittest.main()
