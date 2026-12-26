"""5.0: ההגדרות של המדד הרשמי"""
import os
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rainbot import scorecard as sc  # noqa: E402
from rainbot.config import TZ  # noqa: E402

T0 = datetime(2026, 12, 20, 10, 0, tzinfo=TZ)


def rows(wet, sent=(), live=(), step=5):
    """wet: דקות רטובות. sent: {דקה: (שלב, eta, סיבה)}. live: {דקה: סוג}"""
    out = []
    sent, live = dict(sent), dict(live)
    for m in range(0, 241, step):
        t = T0 + timedelta(minutes=m)
        r = {"t": t.isoformat(), "radar": t.isoformat(), "stage": None,
             "ims_cmp": {"ims": {"ft": int(t.timestamp()), "at": any(a <= m < b for a, b in wet)}}}
        if m in sent:
            st, mid, why = sent[m]
            r.update(sent=True, stage=st, sent_why=why, eta=[mid, mid], eta_mid=mid)
        if m in live:
            r["live"] = live[m]
        out.append(r)
    return out


def report(m, kind="rain", **k):
    return {"t": (T0 + timedelta(minutes=m)).isoformat(), "kind": kind, **k}


class Definitions(unittest.TestCase):
    def test_wave_warned_and_error(self):
        r = sc.score(rows([(60, 90)], {30: ("early", 25, "first")}), [])
        self.assertEqual((r["waves"], r["warned"], r["false"]), (1, 1, 0))
        self.assertEqual((r["cards"][0]["lead"], r["cards"][0]["err1"]), (30, 5))

    def test_short_dry_gap_is_same_wave(self):
        self.assertEqual(sc.score(rows([(60, 90), (105, 120)]), [])["waves"], 1)
        self.assertEqual(sc.score(rows([(60, 90), (125, 140)]), [])["waves"], 2)

    def test_report_sets_time_and_undone_ignored(self):
        r = sc.score(rows([(60, 90)]), [report(55), report(180, undone=True)])
        self.assertEqual([c["t"][11:16] for c in r["cards"]], ["10:55"])

    def test_dry_report_cancels_radar_onset(self):
        self.assertEqual(sc.score(rows([(60, 65)]), [report(70, "dry")])["waves"], 0)

    def test_false_alert(self):
        r = sc.score(rows([], {30: ("early", 25, "first")}), [])
        self.assertEqual((r["alerts"], r["false"]), (1, 1))

    def test_repeat_now(self):
        now = lambda why: ("now", 0, why)
        self.assertEqual(sc.score(rows([(60, 120)], {60: now("first"), 90: now("new_wave")}), [])["repeats"], 1)
        self.assertEqual(sc.score(rows([(60, 120)], {60: now("first"), 90: now("intensify")}), [])["repeats"], 0)
        self.assertEqual(sc.score(rows([(60, 70), (110, 120)], {60: now("first"), 115: now("new_wave")}),
                                  [])["repeats"], 0)

    def test_wrong_cancel(self):
        self.assertEqual(sc.score(rows([(60, 90)], live={40: "cancel"}), [])["wrong_cancels"], 1)
        self.assertEqual(sc.score(rows([], live={40: "cancel"}), [])["wrong_cancels"], 0)


if __name__ == "__main__":
    unittest.main()
