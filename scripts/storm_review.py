"""3.3: הפקת לקחים מאירוע גשם. מדפיס שורה לכל ריצה מהיסטוריית הבוט החי ולכל פריים מהבדיקה לאחור.

    python scripts/storm_review.py history state/history.jsonl 2026-11-29
    python scripts/storm_review.py backtest backtest/day.json
"""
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


def backtest(path):
    d = json.load(open(path))
    for r in d["rows"]:
        if r.get("stage") or r.get("at") or r.get("sent") or (r.get("near") or 999) <= 30:
            print(json.dumps(r, ensure_ascii=False))
    print(json.dumps(d["report"].get("by_lead"), ensure_ascii=False))
    print("events", json.dumps(d["report"].get("events"), ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1] == "history":
        history(sys.argv[2], sys.argv[3])
    else:
        backtest(sys.argv[2])
