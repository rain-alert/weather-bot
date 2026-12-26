"""5.0: ההצלחות המוכחות. הלוגים החיים של 29.11-26.12 רצים דרך הקוד הנוכחי, וכל גל שגרסה 4.2 הזהירה לפניו חייב
לקבל התראה לא מאוחרת יותר, וההודעה האחרונה לפניו לא פחות מדויקת. golden_42.json = מה ש-4.2 נתנה באותה הרצה"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
DATA = os.path.join(ROOT, "scripts", "data")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from rainbot import scorecard  # noqa: E402
from replay_full import load  # noqa: E402

PROTECTED = ["2026-11-30T19:34", "2026-12-02T01:35", "2026-12-02T04:45", "2026-12-02T21:59", "2026-12-04T14:01",
             "2026-12-05T09:15", "2026-12-05T19:28", "2026-12-06T16:44", "2026-12-07T01:38",
             "2026-12-09T08:45", "2026-12-09T13:04", "2026-12-09T13:59", "2026-12-09T16:33", "2026-12-09T23:34",
             "2026-12-14T03:10", "2026-12-14T05:50", "2026-12-17T01:25"]


def run_replay():
    rows, learned = os.path.join(DATA, "live_rows.json.gz"), os.path.join(DATA, "live_learning.json.gz")
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "new.json")
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "replay_full.py"), ROOT, rows, learned, out],
                       check=True, stdout=subprocess.DEVNULL)
        msgs = load(out)["messages"]
    return msgs, scorecard.score(load(rows), load(learned)["learning"]["user"], msgs=scorecard.replayed(msgs))


class ProtectedSuccesses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.msgs, cls.res = run_replay()
        with open(os.path.join(DATA, "golden_42.json")) as f:
            cls.gold = json.load(f)

    def _card(self, cards, t):
        t = datetime.fromisoformat(t + "+02:00")
        near = [c for c in cards if abs(datetime.fromisoformat(c["t"]) - t) <= timedelta(minutes=10)]
        return near[0] if near else None

    def test_protected_waves(self):
        """ההצלחות ברשימה: ההתראה הראשונה לא מאוחרת, והשעה האחרונה שנאמרה לא פחות מדויקת"""
        for t in PROTECTED:
            with self.subTest(wave=t):
                old = self.gold["protected"][t]
                new = scorecard.before(scorecard.replayed(self.msgs), datetime.fromisoformat(t + "+02:00"))
                self.assertIsNotNone(new["lead"], "ההתראה נעלמה")
                self.assertGreaterEqual(new["lead"], old["lead"])
                if old["err2"] is not None:
                    self.assertLessEqual(abs(new["err2"]), max(10, abs(old["err2"])))

    def test_no_wave_lost(self):
        """שום גל שהוזהר ב-4.2 לא נשאר בלי התראה"""
        lost = [c["t"] for c in self.gold["cards"] if c["lead"] is not None
                and (self._card(self.res["cards"], c["t"][:16]) or {}).get("lead") is None]
        self.assertEqual(lost, [])

    def test_clean_messages(self):
        """5.0, שלב 3: כפילויות וביטולים שגויים לא חוזרים (ב-4.2 היו 30 ו-7 על אותם לוגים)"""
        self.assertLessEqual(self.res["repeats"], 11)
        self.assertLessEqual(self.res["wrong_cancels"], 2)

    def test_totals_not_worse(self):
        for k in ("false", "repeats", "wrong_cancels", "messages"):
            self.assertLessEqual(self.res[k], self.gold[k], k)


if __name__ == "__main__":
    unittest.main()
