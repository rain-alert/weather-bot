"""5.0, שלב 4: מנוע הצל מול המנוע הרגיל, על אותם פריימים ובאותו מדד.

    python scripts/shadow_score.py archive compare/new_dec14_l8.json ...     הרצות על הארכיון (SHADOW=1)
    python scripts/shadow_score.py live rows.json status.json [--start 2026-12-27]      השורות של הבוט החי

הימים חולקו לפני הכיוונון: כיוונו על 1-10.12, ובודקים על 7-8.11, 29.11 ו-14-17.12 (HOLDOUT).
"""
import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
HOLDOUT = ("nov7_8", "nov29", "dec14", "dec15_16", "dec16_17")
KEYS = ("onsets", "warned", "lead_median", "abs_err_first_median", "false_alarms", "alerts")


def as_shadow(rows):
    """אותן שורות, עם ההחלטות של הצל במקום של המנוע הרגיל"""
    out = []
    for r in rows:
        s = r.get("sh") or {}
        out.append({**r, "stage": s.get("stage"), "src": s.get("src"), "eta": s.get("eta"), "mid": s.get("eta_mid"),
                    "nh": s.get("nb", False), "sent": s.get("why") if s.get("sent") else None, "upd": None})
    return out


def coverage(rows, ons, t_of):
    """כמה מהגשמים נפלו בטווח שהצל נתן, ומה הרוחב שלו"""
    hit = n = 0
    for r in rows:
        s = r.get("sh") or {}
        t = t_of(r)
        nxt = next((o["t"] for o in ons if o["t"] > t), None)
        if not s.get("rng") or nxt is None or (nxt - t).total_seconds() > 7200:
            continue
        n += 1
        hit += s["rng"][0] <= (nxt - t).total_seconds() / 60 <= s["rng"][1]
    return hit, n


def archive(paths):
    import compare_versions as cv
    total = {}
    for p in paths:
        with open(p) as f:
            rows = json.load(f)["rows"]
        if not any(r.get("sh") for r in rows):
            continue
        name = os.path.basename(p)[4:-5]
        group = "בדיקה" if name.rsplit("_", 1)[0] in HOLDOUT else "כיוונון"
        ons = cv.truth(rows)
        main, shad = (cv.score(x, ons) for x in ([{**r, "upd": None} for r in rows], as_shadow(rows)))
        hit, n = coverage(rows, ons, cv._sent_t)
        by = {}
        for r in rows:
            for b in (r.get("sh") or {}).get("by") or []:
                by[b] = by.get(b, 0) + 1
        print(f"SHADOW {name} ({group})  " + "  ".join(f"{k} {main[k]}>{shad[k]}" for k in KEYS)
              + f"  range {hit}/{n}  by {by}")
        for a, b in zip(main["per"], shad["per"]):
            if a["lead"] != b["lead"]:
                print(f"    {a['onset']}: {a['lead']} > {b['lead']} דק' מראש")
        for t in sorted(set(shad["false_list"]) - set(main["false_list"])):
            print(f"    שווא חדש {t}", next(r["sh"] for r in rows if r["t"] == t))
        g = total.setdefault(group, [0, 0, 0, 0, 0])
        for i, v in enumerate((main["onsets"], main["warned"], shad["warned"], main["false_alarms"], shad["false_alarms"])):
            g[i] += v
    for g, (on, w0, w1, f0, f1) in total.items():
        print(f"SHADOW סה\"כ {g}: גלים {on}, הוזהרו {w0}>{w1}, שווא {f0}>{f1}")


def live(rows_path, status_path, start):
    from rainbot import scorecard as sc
    from rainbot.config import TZ
    from replay_full import load
    rows, reports = load(rows_path), load(status_path)["learning"]["user"]
    s = datetime.fromisoformat(start).replace(tzinfo=TZ) if start else None
    alt = [{**r, "stage": x.get("stage"), "src": x.get("src"), "eta": x.get("eta"), "eta_mid": x.get("eta_mid"),
            "sent": x.get("sent", False), "sent_why": x.get("why"), "live": None, "extra": None,
            "boost": "nearby" if x.get("nb") else None} for r in rows for x in [r.get("shadow") or {}]]
    first = [{**r, "live": None, "extra": None} for r in rows]
    for name, data in (("רגיל", first), ("צל", alt)):
        r = sc.score(data, reports, s)
        print(name, {k: r[k] for k in ("waves", "warned", "lead_med", "err1_med", "alerts", "false")})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("archive", "live"))
    ap.add_argument("files", nargs="+")
    ap.add_argument("--start")
    a = ap.parse_args()
    archive(a.files) if a.mode == "archive" else live(a.files[0], a.files[1], a.start)


if __name__ == "__main__":
    main()
