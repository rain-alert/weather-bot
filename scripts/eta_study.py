"""3.5.1: מחקר דיוק זמן ההגעה על הארכיון של מכ"ם השירות המטאורולוגי.

לכל פריים עם חיזוי לגבעה נשמרים זמן ההגעה של כל שיטה, ולכל התחלת גשם (20+ dBZ עד 4 ק"מ אחרי 30 דקות
יבשות) נבדק כמה כל שיטה טעתה, על אותם חיזויים בדיוק. כיול שנלמד מהנתונים נבדק "על תקופה שלא ראה"
(לומדים מכל התקופות חוץ מאחת ובודקים עליה), כדי שהמספרים לא ייראו טובים רק כי התאמנו להם.

    python scripts/eta_study.py [--out backtest/eta_study.json]
"""
import argparse
import json
import os
import statistics
import sys
from datetime import datetime, timedelta

import numpy as np
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import learn  # noqa: E402
from rainbot.analysis import analyze  # noqa: E402
from rainbot.backtest import Frames  # noqa: E402
from rainbot.config import LEARN_SEED, TZ  # noqa: E402

PERIODS = [("7-8.11", "2026-11-07T06:00", "2026-11-08T16:00"),
           ("29.11", "2026-11-29T00:30", "2026-11-29T18:30"),
           ("30.11", "2026-11-30T12:00", "2026-12-01T12:00"),
           ("1-2.12", "2026-12-01T18:00", "2026-12-02T16:00"),
           ("2-3.12", "2026-12-02T20:00", "2026-12-03T12:00"),
           ("3.12", "2026-12-03T12:00", "2026-12-04T00:30"),
           ("4.12", "2026-12-04T00:00", "2026-12-04T14:40")]
STEP = 10
BUCKETS = ((0, 20, "s"), (20, 45, "m"), (45, 1000, "l"))


def bucket(lead):
    for lo, hi, k in BUCKETS:
        if lo <= lead < hi:
            return k
    return "l"


def collect(name, start, end, frames):
    """פריימים עם חיזוי + התחלות גשם בתקופה"""
    t = datetime.fromisoformat(start).replace(tzinfo=TZ)
    end = datetime.fromisoformat(end).replace(tzinfo=TZ)
    spread = LEARN_SEED["system"]["spread"]
    preds, onsets, prev_speed = [], [], []
    onsets_pt, st_pt = [], {"wet": None, "dry": None}
    wet, dry_since, prev_t = None, None, None
    while t <= end:
        ts = [t - timedelta(minutes=STEP * k) for k in (3, 2, 1, 0)]
        fields = [frames.get(x) for x in ts]
        if any(f is None for f in fields):
            t += timedelta(minutes=STEP)
            continue
        res = analyze(fields, [int(x.timestamp()) for x in ts], spread=spread)
        wp = learn.point_wet(fields[-1])       # אמת חלופית: גשם עד 2.5 ק"מ (מעל הבית)
        if wp and st_pt["wet"] is False and st_pt["dry"] and t - st_pt["dry"] >= timedelta(minutes=30):
            onsets_pt.append(t - (t - prev_t) / 2 if prev_t else t)
        if wp:
            st_pt["dry"] = None
        elif st_pt["wet"] is not False or st_pt["dry"] is None:
            st_pt["dry"] = t
        st_pt["wet"] = wp
        w = learn.onset_wet(fields[-1])
        if w and wet is False and dry_since and t - dry_since >= timedelta(minutes=30):
            onsets.append(t - (t - prev_t) / 2 if prev_t else t)
        if w:
            dry_since = None
        elif wet is not False or dry_since is None:
            dry_since = t
        wet, prev_t = w, t
        m = res.get("motion") or {}
        sp = float(m.get("speed") or 0.0)
        d = res.get("diag") or {}
        nc = res.get("nowcast") or {}
        mid = res.get("eta_mid")
        if res["stage"] in ("early", "imminent") and mid is not None and not res.get("nearby"):
            disc = res.get("eta_disc") or res.get("eta")
            edge = (d["upwind20_km"] / sp * 60.0) if (d.get("upwind20_km") is not None and sp >= 5) else None
            sm = statistics.median(prev_speed[-3:]) if len(prev_speed) >= 2 else None
            preds.append({"p": name, "t": t.isoformat(timespec="minutes"), "src": res.get("src") or "system",
                          "cur": float(mid), "disc": (sum(disc) / 2.0) if disc else None,
                          "nc": nc.get("eta_mid"), "ncp": nc.get("p"), "edge": edge,
                          "spd": round(sp, 1), "spd_med": sm, "front": res.get("front_km"),
                          "up": d.get("upwind20_km"), "h4": d.get("max_dbz_4km"),
                          "by_nc": bool(res.get("eta_disc") is not None or res.get("by_nowcast"))})
        if sp:
            prev_speed.append(sp)
        t += timedelta(minutes=STEP)
    return preds, [o.isoformat(timespec="minutes") for o in onsets], [o.isoformat(timespec="minutes") for o in onsets_pt]


def match(preds, onsets):
    """כל חיזוי שנעשה 5-150 דק' לפני התחלת גשם, ושהשיטה הנוכחית טעתה בו פחות משעה (כמו הלמידה)"""
    out = []
    for o in onsets:
        on = datetime.fromisoformat(o)
        for x in preds:
            made = datetime.fromisoformat(x["t"])
            obs = (on - made).total_seconds() / 60.0
            if not 5 <= obs <= 150:
                continue
            if abs(obs - x["cur"]) > 60:
                continue
            out.append(dict(x, obs=obs, onset=o))
    # חיזוי שייך להתחלה הקרובה ביותר אחריו
    best = {}
    for s in out:
        k = (s["p"], s["t"])
        if k not in best or s["obs"] < best[k]["obs"]:
            best[k] = s
    return list(best.values())


def base_mean(s):
    """ממוצע של שתי השיטות (דיסקה לאורך התנועה + חיזוי לנקודה), או הדיסקה לבד"""
    d = s["disc"] if s["disc"] is not None else s["cur"]
    n = s["nc"] if (s["nc"] is not None and (s["ncp"] or 0) >= 0.3) else d
    return (d + n) / 2.0


def fit_scales(samples, base=lambda s: s["cur"]):
    """כיול לכל קבוצת מרחק (חציון של מה שקרה חלקי מה שנחזה). הקבוצה לפי base"""
    out = {}
    allr = [s["obs"] / base(s) for s in samples if base(s) >= 5]
    g = statistics.median(allr) if allr else 1.0
    for lo, hi, k in BUCKETS:
        r = [s["obs"] / base(s) for s in samples if lo <= base(s) < hi and base(s) >= 5]
        out[k] = statistics.median(r) if len(r) >= 5 else g
    out["all"] = g
    return out


def variants(s, sc=None, scm=None):
    cur = s["cur"]
    v = {"cur": cur}
    v["disc"] = s["disc"] if s["disc"] is not None else cur
    v["nc"] = s["nc"] if (s["nc"] is not None and (s["ncp"] or 0) >= 0.3) else cur
    v["edge"] = s["edge"] if s["edge"] is not None else cur
    v["edge_close"] = min(cur, s["edge"]) if (s["edge"] is not None and s["edge"] <= 30) else cur
    if s["spd_med"] and s["spd"] >= 1.5 * s["spd_med"] and s["spd"] - s["spd_med"] >= 15:
        v["spd_filter"] = cur * s["spd"] / s["spd_med"]
    else:
        v["spd_filter"] = cur
    if sc:
        v["scale_all"] = cur * sc["all"]
        v["scale_bucket"] = cur * sc[bucket(cur)]
        v["scale_bucket+edge"] = min(v["scale_bucket"], s["edge"]) if (s["edge"] is not None and s["edge"] <= 30) \
            else v["scale_bucket"]
        v["mean_disc_nc"] = (v["disc"] + v["nc"]) / 2.0 * sc[bucket(cur)]
    if scm:
        b = base_mean(s)
        v["mean_fit"] = b * scm[bucket(b)]                    # הכיול נלמד על הממוצע עצמו
        v["mean_fit_all"] = b * scm["all"]
        v["mean_raw"] = b
        edge_ok = s["edge"] is not None
        # תאים: לפי הקצה הקרוב של הגשם. מערכות: הממוצע המכויל
        v["hybrid"] = s["edge"] if (s["src"] == "cell" and edge_ok) else v["mean_fit"]
        v["hybrid_close"] = (min(v["mean_fit"], s["edge"]) if (edge_ok and s["edge"] <= 20)
                             else v["hybrid"])
    return v


def evaluate(samples, by_period=True):
    rows = []
    names = sorted({x["p"] for x in samples})
    for p in names:
        test = [s for s in samples if s["p"] == p]
        train = [s for s in samples if s["p"] != p]
        sc = fit_scales(train)
        scm = fit_scales(train, base_mean)
        for s in test:
            for k, val in variants(s, sc, scm).items():
                rows.append({"p": p, "v": k, "b": bucket(s["cur"]), "src": s["src"],
                             "err": s["obs"] - val, "onset": s["onset"]})
    return rows


def summarize(rows):
    out = {}
    for v in sorted({r["v"] for r in rows}):
        rv = [r for r in rows if r["v"] == v]
        e = [abs(r["err"]) for r in rv]
        o = {"n": len(e), "med_abs": round(statistics.median(e), 1),
             "within10": round(float(np.mean([x <= 10 for x in e])), 2),
             "bias": round(statistics.median([r["err"] for r in rv]), 1)}
        for _lo, _hi, k in BUCKETS:
            eb = [abs(r["err"]) for r in rv if r["b"] == k]
            if eb:
                o[k] = [len(eb), round(statistics.median(eb), 1),
                        round(statistics.median([r["err"] for r in rv if r["b"] == k]), 1)]
        # לכל גל: טעות חציונית, ואז חציון על הגלים (כדי שגל עם הרבה פריימים לא ישלוט)
        waves = {}
        for r in rv:
            waves.setdefault(r["onset"], []).append(abs(r["err"]))
        o["wave_med"] = round(statistics.median([statistics.median(x) for x in waves.values()]), 1)
        o["waves"] = len(waves)
        out[v] = o
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--periods", help="רשימת שמות מופרדת בפסיקים (ברירת מחדל: כולן)")
    a = ap.parse_args(argv)
    want = set(a.periods.split(",")) if a.periods else None
    allp, allo, allpt = [], {}, {}
    with requests.Session() as session:
        frames = Frames(session)
        for name, st_, en in PERIODS:
            if want and name not in want:
                continue
            p, o, opt = collect(name, st_, en, frames)
            allp += p
            allo[name], allpt[name] = o, opt
            print(f"{name}: {len(p)} חיזויים, התחלות גשם: {', '.join(x[5:16] for x in o)}", flush=True)
    summ = None
    for label, ons in (("אמת: גשם עד 4 ק\"מ", allo), ("אמת: גשם עד 2.5 ק\"מ (מעל הבית)", allpt)):
        samples = []
        for name in ons:
            samples += match([x for x in allp if x["p"] == name], ons[name])
        print(f"===== {label} | דגימות: {len(samples)} מ-{len({s['onset'] for s in samples})} התחלות גשם")
        rows = evaluate(samples)
        sm = summarize(rows)
        summ = summ or sm
        print("שיטה | n | טעות חציונית | בטווח 10 דק' | הטיה (+ = הגשם מאוחר) | לפי גל | s(עד 20) | m(20-45) | l(45+)")
        for k, o in sorted(sm.items(), key=lambda kv: kv[1]["med_abs"]):
            print(f"{k:18s} {o['n']:4d} {o['med_abs']:6.1f} {o['within10']:5.2f} {o['bias']:6.1f} "
                  f"{o['wave_med']:6.1f}  s={o.get('s')} m={o.get('m')} l={o.get('l')}")
        for src in ("system", "cell"):
            sub = summarize([r for r in rows if r["src"] == src])
            if sub:
                print(f"-- {src}: " + ", ".join(f"{k}={o['med_abs']}" for k, o in
                                               sorted(sub.items(), key=lambda kv: kv[1]["med_abs"])))
        print("כיול לפי כל הנתונים:", {k: round(v, 3) for k, v in fit_scales(samples).items()})
        print("כיול לממוצע:", {k: round(v, 3) for k, v in fit_scales(samples, base_mean).items()})
        print("תאים: דגימות", sum(1 for x in samples if x["src"] == "cell"))
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w") as f:
            json.dump({"summary": summ, "onsets": allo, "onsets_point": allpt}, f, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
