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


def cell(cx, cy, dbz=30.0, r=5.0):
    return np.where((XX - cx) ** 2 + (YY - cy) ** 2 <= r * r, dbz, 0.0).astype(np.float32)


class NearHeavyTests(unittest.TestCase):
    def test_rain_hovering_nearby_alerts(self):
        # 29.11 15:50-17:20: 23-40 dBZ במרחק 5-14 ק"מ, בלי תנועה עקבית, ואף שלב
        fields = [cell(9.0, 0.0) for _ in TIMES]
        res = analysis.analyze(fields, TIMES)
        alerts.apply_sources(res, None, None, RT)
        self.assertEqual(res["stage"], "early")
        self.assertTrue(res.get("nearby"))
        self.assertTrue(alerts.qualifies(res))
        msg = messages.build_message(res, RT, RT, None, "first")
        self.assertIn("גשם באזור", msg)
        self.assertIn("עלול להגיע", msg)

    def test_weak_rain_nearby_does_not_alert(self):
        fields = [cell(9.0, 0.0, dbz=20.0) for _ in TIMES]
        res = analysis.analyze(fields, TIMES)
        self.assertFalse(res.get("nearby"))

    def test_one_frame_is_not_enough(self):
        fields = [cell(30.0, 0.0) for _ in TIMES[:-1]] + [cell(9.0, 0.0)]
        res = analysis.analyze(fields, TIMES)
        self.assertFalse(res.get("nearby"))

    def test_rain_far_away_is_not_nearby(self):
        fields = [cell(24.0, 0.0) for _ in TIMES]
        res = analysis.analyze(fields, TIMES)
        self.assertFalse(res.get("nearby"))


class RadarDefaultsTests(unittest.TestCase):
    def test_ims_is_primary_and_version(self):
        self.assertEqual(config.RADAR_PRIMARY, "ims")
        self.assertRegex(config.VERSION, r"^\d+\.\d+(\.\d+)?-beta$")
        self.assertLess(config.STORM_TAIL_MIN, 1.0)


if __name__ == "__main__":
    unittest.main()
