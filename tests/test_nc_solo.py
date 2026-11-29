"""29.11: חיזוי לנקודה בטוח (80%+ מהתרחישים) מספיק להתראה גם בציון נמוך. בלי רשת"""
import unittest
from datetime import datetime

from rainbot import alerts, config


def res(p, score=1, stage="early"):
    return {"stage": stage, "src": "system", "score": score, "min_score": config.MIN_SCORE_SYSTEM,
            "eta": (22, 53), "eta_mid": 37, "checks": {}, "watch": None,
            "nowcast": {"p": p, "eta": (22, 53), "eta_mid": 37}}


class NowcastSolo(unittest.TestCase):
    T = datetime(2026, 11, 29, 17, 50, tzinfo=config.TZ)

    def test_confident_nowcast_qualifies(self):
        r = alerts.apply_sources(res(1.0), None, None, self.T)
        self.assertTrue(alerts.qualifies(r))
        self.assertEqual(r["boost"], "nowcast")

    def test_unsure_nowcast_does_not(self):
        r = alerts.apply_sources(res(0.57), None, None, self.T)
        self.assertFalse(alerts.qualifies(r))

    def test_score_zero_does_not(self):
        r = alerts.apply_sources(res(1.0, score=0), None, None, self.T)
        self.assertFalse(alerts.qualifies(r))


if __name__ == "__main__":
    unittest.main()
