"""3.3: הפקת לקחים מאירוע גשם. מדפיס שורה לכל ריצה מהיסטוריית הבוט החי ולכל פריים מהבדיקה לאחור.

    python scripts/storm_review.py history state/history.jsonl 2026-11-29
    python scripts/storm_review.py backtest backtest/day.json
    python scripts/storm_review.py waves state/history.jsonl [2026-12-03]

3.4: "waves" מחלק את הריצות לגלים (גל חדש בהתראה ראשונה / גל חדש / חזרה, או אחרי 30+ דקות שקטות), ולכל גל
מדפיס מה נשלח, מה נערך, מה דווח, ומה נעצר ולמה. כך נבנה הסיכום של 21 הגלים של 2-4.12
"""
from datetime import datetime
import json
import sys


def g(d, *ks):
    for k in ks:
        d = (d or {}).get(k) if isinstance(d, dict) else None
    return d


def history(path, day):
    for line in open(path):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not str(e.get("t", "")).startswith(day):
            continue
        cmp = e.get("ims_cmp") or {}
        print(" | ".join(str(x) for x in (
            e.get("t", "")[11:16], (e.get("radar") or "")[11:16], e.get("radar_src", "rv"), e.get("stage"),
            e.get("src"), e.get("eta"), f"score={e.get('score')}", f"near={e.get('nearest_km')}",
            f"dbz10={e.get('max_dbz_10km')}", f"hold={e.get('hold')}", f"sent={e.get('sent_why')}",
            f"nc={g(e, 'nc', 'p')}/{g(e, 'nc', 'eta')}", f"cell={g(e, 'cell', 'why')}@{g(e, 'cell', 'd')}",
            f"rv={g(cmp, 'rainviewer', 'near')}/{g(cmp, 'rainviewer', 'at')}",
            f"ims={g(cmp, 'ims', 'near')}/{g(cmp, 'ims', 'at')}/{g(cmp, 'ims', 'age')}",
            f"watch={g(e, 'watch', 'score')}", f"user={e.get('user')}", f"err={e.get('radar_err')}",
            f"extra={e.get('extra')}", f"live={e.get('live')}", f"boost={e.get('boost')}")))


def _active(e):
    return bool(e.get("stage") or e.get("user") or e.get("live") or e.get("sent")
                or (e.get("max_dbz_10km") or 0) >= 20)


def waves(path, day="", gap_min=30):
    runs = []
    for line in open(path):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if "radar" in e and str(e.get("t", "")).startswith(day) and _active(e):
            runs.append(e)
    runs.sort(key=lambda e: e["t"])
    groups, last = [], None
    for e in runs:
        t = datetime.fromisoformat(e["t"])
        new = e.get("sent") and e.get("sent_why") in ("first", "new_episode", "new_wave", "resumed")
        if last is None or new or (t - last).total_seconds() > gap_min * 60:
            groups.append([])
        groups[-1].append(e)
        last = t
    for i, w in enumerate(groups, 1):
        print(f"\n=== גל {i}: {w[0]['t'][:16]} - {w[-1]['t'][11:16]} ({len(w)} ריצות)")
        for e in w:
            ev = []
            if e.get("sent"):
                ev.append(f"נשלח {e.get('stage')}/{e.get('src')} ({e.get('sent_why')}) eta={e.get('eta')}")
            if e.get("live"):
                ev.append(f"live={e['live']}")
            if e.get("user"):
                ev.append(f"דיווח={e['user']}")
            if e.get("hold") not in (None, "no_rain", "low_score", "cooldown", "same_frame") and e.get("stage"):
                ev.append(f"נעצר={e['hold']}")
            for k, name in (("nv", "ווטו גשם באזור"), ("rv_rej", "RainViewer לבד נדחה")):
                if e.get(k):
                    ev.append(f"{name}={e[k]}")
            if ev:
                print(f"  {e['t'][11:16]} (מכ\"ם {(e.get('radar') or '')[11:16]}) " + " · ".join(str(x) for x in ev))


def backtest(path):
    d = json.load(open(path))
    for r in d["rows"]:
        if r.get("stage") or r.get("at") or r.get("sent") or (r.get("near") or 999) <= 30:
            print(json.dumps(r, ensure_ascii=False))
    print(json.dumps(d["report"].get("by_lead"), ensure_ascii=False))
    print("events", json.dumps(d["report"].get("events"), ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1] == "waves":
        waves(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
    elif sys.argv[1] == "history":
        history(sys.argv[2], sys.argv[3])
    else:
        backtest(sys.argv[2])
