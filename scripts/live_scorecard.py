"""4.0: כרטיס ציון של הבוט החי, מהלוגים של הריצות (שורות ה-JSON שכל ריצה מדפיסה).

    python scripts/live_scorecard.py live.json [--from 2026-12-02T19:05] [--to ...] [--out card.json]

live.json = רשימת שורות ה-JSON (אחת לכל ניתוח), כמו שמחלצים מ-gh api actions/runs/{id}/logs.

"אמת" = מכ"ם השירות המטאורולוגי: 20+ dBZ עד 2.5 ק"מ מהבית (שדה at ב-ims_cmp, לפי זמן הפריים), אחרי 30+ דקות
יבשות. דיווח "גשם" שלך עד 30 דק' מהתחלה כזו קובע את הזמן, ודיווח "גשם" בלי התחלה במכ"ם נספר כהתחלה. "יבש"
שלך עד 20 דק' אחרי התחלה לפי המכ"ם מבטל אותה. אותו כלל כמו ב-compare_versions.py.

מדדים:
  warned      התחלות שקיבלו התראה "בדרך" (מוקדמת / מיידית / זיהוי מוקדם) 3+ דקות לפני
  lead        כמה דקות לפני ההתחלה יצאה ההתראה הראשונה
  err_first   טעות זמן ההגעה בהתראה הראשונה (חיובי = הגשם הגיע מוקדם מהנאמר)... נמדד כ: נאמר פחות בפועל
  err_last    טעות בהודעה האחרונה לפני הגשם (התראה או עדכון)
  false_alarm התראת "בדרך" שאחריה לא ירד גשם מעל הבית עד 30 דק' אחרי סוף הטווח
  false_now   "יורד גשם" בלי גשם מעל הבית במכ"ם 15 דק' לפני / אחרי
  by_lead     טעות זמן ההגעה לפי כמה רחוק היה החיזוי (0-20, 20-45, 45+ דקות)
"""
import argparse
import json
import statistics
from datetime import datetime, timedelta

APPROACH = ("early", "imminent")


def P(s):
    return datetime.fromisoformat(s)


def ims_series(recs):
    """{זמן פריים: רטוב?} ממכ"ם השירות"""
    out = {}
    for d in recs:
        c = ((d.get("ims_cmp") or {}).get("ims")) or {}
        if c.get("ft") is not None and not c.get("err"):
            out[int(c["ft"])] = bool(c.get("at"))
        elif d.get("radar_src", "ims") == "ims" and d.get("radar") and "max_dbz_4km" in d and not d.get("ims_cmp"):
            pass
    return dict(sorted(out.items()))


def user_reports(recs):
    rain, dry = [], []
    for d in recs:
        for u in d.get("user") or []:
            kind = u[0] if isinstance(u, list) else u
            t = P(d["t"])
            if kind == "rain":
                rain.append(t)
            elif kind == "dry":
                dry.append(t)
    return rain, dry


def onsets(series, rain, dry, tz, dry_min=30):
    ons, dry_since, wet = [], None, None
    for ft, w in series.items():
        t = datetime.fromtimestamp(ft, tz)
        if w:
            if wet is False and dry_since and t - dry_since >= timedelta(minutes=dry_min):
                ons.append({"t": t, "by": "radar"})
            wet = True
        else:
            if wet is not False:
                dry_since = t
            wet = False
    for u in rain:
        near = [o for o in ons if abs((o["t"] - u).total_seconds()) <= 30 * 60]
        if near:
            if near[0]["by"] == "radar":
                near[0].update(t=min(u, near[0]["t"] + timedelta(minutes=15)), by="user", radar=near[0]["t"])
        elif not any(o["by"] == "user" and abs((o["t"] - u).total_seconds()) <= 90 * 60 for o in ons) \
                and not _wet_before(series, u, tz):
            ons.append({"t": u, "by": "user"})
    for d in dry:
        ons = [o for o in ons if not (o["by"] == "radar" and timedelta(0) <= d - o["t"] <= timedelta(minutes=20))]
    return sorted(ons, key=lambda o: o["t"])


def _wet_before(series, t, tz, minutes=30):
    lo = (t - timedelta(minutes=minutes)).timestamp()
    return any(w for ft, w in series.items() if lo <= ft <= t.timestamp())


def mid(d):
    e = d.get("eta") or [0, 0]
    return (e[0] + e[1]) / 2.0


def arrival(d):
    return P(d["radar"]) + timedelta(minutes=mid(d))


def score(recs, ons, series, tz):
    sent = [d for d in recs if d.get("sent")]
    alerts = [d for d in sent if d.get("stage") in APPROACH]
    nows = [d for d in sent if d.get("stage") == "now"]
    per, used = [], set()
    prev = None
    for o in ons:
        lo = o["t"] - timedelta(minutes=90)
        if prev is not None:
            lo = max(lo, prev + timedelta(minutes=20))
        prev = o["t"]
        mine = [d for d in alerts if lo <= P(d["t"]) <= o["t"] - timedelta(minutes=3)]
        rec = {"onset": o["t"].strftime("%m-%d %H:%M"), "by": o["by"], "lead": None, "err_first": None,
               "err_last": None, "first": None, "now_after": None}
        if mine:
            f = min(mine, key=lambda d: d["t"])
            rec["lead"] = round((o["t"] - P(f["t"])).total_seconds() / 60)
            rec["first"] = f"{f['t'][11:16]} {f['stage']} {f.get('sent_why')}"
            used.update(d["t"] for d in mine)
            timed = [d for d in mine if d.get("boost") != "nearby"]   # "גשם באזור" בלי זמן הגעה
            if timed:
                ft = min(timed, key=lambda d: d["t"])
                rec["err_first"] = round((arrival(ft) - o["t"]).total_seconds() / 60)
                last = max(timed, key=lambda d: d["t"])
                rec["err_last"] = round((arrival(last) - o["t"]).total_seconds() / 60)
                rec["first_timed"] = ft["t"][11:16]
        nw = [d for d in nows if o["t"] - timedelta(minutes=20) <= P(d["t"]) <= o["t"] + timedelta(minutes=40)]
        if nw:
            rec["now_after"] = round((P(nw[0]["t"]) - o["t"]).total_seconds() / 60)
        per.append(rec)
    fa = []
    for d in alerts:
        if d["t"] in used:
            continue
        e = d.get("eta") or [0, 60]
        end = P(d["radar"]) + timedelta(minutes=e[1] + 30)
        wet = any(w for ft, w in series.items() if P(d["t"]).timestamp() - 600 <= ft <= end.timestamp())
        if not wet:
            fa.append(f"{d['t'][5:16]} {d['stage']} {d.get('sent_why')} src={d.get('src')} boost={d.get('boost')}")
    fnow = []
    for d in nows:
        t = P(d["radar"]).timestamp()
        if not any(w for ft, w in series.items() if t - 900 <= ft <= t + 900):
            fnow.append(f"{d['t'][5:16]} {d.get('sent_why')} boost={d.get('boost')}")
    return per, fa, fnow


def by_lead(recs, ons):
    """כל חיזוי "בדרך" (כולל שלא נשלח) מול ההתחלה הבאה, לפי טווח"""
    buckets = {"0-20": [], "20-45": [], "45+": []}
    for d in recs:
        if d.get("stage") not in APPROACH or not d.get("eta") or d.get("src") is None:
            continue
        t = P(d["radar"])
        nxt = next((o["t"] for o in ons if o["t"] > t), None)
        if nxt is None:
            continue
        obs = (nxt - t).total_seconds() / 60
        if obs > 120:
            continue
        err = mid(d) - obs
        if abs(err) > 60:
            continue
        k = "0-20" if obs <= 20 else ("20-45" if obs <= 45 else "45+")
        buckets[k].append(err)
    return {k: {"n": len(v), "med_abs": round(statistics.median([abs(x) for x in v]), 1) if v else None,
                "bias": round(statistics.median(v), 1) if v else None} for k, v in buckets.items()}


def summarize(per, fa, fnow, n_alerts):
    w = [r for r in per if r["lead"] is not None]
    we = [r for r in w if r["err_first"] is not None]
    med = lambda xs: round(statistics.median(xs), 1) if xs else None
    return {"onsets": len(per), "warned": len(w), "missed": len(per) - len(w),
            "lead_med": med([r["lead"] for r in w]),
            "err_first_med_abs": med([abs(r["err_first"]) for r in we]),
            "err_first_bias": med([r["err_first"] for r in we]),
            "err_last_med_abs": med([abs(r["err_last"]) for r in we]),
            "within10_first": round(sum(1 for r in we if abs(r["err_first"]) <= 10) / len(we), 2) if we else None,
            "approach_alerts": n_alerts, "false_alarms": len(fa), "false_now": len(fnow)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("live")
    ap.add_argument("--from", dest="t0")
    ap.add_argument("--to", dest="t1")
    ap.add_argument("--out")
    ap.add_argument("--dry", type=int, default=30, help="דקות יבשות לפני התחלה (20 = גם גל אחרי הפסקה קצרה)")
    a = ap.parse_args()
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Asia/Jerusalem")
    recs = [d for d in json.load(open(a.live)) if "radar" in d]
    if a.t0:
        recs = [d for d in recs if d["t"] >= a.t0]
    if a.t1:
        recs = [d for d in recs if d["t"] <= a.t1]
    series = ims_series(recs)
    rain, dry = user_reports(recs)
    ons = onsets(series, rain, dry, tz, a.dry)
    per, fa, fnow = score(recs, ons, series, tz)
    n_alerts = sum(1 for d in recs if d.get("sent") and d.get("stage") in APPROACH)
    out = {"summary": summarize(per, fa, fnow, n_alerts), "by_lead": by_lead(recs, ons), "onsets": per,
           "false_alarms": fa, "false_now": fnow}
    print(json.dumps(out["summary"], ensure_ascii=False))
    print("by lead:", json.dumps(out["by_lead"]))
    for r in per:
        print(f"  {r['onset']} ({r['by']:5}) lead={r['lead']} err_first={r['err_first']} err_last={r['err_last']} "
              f"now_after={r['now_after']} first={r['first']}")
    print("false alarms:", *fa, sep="\n  ")
    print("false now:", *fnow, sep="\n  ")
    if a.out:
        with open(a.out, "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
