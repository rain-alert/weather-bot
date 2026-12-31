"""5.0: המדד הרשמי - הגדרה אחת לכל מקום שמודד את הבוט (הלוגים, ההשוואה בין גרסאות, והסטטיסטיקה באתר).

עד 4.2 היו כמה ספירות שונות (הלמידה, הכרטיסים, האתר), ואותו גשם נספר כמה פעמים: 68 "אזעקות שווא" ו-21
"פספוסים" באתר, מול 59 ו-16 במדידה מסודרת על אותם לוגים.

ההגדרות:
  גל       20+ dBZ עד 2.5 ק"מ מהבית במכ"ם השירות אחרי 30+ דקות יבשות, או דיווח "גשם" שלא היה גשם במכ"ם בחצי
           השעה שלפניו. דיווח עד 30 דקות מההתחלה במכ"ם קובע את השעה. "יבש" עד 20 דקות אחרי מבטל התחלה לפי מכ"ם.
  הוזהר    התראה מתקרבת (או זיהוי מוקדם) 3 עד 90 דקות לפני, ולא מתוך הגשם הקודם.
  טעות     ההפרש בין השעה שנאמרה להתחלה, בהודעה הראשונה ובאחרונה שיש בהן שעה.
  שווא     התראה מתקרבת שלא ירד אחריה גשם עד סוף הטווח שנאמר ועוד 30 דקות.
  כפילות   "יורד גשם" תוך 90 דקות מהקודם, כשלא היו ביניהם 20 דקות יבשות ("מתחזק" הוא הודעה אחרת, לא כפילות).
  ביטול שגוי  "כבר לא צפוי" שאחריו ירד גשם בתוך שעה.

rows = שורות ה-JSON של הריצות (history.jsonl / הלוגים). reports = [{"t", "kind", "undone"}] מהלמידה.
"""
import statistics
from datetime import datetime, timedelta

APPROACH = ("early", "imminent")
TIMED = ("update", "urgent", "settled", "back", "kind_changed", "unclear", "stalled", "delayed")
UPDATES = TIMED + ("cancel", "close")
DRY_MIN = 30
NOT_REPEAT = ("intensify", "heavy_soon", "heavier_soon")


def _ts(s):
    return datetime.fromisoformat(s)


def series(rows):
    """{זמן המדידה: ירד גשם עד 2.5 ק"מ} לפי מכ"ם השירות בלבד"""
    out = {}
    for r in rows:
        d = (r.get("ims_cmp") or {}).get("ims")
        if d and d.get("ft") and not d.get("err"):
            out[int(d["ft"])] = bool(d.get("at"))
    return dict(sorted(out.items()))


def reports_of(reports):
    good = [u for u in reports or [] if not u.get("undone")]
    return ([_ts(u["t"]) for u in good if u["kind"] == "rain"], [_ts(u["t"]) for u in good if u["kind"] == "dry"])


def onsets(ser, rain, dry, tz):
    """התחלות הגשם: [{"t", "by"}]"""
    ons, dry_since, wet = [], None, None
    for ft, w in ser.items():
        t = datetime.fromtimestamp(ft, tz)
        if w:
            if wet is False and dry_since and t - dry_since >= timedelta(minutes=DRY_MIN):
                ons.append({"t": t, "by": "radar"})
        elif wet is not False:
            dry_since = t
        wet = w
    for u in rain:
        near = [o for o in ons if abs(o["t"] - u) <= timedelta(minutes=30)]
        if near:
            if near[0]["by"] == "radar":
                near[0].update(t=min(u, near[0]["t"] + timedelta(minutes=15)), by="user")
        elif (not any(o["by"] == "user" and abs(o["t"] - u) <= timedelta(minutes=90) for o in ons)
              and not _wet(ser, u - timedelta(minutes=30), u)):
            ons.append({"t": u, "by": "user"})
    for d in dry:
        ons = [o for o in ons if not (o["by"] == "radar" and timedelta(0) <= d - o["t"] <= timedelta(minutes=20))]
    return sorted(ons, key=lambda o: o["t"])


def _wet(ser, a, b):
    return any(w for ft, w in ser.items() if a.timestamp() <= ft <= b.timestamp())


def _arrival(r):
    """השעה שנאמרה: זמן המדידה + אמצע החיזוי"""
    mid, eta = r.get("eta_mid"), r.get("eta")
    if mid is None:
        if not eta:
            return None
        mid = (eta[0] + eta[1]) / 2
    return _ts(r["radar"]) + timedelta(minutes=mid)


def _message(t, kind, why, r):
    timed = (kind == "alert" and r.get("boost") != "nearby") or kind in TIMED
    return {"t": t, "k": kind, "why": why, "arr": _arrival(r) if timed else None, "eta": r.get("eta"),
            "radar": r.get("radar"), "p": (r.get("nc") or {}).get("p"), "boost": r.get("boost"), "src": r.get("src")}


def messages(rows):
    """ההודעות שנשלחו לפי שורות הלוג"""
    out = []
    for r in rows:
        if not r.get("radar"):
            continue
        t = _ts(r["t"])
        if r.get("sent"):
            out.append(_message(t, "alert" if r["stage"] in APPROACH else "now", r.get("sent_why"), r))
        if r.get("live") in UPDATES:
            out.append(_message(t, r["live"], r["live"], r))
        out += [_message(t, "watch", x, r) for x in r.get("extra") or [] if x == "watch"]
    return out


def replayed(msgs):
    """ההודעות מתוך הפלט של scripts/replay_full.py"""
    out = []
    for m in msgs:
        t = _ts(m["t"])
        if m["kind"] == "alert":
            out.append(_message(t, "alert" if m["stage"] in APPROACH else "now", m["why"], m))
        elif m["kind"] == "update" and m["why"] in UPDATES:
            out.append(_message(t, m["why"], m["why"], m))
        elif "watch" in (m.get("why") or ""):
            out.append(_message(t, "watch", "watch", m))
    return out


def per_wave(ons, msgs, first_prev=None):
    """כרטיס לכל גל. מחזיר (כרטיסים, הודעות ששייכות לגל)"""
    cards, used, prev = [], set(), first_prev
    for o in ons:
        lo = o["t"] - timedelta(minutes=90)
        if prev is not None:
            lo = max(lo, prev + timedelta(minutes=20))
        prev = o["t"]
        mine = [m for m in msgs if lo <= m["t"] <= o["t"] - timedelta(minutes=3) and m["k"] != "now"]
        alerts = [m for m in mine if m["k"] in ("alert", "watch")]
        c = {"t": o["t"].isoformat(timespec="minutes"), "by": o["by"], "lead": None, "err1": None, "err2": None,
             "n": len(mine)}
        if alerts:
            used.update(id(m) for m in mine)
            c["lead"] = round((o["t"] - alerts[0]["t"]).total_seconds() / 60)
            timed = [m for m in mine if m["arr"]]
            if timed:
                c["err1"] = round((o["t"] - timed[0]["arr"]).total_seconds() / 60)
                c["err2"] = round((o["t"] - timed[-1]["arr"]).total_seconds() / 60)
        cards.append(c)
    return cards, used


def before(msgs, t, minutes=90):
    """מה נאמר ב-90 הדקות שלפני t (גם כשזה לא גל נפרד לפי ההגדרה): כמה דקות לפני, וכמה טעתה השעה האחרונה"""
    mine = [m for m in msgs if t - timedelta(minutes=minutes) <= m["t"] <= t - timedelta(minutes=3)]
    alerts, timed = [m for m in mine if m["k"] == "alert"], [m for m in mine if m["arr"]]
    return {"lead": round((t - alerts[0]["t"]).total_seconds() / 60) if alerts else None,
            "err2": round((t - timed[-1]["arr"]).total_seconds() / 60) if timed else None}


def false_alerts(msgs, used, ser, rain):
    out = []
    for m in msgs:
        if m["k"] != "alert" or id(m) in used:
            continue
        end = _ts(m["radar"]) + timedelta(minutes=(m["eta"] or [0, 60])[1] + 30)
        if (not _wet(ser, m["t"] - timedelta(minutes=10), end)
                and not any(m["t"] - timedelta(minutes=20) <= u <= end for u in rain)):
            out.append(m["t"].isoformat(timespec="minutes"))
    return out


def repeats(msgs, ser):
    """"יורד גשם" על גשם שכבר דווח"""
    nows, out = [m for m in msgs if m["k"] == "now"], []
    for a, b in zip(nows, nows[1:]):
        if b["why"] in NOT_REPEAT or b["t"] - a["t"] > timedelta(minutes=90):
            continue
        seg = [(ft, w) for ft, w in ser.items() if a["t"].timestamp() - 600 <= ft <= b["t"].timestamp() - 420]
        last, longest = (seg[0][0] if seg else 0), 0
        for ft, w in seg:
            if w:
                last = ft
            longest = max(longest, (ft - last) / 60)
        if longest < 20:
            out.append(b["t"].isoformat(timespec="minutes"))
    return out


def wrong_cancels(msgs, ser, rain, minutes=60):
    out = []
    for m in msgs:
        if m["k"] == "cancel":
            end = m["t"] + timedelta(minutes=minutes)
            if _wet(ser, m["t"], end) or any(m["t"] <= u <= end for u in rain):
                out.append(m["t"].isoformat(timespec="minutes"))
    return out


def _median(v):
    return round(statistics.median(v), 1) if v else None


def summarize(cards, n_alerts=0, false=(), rep=(), cancels=0, wrong=(), n_msgs=0):
    ok = [c for c in cards if c["lead"] is not None]
    e1, e2 = [abs(c["err1"]) for c in ok if c["err1"] is not None], [abs(c["err2"]) for c in ok if c["err2"] is not None]
    return {"waves": len(cards), "warned": len(ok), "lead_med": _median([c["lead"] for c in ok]),
            "err1_med": _median(e1), "err2_med": _median(e2), "alerts": n_alerts, "false": len(false),
            "repeats": len(rep), "cancels": cancels, "wrong_cancels": len(wrong), "messages": n_msgs}


def score(rows, reports, start=None, end=None, msgs=None):
    """המדד המלא בין start ל-end. msgs: הודעות מהרצה חוזרת, במקום אלה שבשורות.
    גל שהתחיל מיד אחרי start מקבל גם את ההתראות שיצאו לפני start: בלעדיהן הוא נראה כמו גשם בלי התראה"""
    ser = series(rows)
    rain, dry = reports_of(reports)
    tz = _ts(rows[-1]["t"]).tzinfo if rows else None
    inside = lambda t: (start is None or t >= start) and (end is None or t <= end)
    every, known = onsets(ser, rain, dry, tz), [m for m in (messages(rows) if msgs is None else msgs) if end is None or m["t"] <= end]
    ons, msgs = [o for o in every if inside(o["t"])], [m for m in known if inside(m["t"])]
    cards, used = per_wave(ons, known, max((o["t"] for o in every if start is not None and o["t"] < start), default=None))
    false, wrong = false_alerts(msgs, used, ser, rain), wrong_cancels(msgs, ser, rain)
    rep = [t for t in repeats(known, ser) if start is None or _ts(t) >= start.replace(second=0, microsecond=0)]
    out = summarize(cards, sum(m["k"] == "alert" for m in msgs), false, rep, sum(m["k"] == "cancel" for m in msgs),
                    wrong, len(msgs))
    out.update(cards=cards, false_list=false, repeat_list=rep, wrong_list=wrong)
    return out
