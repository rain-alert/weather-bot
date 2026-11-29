"""בדיקות ללקחים מהגשם של 29.11 (3.3-beta). בלי רשת"""
import os
import sys
import unittest
from datetime import datetime

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, analysis, config, messages  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402

T0 = 1_764_400_000
TIMES = [T0 + 600 * k for k in range(4)]
RT = datetime.fromtimestamp(TIMES[-1], TZ)


def cell(cx, cy, dbz=43.0, r=5.0):
    return np.where((XX - cx) ** 2 + (YY - cy) ** 2 <= r * r, dbz, 0.0).astype(np.float32)


class NearHeavyTests(unittest.TestCase):
    def test_heavy_rain_7km_away_without_motion_alerts(self):
        # 29.11 17:30: 43 dBZ במרחק 7 ק"מ, כמעט בלי תנועה, ואף שלב
        fields = [cell(9.0, 0.0) for _ in TIMES]
        res = analysis.analyze(fields, TIMES)
        alerts.apply_sources(res, None, None, RT)
        self.assertEqual(res["stage"], "imminent")
        self.assertTrue(res.get("near_heavy"))
        self.assertTrue(alerts.qualifies(res))
        msg = messages.build_message(res, RT, RT, None, "first")
        self.assertIn("גשם חזק ממש קרוב", msg)

    def test_weak_rain_7km_away_does_not_alert(self):
        fields = [cell(9.0, 0.0, dbz=25.0) for _ in TIMES]
        res = analysis.analyze(fields, TIMES)
        alerts.apply_sources(res, None, None, RT)
        self.assertFalse(alerts.qualifies(res) and res.get("near_heavy"))

    def test_heavy_rain_far_away_does_not_trigger_near_heavy(self):
        fields = [cell(24.0, 0.0) for _ in TIMES]
        res = analysis.analyze(fields, TIMES)
        self.assertFalse(res.get("near_heavy"))


class RadarDefaultsTests(unittest.TestCase):
    def test_ims_is_primary_and_version(self):
        self.assertEqual(config.RADAR_PRIMARY, "ims")
        self.assertEqual(config.VERSION, "3.3-beta")
        self.assertLess(config.STORM_TAIL_MIN, 1.0)


if __name__ == "__main__":
    unittest.main()
