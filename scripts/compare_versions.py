"""3.6: השוואה בין שתי גרסאות על אותו ארכיון מכ"ם (מכ"ם השירות המטאורולוגי).

    python scripts/compare_versions.py run  --start 2026-12-02T20:00 --end 2026-12-06T01:30 --out a.json
    PYTHONPATH=../base python scripts/compare_versions.py run ... --out b.json      (הגרסה הקודמת)
    python scripts/compare_versions.py score b.json a.json --names 3.5.1 3.6

"אמת" = התחלת גשם מעל הבית (20+ dBZ עד 2.5 ק"מ אחרי 30+ דקות יבשות), ודיווחי "גשם" שלך (הדיווח קובע את
הזמן כשהוא עד 30 דקות מהמכ"ם). "יבש" שלך מבטל התחלה לפי מכ"ם שעד 20 דקות ממנו.
מדדים לכל גרסה: כמה התחלות קיבלו התראה מראש (3+ דקות), כמה זמן מראש, טעות זמן ההגעה של ההתראה הראשונה ושל
ההודעה האחרונה לפני הגשם, התראות שווא, "יורד גשם" בלי גשם, ומספר ההודעות (התראות + עדכונים).
"""
import argparse
import gzip
import importlib
import importlib.util
import json
import os
import statistics
import sys
from datetime import datetime, timedelta

# דיווחי "גשם" ו"יבש" שלך (status.json, learning.user) בטווח הארכיון, וגם מה שסיפרת על השבת (09:15)
USER_RAIN = ["2026-12-02T20:15", "2026-12-02T21:59", "2026-12-02T23:34", "2026-12-03T07:58", "2026-12-03T08:58",
             "2026-12-03T10:10", "2026-12-03T12:29", "2026-12-03T14:27", "2026-12-03T15:57", "2026-12-03T19:31",
             "2026-12-03T20:57", "2026-12-03T22:25", "2026-12-04T01:28", "2026-12-04T10:47", "2026-12-04T14:01",
             "2026-12-04T15:49", "2026-12-05T09:15", "2026-12-05T19:28", "2026-12-06T13:09", "2026-12-06T15:29",
             "2026-12-06T16:44", "2026-12-06T17:32", "2026-12-06T18:53",
             # 4.1.4: הדיווחים שלך 6-9.12
             "2026-12-06T20:22", "2026-12-07T01:38", "2026-12-07T15:48", "2026-12-07T22:53", "2026-12-07T23:18",
             "2026-12-08T00:43", "2026-12-08T20:19", "2026-12-08T22:09", "2026-12-09T13:04", "2026-12-09T13:59",
             "2026-12-09T16:33", "2026-12-09T18:45", "2026-12-09T20:23", "2026-12-09T22:24", "2026-12-09T23:34",
             # 5.0: הדיווחים של 10-17.12
             "2026-12-10T02:19", "2026-12-10T17:51", "2026-12-10T19:58", "2026-12-14T08:15", "2026-12-14T09:37",
             "2026-12-16T21:00", "2026-12-17T01:25", "2026-12-17T12:34", "2026-12-17T16:08"]
# 4.1.4: ההצלחות שאסור לקלקל (9.12): ההודעות לפניהן צריכות להישאר זהות בגרסה החדשה
PROTECT = ["2026-12-09T08:45", "2026-12-09T13:04", "2026-12-09T13:59", "2026-12-09T16:33", "2026-12-09T23:34",
           "2026-12-07T01:38",   # 5.0: "8.12 08:45" הוסר, לא ירד אז גשם (טעות רישום של 9.12 08:45)
           # 5.0: עוד הצלחות מוכחות (הרשימה המלאה בדוח של בטא 5)
           "2026-12-02T01:34", "2026-12-02T04:37", "2026-12-02T21:59", "2026-12-04T14:02", "2026-12-05T09:15",
           "2026-12-05T19:28", "2026-12-06T16:44", "2026-12-14T03:10", "2026-12-14T05:50", "2026-12-17T01:25"]
# 3.6.1: גשם זלעפות באמצע גשם רציף, בלי שום הודעה ב-3.6 (6.12)
HEAVY = ["2026-12-06T20:20", "2026-12-06T20:51"]
USER_DRY = ["2026-12-03T14:17", "2026-12-03T20:20", "2026-12-03T20:53", "2026-12-06T00:12", "2026-12-06T18:36",
            "2026-12-07T22:20", "2026-12-08T00:19"]


def run(a):
    sys.path.insert(0, os.environ.get("PYTHONPATH", "").split(":")[0] or os.getcwd())
    importlib.import_module("rainbot")
    config = importlib.import_module("rainbot.config")
    # 4.0: אותה מסגרת בדיקה לשתי הגרסאות (הדמיית האיחור של המכ"ם, זמן שליחה), מהעץ של הגרסה החדשה
    harness = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rainbot", "backtest.py")
    spec = importlib.util.spec_from_file_location("rainbot.backtest", harness)
    backtest = importlib.util.module_from_spec(spec)
    backtest.__package__ = "rainbot"
    sys.modules["rainbot.backtest"] = backtest
    spec.loader.exec_module(backtest)
    tz = config.TZ
    cache = os.environ.get("FRAME_CACHE")
    if cache:
        # שתי הגרסאות קוראות את אותם פריימים: נשמרים בדיסק בפעם הראשונה
        import numpy as np
        os.makedirs(cache, exist_ok=True)
        orig = backtest.Frames.get

        def get(self, t):
            fn = os.path.join(cache, f"{t:%Y%m%d%H%M}.npy")
            if os.path.exists(fn):
                return np.load(fn)
            if os.path.exists(fn + ".none"):
                return None
            v = orig(self, t)
            if v is None:
                open(fn + ".none", "w").close()
            else:
                np.save(fn, v)
            return v
        backtest.Frames.get = get
    start = datetime.fromisoformat(a.start).replace(tzinfo=tz)
    end = datetime.fromisoformat(a.end).replace(tzinfo=tz)
    state = None
    if a.seed:
        # 5.0: הבוט החי רץ עם מה שלמד (זמני הגעה x1.16, סף גשם קרוב 30), לא עם ערכי ההתחלה
        with gzip.open(a.seed, "rt") as f:
            saved = json.load(f)["learning"]
        thr = saved.get("thr") or {}
        state = {"learn": {"params": saved["params"], "samples": saved["samples"], "verify": saved["verify"],
                           "thr": {"values": thr.get("values") or {}, "cases": thr.get("cases") or {}}}}
    state, rows = backtest.run(start, end, step=a.step, state=state, log=lambda *_: None, lag=a.lag)
    out = {"version": config.VERSION, "lag": a.lag, "rows": rows, "report": backtest.report(state)}
    with open(a.out, "w") as f:
        json.dump(out, f, ensure_ascii=False)
    print(config.VERSION, len(rows), "frames", sum(1 for r in rows if r.get("sent")), "alerts")


def _t(r, year=2026):
    return datetime.strptime(f"{year}-{r['t']}", "%Y-%m-%d %H:%M")


def truth(rows):
    """התחלות גשם: מכ"ם מעל הבית אחרי 30 דק' יבשות, מתוקן לפי הדיווחים שלך"""
    ons, dry_since, wet = [], None, None
    for r in rows:
        t = _t(r)
        if r.get("at"):
            if wet is False and dry_since and t - dry_since >= timedelta(minutes=30):
                ons.append({"t": t, "by": "radar"})
            wet = True
        else:
            if wet is not False:
                dry_since = t
            wet = False
    t0, t1 = _t(rows[0]), _t(rows[-1])
    for s in USER_RAIN:
        u = datetime.fromisoformat(s)
        if not (t0 <= u <= t1):
            continue
        near = [o for o in ons if abs((o["t"] - u).total_seconds()) <= 30 * 60]
        if near:
            near[0].update(t=u, by="user")
        elif not any(o["by"] == "user" and abs((o["t"] - u).total_seconds()) <= 30 * 60 for o in ons):
            ons.append({"t": u, "by": "user"})
    for s in USER_DRY:
        d = datetime.fromisoformat(s)
        ons = [o for o in ons if not (o["by"] == "radar" and timedelta(0) <= d - o["t"] <= timedelta(minutes=20))]
    return sorted(ons, key=lambda o: o["t"])


def _mid(r):
    """4.0: זמן ההגעה שמוצג (eta_mid, מזמן הפריים) כשנרשם; אחרת אמצע הטווח"""
    if r.get("mid") is not None:
        return float(r["mid"])
    e = r.get("eta") or [0, 0]
    return (e[0] + e[1]) / 2.0


def _sent_t(r):
    """4.0: זמן השליחה בפועל (הפריים + האיחור), כשנרשם"""
    return datetime.strptime(f"2026-{r['tn']}", "%Y-%m-%d %H:%M") if r.get("tn") else _t(r)


def conf_errors(rows, ons):
    """4.0: טעות זמן ההגעה של כל חיזוי "בדרך" מול ההתחלה הבאה, לפי דרגת הביטחון (האם הדרגות כנות)"""
    out = {}
    for r in rows:
        if r.get("stage") not in ("early", "imminent") or not r.get("eta") or not r.get("conf") or r.get("nh"):
            continue
        t = _t(r)
        nxt = next((o["t"] for o in ons if o["t"] > t), None)
        if nxt is None or nxt - t > timedelta(minutes=120):
            continue
        err = (t + timedelta(minutes=_mid(r)) - nxt).total_seconds() / 60
        if abs(err) <= 60:
            out.setdefault(r["conf"], []).append(abs(err))
    return {k: {"n": len(v), "med_abs": round(statistics.median(v), 1),
                "within10": round(sum(1 for x in v if x <= 10) / len(v), 2)} for k, v in out.items()}


def score(rows, ons):
    alerts = [r for r in rows if r.get("sent") and r.get("stage") in ("early", "imminent")]
    nows = [r for r in rows if r.get("sent") and r.get("stage") == "now"]
    upds = [r for r in rows if r.get("upd")]
    per, used = [], set()
    prev_on = None
    for o in ons:
        lo = o["t"] - timedelta(minutes=90)
        if prev_on is not None:
            lo = max(lo, prev_on + timedelta(minutes=20))
        mine = [r for r in alerts if lo <= _sent_t(r) <= o["t"] - timedelta(minutes=3)]
        msgs = [r for r in alerts + upds if lo <= _sent_t(r) < o["t"] and r.get("eta")]
        rec = {"onset": o["t"].strftime("%m-%d %H:%M"), "by": o["by"], "lead": None, "err_first": None,
               "err_last": None}
        if mine:
            first = min(mine, key=_t)
            rec["lead"] = round((o["t"] - _sent_t(first)).total_seconds() / 60)
            # 4.0: "גשם באזור" לא נותן זמן הגעה (בהודעה: "עלול להגיע בכל רגע"), אז הטעות נמדדת מההתראה
            # הראשונה שיש בה זמן הגעה אמיתי
            timed = [r for r in mine if not r.get("nh")]
            if timed:
                ft = min(timed, key=_t)
                rec["err_first"] = round((_t(ft) + timedelta(minutes=_mid(ft)) - o["t"]).total_seconds() / 60)
            used.update(id(r) for r in mine)
        msgs = [r for r in msgs if not r.get("nh")]
        if msgs:
            last = max(msgs, key=_t)
            if last.get("stage") in ("early", "imminent"):
                rec["err_last"] = round((_t(last) + timedelta(minutes=_mid(last)) - o["t"]).total_seconds() / 60)
        per.append(rec)
        prev_on = o["t"]
    false = []
    for r in alerts:
        if id(r) in used or r.get("sent") == "heavy_soon":   # נבדק בנפרד מול גשם חזק (heavy_score)
            continue
        hi = (r.get("eta") or [0, 60])[1]
        t = _t(r)
        if not any(t - timedelta(minutes=3) <= o["t"] <= t + timedelta(minutes=hi + 30) for o in ons):
            false.append(r["t"])
    wet_t = [_t(r) for r in rows if r.get("at")]
    false_now = [r["t"] for r in nows
                 if not any(abs((w - _t(r)).total_seconds()) <= 15 * 60 for w in wet_t)
                 and not any(abs((o["t"] - _t(r)).total_seconds()) <= 15 * 60 for o in ons)]
    leads = [p["lead"] for p in per if p["lead"] is not None]
    ef = [abs(p["err_first"]) for p in per if p["err_first"] is not None]
    el = [abs(p["err_last"]) for p in per if p["err_last"] is not None]
    w10 = [p for p in per if p["err_first"] is not None]
    return {"onsets": len(per), "warned": len(leads), "missed": len(per) - len(leads),
            "within10_first": round(sum(1 for p in w10 if abs(p["err_first"]) <= 10) / len(w10), 2) if w10 else None,
            "conf": conf_errors(rows, ons),
            "lead_median": statistics.median(leads) if leads else None,
            "abs_err_first_median": statistics.median(ef) if ef else None,
            "abs_err_last_median": statistics.median(el) if el else None,
            "false_alarms": len(false), "false_list": false, "false_now": false_now,
            "alerts": len(alerts) + len(nows), "updates": len(upds), "messages": len(alerts) + len(nows) + len(upds),
            "per": per}


def heavy_events(rows):
    """3.6.1: גשם חזק מעל הבית (40+ dBZ עד 2.5 ק"מ) אחרי 30+ דקות בלי גשם חזק - גם באמצע גשם רציף"""
    ev, last_hv = [], None
    for r in rows:
        if r.get("hp") is None:
            continue
        t = _t(r)
        if r["hp"] >= 40:
            if last_hv is None or t - last_hv >= timedelta(minutes=30):
                ev.append(t)
            last_hv = t
    return ev


def heavy_score(rows, hev):
    """לכל גשם חזק: האם הייתה הודעה כלשהי 5-40 דק' לפני. לכל 'גשם חזק מתקרב'/'מתחזק': האם הגיע 40+ עד 45 דק'"""
    msgs = [r for r in rows if r.get("sent") or r.get("upd")]
    warned = []
    for h in hev:
        m = [r for r in msgs if h - timedelta(minutes=40) <= _t(r) <= h - timedelta(minutes=5)]
        warned.append((h.strftime("%m-%d %H:%M"), [f"{x['t'][6:]} {x.get('sent') or 'upd'}" for x in m]))
    hs = []
    for r in rows:
        if r.get("sent") in ("heavy_soon", "intensify"):
            t = _t(r)
            hit = any(timedelta(0) <= h - t <= timedelta(minutes=45) or abs((h - t).total_seconds()) <= 600
                      for h in hev)
            hs.append((r["t"], r["sent"], hit))
    return warned, hs


def protect_report(names, data):
    """4.1.4: לכל הצלחה מוגנת: כל ההודעות (התראות ועדכונים) ב-90 הדקות שלפניה, בכל גרסה, והאם הן זהות"""
    t0, t1 = _t(data[-1]["rows"][0]), _t(data[-1]["rows"][-1])
    changed = []
    hdr = False
    for s_ in PROTECT:
        p = datetime.fromisoformat(s_)
        if not (t0 <= p <= t1):
            continue
        if not hdr:
            print("\nהצלחות מוגנות - ההודעות ב-90 הדקות שלפני:")
            hdr = True
        seqs = []
        for d in data:
            seqs.append([f"{x['t'][6:]} {x.get('sent') or 'upd:' + str(x.get('upd'))}/{x.get('stage')} eta={x.get('eta')}"
                         for x in d["rows"] if (x.get("sent") or x.get("upd"))
                         and p - timedelta(minutes=90) <= _t(x) <= p])
        same = all(sq == seqs[0] for sq in seqs)
        if not same:
            changed.append(s_[5:16])
        print(f"  {s_[5:16]} {'זהה' if same else 'שונה!'}")
        for n, sq in zip(names, seqs):
            print(f"    {n}: {sq or 'אין'}")
    return changed


def compare(a):
    data = [json.load(open(p)) for p in a.files]
    names = a.names or [d["version"] for d in data]
    ons = truth(data[-1]["rows"])
    res = [score(d["rows"], ons) for d in data]
    keys = ["onsets", "warned", "missed", "lead_median", "abs_err_first_median", "within10_first", "abs_err_last_median",
            "false_alarms", "false_now", "alerts", "updates", "messages"]
    print("מדד".ljust(24) + "".join(n.rjust(14) for n in names))
    for k in keys:
        vals = [r[k] if not isinstance(r[k], list) else len(r[k]) for r in res]
        print(k.ljust(24) + "".join(str(v).rjust(14) for v in vals))
    print("\nהתראות שווא:", " | ".join(f"{n}: {r['false_list']}" for n, r in zip(names, res)))
    for n, d, r in zip(names, data, res):
        rows = {x["t"]: x for x in d["rows"]}
        for t in r["false_list"]:
            x = rows[t]
            print(f"  {n} {t} {x.get('stage')}/{x.get('src')} eta={x.get('eta')} p={x.get('p')} score={x.get('score')} "
                  f"near={x.get('near')} boost={x.get('boost')} nearby={x.get('nh')} why={x.get('sent')}")
    print("\nכל ההודעות בלילה 5-6.12 (22:30-00:40):")
    for n, d in zip(names, data):
        msgs = [f"{x['t'][6:]} {x.get('sent') or 'upd:' + str(x.get('upd'))}/{x.get('stage')}" for x in d["rows"]
                if ("12-05 22:30" <= x["t"] or x["t"] <= "12-06 00:40") and x["t"] >= "12-05 22:30"
                and (x.get("sent") or x.get("upd"))]
        print(f"  {n}: {msgs}")
    print("\nגשם זלעפות (הודעה ב-30 הדקות שלפני):")
    for h in HEAVY:
        ht = datetime.fromisoformat(h)
        cells = []
        for n, d in zip(names, data):
            m = [f"{x['t'][6:]} {x.get('sent') or 'upd:' + str(x.get('upd'))}" for x in d["rows"]
                 if (x.get("sent") or x.get("upd")) and ht - timedelta(minutes=30) <= _t(x) <= ht]
            cells.append(f"{n}: {m or 'אין'}")
        print(f"  {h[5:]}  " + " | ".join(cells))
    hev = heavy_events(data[-1]["rows"])
    if hev:
        print("\nגשם חזק מעל הבית (40+ dBZ עד 2.5 ק\"מ) - הודעות ב-5-40 הדקות שלפני:")
        sc = [heavy_score(d["rows"], hev) for d in data]
        for i, h in enumerate(hev):
            print(f"  {h:%m-%d %H:%M}  " + " | ".join(f"{n}: {s_[0][i][1] or 'אין'}" for n, s_ in zip(names, sc)))
        for n, d, s_ in zip(names, data, sc):
            byt = {x["t"]: x for x in data[-1]["rows"]}
            for t, why, hit in s_[1]:
                x = [r for r in d["rows"] if r["t"] == t][0]
                t0 = _t(x)
                nxt = [r.get("hp") or 0 for r in data[-1]["rows"]
                       if t0 <= _t(r) <= t0 + timedelta(minutes=45)]
                cur = byt.get(t, {})
                print(f"    {n} {t} {why} hit={hit} stage={x.get('stage')} eta={x.get('eta')} p={x.get('p')} "
                      f"near={x.get('near')} d10={x.get('d10')} spd={x.get('spd')} hp={cur.get('hp')} "
                      f"hp45={max(nxt) if nxt else None} nh={x.get('nh')} src={x.get('src')}")
            print(f"  {n}: גשם חזק/מתחזק שנשלחו: {s_[1]}  (פגעו: {sum(1 for x in s_[1] if x[2])}/{len(s_[1])})")
    print("'יורד גשם' בלי גשם:", " | ".join(f"{n}: {r['false_now']}" for n, r in zip(names, res)))
    print("\nלכל התחלת גשם (זמן מראש / טעות ההתראה הראשונה / טעות ההודעה האחרונה):")
    worse = []
    for i, o in enumerate(res[0]["per"]):
        cells = []
        for r in res:
            p = r["per"][i]
            cells.append(f"{p['lead']}/{p['err_first']}/{p['err_last']}".rjust(16))
        old, new = res[0]["per"][i], res[-1]["per"][i]
        flag = ""
        if old["lead"] is not None and (new["lead"] is None or new["lead"] < old["lead"] - 2):
            flag = "  <-- נסיגה"
            worse.append(o["onset"])
        elif (old["err_first"] is not None and new["err_first"] is not None
              and abs(new["err_first"]) > abs(old["err_first"]) + 5):
            flag = "  <-- זמן פחות מדויק"
        print(f"  {o['onset']} ({o['by']})" + "".join(cells) + flag)
    print("\nנסיגות (התחלה שקיבלה התראה מוקדם יותר בגרסה הקודמת):", worse or "אין")
    changed = protect_report(names, data)
    print("\nהצלחות מוגנות שההודעות לפניהן השתנו:", changed or "אין")
    print("\nביטחון בזמן (טעות חציונית לפי דרגה):", " | ".join(f"{n}: {r['conf']}" for n, r in zip(names, res)))
    if a.out:
        with open(a.out, "w") as f:
            json.dump({"names": names, "results": res, "regressions": worse, "protected_changed": changed}, f, ensure_ascii=False, default=str)


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--start", required=True)
    r.add_argument("--end", required=True)
    r.add_argument("--step", type=int, default=10)
    r.add_argument("--lag", type=float, default=0.0, help="4.0: איחור המכ\"ם בדקות (בבוט החי 7-10)")
    r.add_argument("--seed", help="5.0: גיבוי למידה (json.gz) כנקודת התחלה, כמו בבוט החי")
    r.add_argument("--out", required=True)
    s = sub.add_parser("score")
    s.add_argument("files", nargs="+")
    s.add_argument("--names", nargs="*")
    s.add_argument("--out")
    a = ap.parse_args(argv)
    run(a) if a.cmd == "run" else compare(a)


if __name__ == "__main__":
    main()
