"""5.1: יוצר את הזיכרון של מה שהיה לפני 5.1 (rainbot/data/memory_seed.json ו-rainbot/data/examples.json), ובודק את הלמידה
על ההיסטוריה לפי סדר הזמן: בכל רגע היא יודעת רק מה שכבר קרה.

    python scripts/memory_seed.py            יוצר את הקבצים
    python scripts/memory_seed.py --exam     רק המבחן על ההיסטוריה (בלי לכתוב)
"""
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from rainbot import brain, memory, messages  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.season import SINCE  # noqa: E402
from replay_full import load  # noqa: E402


def dump(path, data):
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    print(path, os.path.getsize(path) // 1024, "KB")


def exam(rows, reports, end, start):
    """מוסיף לכל שורה את החיזוי של מודל שלמד רק מקבוצות שנגמרו 2.5 שעות לפניה, ואז בודק מי צדק"""
    _, groups = memory.build(rows, reports, end, start)
    done, n, model = [], -1, None
    for r in memory._usable(rows):
        t = r["_t"]
        done = [g["ex"] for g in groups if datetime.fromisoformat(g["t"]) + timedelta(hours=5.5) < t]
        if len(done) != n:
            n, model = len(done), brain.fit(done)
        r["brain"] = brain.predict(model, r, messages.shown_now(brain.seen_row(r)))
        yield r


def main():
    rows = load(os.path.join(HERE, "data", "live_rows.json.gz"))
    reports = load(os.path.join(HERE, "data", "live_learning.json.gz"))["learning"]["user"]
    start, end = datetime(2026, 11, 29, tzinfo=TZ), datetime.fromisoformat(SINCE)
    if "--exam" in sys.argv:
        got = [{k: v for k, v in r.items() if k != "_t" and (k != "brain" or v)} for r in exam(rows, reports, end, start)]
        _, groups = memory.build(got, reports, end, start)
        for since in ("2026-12-03", "2026-12-07", "2026-12-11"):
            print(since, {k: v for k, v in brain.exam([g for g in groups if g["t"] >= since]).items() if v["n"]})
        return
    events, groups = memory.build(rows, reports, end, start)
    print(len(events), "אירועים", Counter(e["c"] for e in events), len(groups), "קבוצות", sum(len(g["ex"]) for g in groups), "דוגמאות")
    dump(os.path.join(HERE, "..", "rainbot", "data", "memory_seed.json"), {"until": SINCE, "events": events})
    dump(memory.SEED_EXAMPLES, {"until": SINCE, "groups": [g["ex"] for g in groups]})


if __name__ == "__main__":
    main()
