"""5.0: הגיבוי מלא: מספיק כדי לשחזר את כל מה שנלמד. 5.4: הוא נשמר רק במסד הפרטי"""
import os
import sys
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rainbot import learn, storage, thresholds  # noqa: E402


def full_state():
    return {"learn": {"params": {"system": {"eta_scale": 0.97, "spread": 1.6, "n": 60, "bb": {"m": 1.16}}},
                      "samples": [{"m": "2026-12-17T01:00:00+02:00", "src": "system", "obs": 30, "raw": 25}],
                      "events": [{"onset": "2026-12-17T01:25+02:00", "alert_lead": 89}], "false_alarms": 7,
                      "misses": 3, "verify": [{"f": 0.9, "a": 0, "q": 0.6}], "user_false": 2, "repaired": 5,
                      "user": [{"t": "2026-12-17T01:25:00+02:00", "kind": "rain"}],
                      "cards": [{"onset": "2026-12-17T01:25+02:00", "res": "hit", "lead": 89}],
                      "spread_vote": {"system": {"d": 1, "onset": "2026-12-17T01:25+02:00"}},
                      "reported": "2026-12-17T01:25+02:00",
                      "thr": {"values": {"nearby_dbz": 30.0, "solo_p": 0.45}, "last_neg": {}, "changes": [],
                              "cases": {"nearby_dbz": [{"t": "2026-12-17T01:25+02:00", "v": 31, "y": 1}],
                                        "solo_p": []}}}}


class Backup(unittest.TestCase):
    def restore(self, learning):
        st = {}
        self.assertTrue(learn.restore(st, {"learning": learning}))
        return st

    def test_round_trip_keeps_everything(self):
        old = full_state()
        new = self.restore(learn.public(old))
        for k in learn.BACKUP_KEYS:
            self.assertEqual(new["learn"][k], old["learn"][k], k)
        self.assertEqual(thresholds.current(new), thresholds.current(old))
        self.assertEqual(new["learn"]["thr"]["cases"], old["learn"]["thr"]["cases"])
        self.assertEqual(learn.params(new), learn.params(old))

    def test_old_backup_is_not_repaired_again(self):
        saved = learn.public(full_state())
        for k in ("repaired", "cards", "spread_vote", "reported"):
            saved.pop(k)
        self.assertEqual(self.restore(saved)["learn"]["repaired"], 5)

    def test_nothing_learned(self):
        self.assertIsNone(learn.public({}))
        self.assertIsNone(storage.backup({}, datetime(2026, 12, 28)))     # מצב ריק לא דורס גיבוי קיים

    def test_never_overwrites_what_was_learned(self):
        st = full_state()
        self.assertFalse(learn.restore(st, {"learning": {"params": {"system": {}}}}))
        for bad in (None, {}, {"learning": None}, {"learning": {}}, []):
            self.assertFalse(learn.restore({}, bad))


if __name__ == "__main__":
    unittest.main()
