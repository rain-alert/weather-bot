"""5.0, שלב 4: מנוע הצל (shadow.py) לא שולח, לא משנה, ולא מפיל. בלי רשת."""
import copy
import os
import sys
import unittest
import unittest.mock
from datetime import datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rainbot import shadow, thresholds  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=TZ)
M = {"vx": 40.0, "vy": 0.0, "speed": 40.0, "quality": 0.8, "consistent": True}


def at(m):
    return T0 + timedelta(minutes=m)


def blob(x, dbz=32.0):
    f = np.zeros(XX.shape, np.float32)
    f[np.hypot(XX - x, YY) <= 5.0] = dbz
    return f


def frames(end_x, n=7, step=5):
    """תא שנע מזרחה ב-40 קמ"ש, תמונה כל 5 דקות"""
    return {int(at(-step * k).timestamp()): blob(end_x - 40.0 / 60 * step * k) for k in range(n)}


def res(stage=None, **kw):
    r = {"stage": stage, "src": "system" if stage else None, "eta": (20, 40) if stage else None,
         "eta_mid": 30 if stage else None, "score": 3 if stage else 0, "min_score": 3, "boost": None, "motion": M,
         "nowcast": {"p": 0.9}, "diag": {}, "peak_dbz": 30.0, "thr_sig": {}, "cell": None}
    return dict(r, **kw)


def cell(p, popup=False):
    return res("imminent", src="cell", eta=(10, 18), eta_mid=14, nowcast={"p": p}, cell={"n": 3, "popup": popup})


class ShadowTests(unittest.TestCase):
    def setUp(self):
        self.st = {"learn": {"user": []}, "last_alert": None}

    def go(self, r, m=0, fr=None):
        return shadow.step(self.st, r, fr or {}, at(m), at(m + 8), 8.0)

    def test_nothing_outside_its_own_key_changes(self):
        r, before = cell(0.9), copy.deepcopy(self.st)
        r0 = copy.deepcopy(r)
        self.go(r, fr=frames(-15))
        self.assertEqual({k: v for k, v in self.st.items() if k != "shadow"}, before)
        self.assertEqual(r, r0)

    def test_same_frame_once(self):
        self.assertTrue(self.go(cell(0.9))["sent"])
        self.assertIsNone(self.go(cell(0.9)))

    def test_cell_seen_only_in_five_minute_frames(self):
        out = self.go(res(), fr=frames(-15))
        self.assertEqual((out["src"], out["sent"], out["by"]), ("cell", True, ["cell5"]))
        self.assertIsNone(self.go(res(), m=5, fr=None))

    def test_gap_in_the_frames_stops_the_run(self):
        fr = frames(-15)
        fr.pop(int(at(-10).timestamp()))
        self.assertIsNone(shadow.five(fr))

    def test_unlikely_cell_waits_for_a_second_frame(self):
        a, b = self.go(cell(0.05)), self.go(cell(0.05), m=5)
        self.assertEqual((a.get("sent"), a["why"]), (None, "confirm"))
        self.assertTrue(b["sent"])

    def test_popup_and_likely_cells_do_not_wait(self):
        self.assertTrue(self.go(cell(0.05, popup=True))["sent"])
        self.st.pop("shadow")
        self.assertTrue(self.go(cell(0.4))["sent"])

    def test_range_only_for_far_rain(self):
        self.assertIsNone(shadow.eta_range(20, 8))
        self.assertEqual(shadow.eta_range(48, 8), [28, 60])
        self.assertEqual(shadow.eta_range(68, 8), [40, 80])

    def test_threshold_moves_once_a_day_and_only_for_a_clear_gain(self):
        k, cur = "nearby_dbz", thresholds.DEFAULTS["nearby_dbz"]
        pos = [{"t": "a", "v": 34.0, "y": 1}] * 4
        self.st["learn"]["thr"] = {"cases": {k: pos + [{"t": "b", "v": cur + 0.5, "y": 0}] * 5}}
        sh = {}
        self.assertEqual(shadow.step_thresholds(sh, self.st, at(0))[k], cur + 1)
        self.assertEqual(shadow.step_thresholds(sh, self.st, at(600))[k], cur + 1)
        weak = {"learn": {"thr": {"cases": {k: pos + [{"t": "b", "v": 30.0, "y": 0}] * 2 + [{"t": "b", "v": cur + 0.5, "y": 0}]}}}}
        with unittest.mock.patch.object(shadow.thresholds, "best", return_value=cur + 1):
            self.assertEqual(shadow.step_thresholds({}, weak, at(0))[k], cur)

    def test_error_does_not_stop_the_bot(self):
        self.assertIsNone(shadow.safe_step(self.st, {"broken": 1}, {}, at(0), at(8)))


if __name__ == "__main__":
    unittest.main()
