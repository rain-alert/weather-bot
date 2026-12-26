"""5.0: המדד הרשמי (rainbot/scorecard.py) על לוגים חיים או על הרצות חוזרות.

    python scripts/scorecard.py rows.json[.gz] status.json                      לפי גרסאות, מה שנשלח בפועל
    python scripts/scorecard.py rows.json status.json --replay a.json b.json    פלטים של replay_full.py, זה מול זה
    ... --start 2026-12-10T23:33 --end 2026-12-18T22:00 [-v]                    תקופה אחת, וכרטיס לכל גל
"""
import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rainbot import scorecard as sc  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from replay_full import load  # noqa: E402

ERAS = [("3.2-3.3", "2026-11-29T00:00", "2026-12-02T19:05"), ("3.3-3.6", "2026-12-02T19:05", "2026-12-07T01:49"),
        ("4.0-4.1.3", "2026-12-07T01:49", "2026-12-10T23:33"), ("4.2", "2026-12-10T23:33", "2026-12-18T22:00")]
KEYS = ("waves", "warned", "lead_med", "err1_med", "err2_med", "alerts", "false", "repeats", "cancels", "wrong_cancels",
        "messages")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("rows")
    ap.add_argument("status")
    ap.add_argument("--replay", nargs="*", default=[])
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    rows, reports = load(a.rows), load(a.status)["learning"]["user"]
    eras = [("תקופה", a.start or "2026-01-01T00:00", a.end or "2099-01-01T00:00")] if a.start or a.end else ERAS
    runs = [(p, load(p)) for p in a.replay]
    print("".ljust(24) + "".join(k.rjust(14) for k in KEYS))
    for name, s, e in eras:
        s, e = (datetime.fromisoformat(x).replace(tzinfo=TZ) for x in (s, e))
        res = [(d["version"], sc.score(rows, reports, s, e, sc.replayed(d["messages"]))) for _, d in runs] or \
            [("חי", sc.score(rows, reports, s, e))]
        for v, r in res:
            print(f"{name} {v}".ljust(24) + "".join(str(r[k]).rjust(14) for k in KEYS))
            if a.v:
                for c in r["cards"]:
                    print("   ", c)
                print("    שווא", r["false_list"], "\n    כפילויות", r["repeat_list"], "\n    ביטולים שגויים", r["wrong_list"])


if __name__ == "__main__":
    main()
