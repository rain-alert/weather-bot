"""5.1: מה שהבוט לומד מכל האירועים יחד, והמבחן שכל לקח צריך לעבור לפני שהוא משפיע על ההודעות.

ארבעה דברים נלמדים, ולכל אירוע משקל שווה (עד 5.0 כל תמונת מכ"ם נספרה בנפרד, וגל איטי שלט בלמידה):
  chance  הסיכוי שיתחיל גשם בשעה הקרובה (רגרסיה לוגיסטית עם כיווץ, features)
  eta     תיקון לזמן ההגעה לפי כמה רחוק הגשם, במקום הכיול של learn.py
  band    טווח זמן שהגשם באמת נופל בו בחצי מהמקרים
  thr     הסף היציב של מנוע הצל ל"גשם באזור"

predict רץ בכל פריים ליד הערכים הרגילים ונרשם בשורת ה-JSON ("brain"). memory.py בודק אחר כך מי צדק.
apply משנה את התוצאה רק כשמתקיימים כל אלה: הדבר מופיע ב-LEARN_APPROVED (האישור של המשתמש), הוא עבר את המבחן על
גלים חדשים, והוא לא הוחזר לאחור מאז. עד אז הכול נרשם ושום דבר לא משתנה.
"""
import math

import numpy as np

from .config import (BRAIN_MIN_GROUPS, BRAIN_RIDGE, EXAM_BACK_N, EXAM_GAIN, EXAM_MIN_WAVES, EXAM_WIN_SHARE, IMMINENT_MIN,
                     LEARN_APPROVED)

KINDS = ("chance", "eta", "band", "thr")
LEADS = (20, 45)             # גבולות הקבוצות של הטווח, בדקות
BAND_Q = (0.25, 0.75)
BAND_MIN_HALF = 5
SHIFT_MAX = 20               # תיקון זמן גדול מזה = חיזוי של מערכת אחרת
FAR_KM = 100.0               # גשם רחוק מזה: אין מה לחזות


# ------------------------------------------------------------------ מה הבוט רואה

def seen(res, prob):
    """התוצאה של הריצה בשמות של שורת ה-JSON, כדי שהלמידה מהלוגים והחיזוי החי ישתמשו באותם נתונים בדיוק"""
    d, m = res.get("diag") or {}, res.get("motion")
    return {"nc": res.get("nowcast"), "nearest15_km": d.get("nearest15_km"), "upwind20_km": d.get("upwind20_km"),
            "speed": round(m["speed"], 1) if m else None, "fc_prob": prob, "score": res.get("score"),
            "stage": res.get("stage"), "src": res.get("src"), "boost": res.get("boost"), "eta": res.get("eta"),
            "eta_mid": res.get("eta_mid"), "scale": res.get("learn_scale"), "conf": ((res.get("conf") or {}).get("level") or " ")[0]}


def seen_row(r):
    """ההפך: שורת JSON -> השדות של התוצאה שהנוסח של ההודעה צריך"""
    return {"stage": r.get("stage"), "eta": r.get("eta"), "eta_mid": r.get("eta_mid"), "score": r.get("score"),
            "nowcast": r.get("nc"), "boost": r.get("boost"), "conf": {"level": "low" if (r.get("conf") or "")[:1] == "l" else None}}


def features(r):
    nc = r.get("nc") or {}
    p = nc.get("p") or 0.0
    km = lambda v: 130.0 if v is None else min(float(v), 130.0)
    return [1.0, (p - 0.5) * 2, math.log1p(km(r.get("nearest15_km"))) - 3, math.log1p(km(r.get("upwind20_km"))) - 3.5,
            (min(r.get("speed") or 0.0, 80.0) - 30) / 20, (r.get("fc_prob") or 0) / 100 - 0.4,
            min(r.get("score") or 0, 5) / 2.5 - 1, 1.0 if r.get("stage") in ("early", "imminent") else 0.0,
            1.0 if (nc.get("eta_mid") or 120) < 60 else 0.0]


def raw_eta(r):
    """זמן ההגעה לפני הכיול של learn.py, בדקות מזמן הפריים. None כשאין זמן ("גשם באזור", "יורד עכשיו")"""
    if r.get("stage") not in ("early", "imminent") or r.get("boost") == "nearby" or not r.get("eta"):
        return None
    mid = r["eta_mid"] if r.get("eta_mid") is not None else sum(r["eta"]) / 2
    return mid / (r.get("scale") or 1.0)


def in_range(r):
    near = r.get("nearest15_km")
    return near is not None and near <= FAR_KM


# ------------------------------------------------------------------ הלמידה

def _logistic(X, y, w):
    b = np.zeros(X.shape[1])
    for _ in range(15):
        z = 1 / (1 + np.exp(-np.clip(X @ b, -30, 30)))
        g = X.T @ (w * (z - y)) + BRAIN_RIDGE * b
        s = np.linalg.solve((X * (w * z * (1 - z) + 1e-9)[:, None]).T @ X + BRAIN_RIDGE * np.eye(len(b)), g)
        b -= s
        if np.abs(s).max() < 1e-5:
            break
    return b


def _median_line(x, r, w):
    """קו (קבוע + לפי מרחק) שממזער טעות מוחלטת, מכווץ לאפס"""
    X, b = np.c_[np.ones(len(x)), np.asarray(x) / 30 - 1], np.zeros(2)
    for _ in range(25):
        u = w / np.maximum(np.abs(r - X @ b), 3)
        b = np.linalg.solve((X * u[:, None]).T @ X + 0.2 * np.eye(2), (X * u[:, None]).T @ r)
    return b


def _quantile(v, w, q):
    s = np.argsort(v)
    c = np.cumsum(w[s])
    return float(v[s][min(len(s) - 1, np.searchsorted(c, q * c[-1]))])


def _lead_group(raw):
    return int(np.digitize(raw, LEADS))


def fit(groups):
    """groups: רשימת קבוצות (גל, או 3 שעות בלי גשם), כל אחת רשימת [דקות עד הגשם או None, זמן גולמי או None, features].
    כל קבוצה שווה אותו דבר, בלי קשר לכמה תמונות יש בה"""
    ex = [(e, 1.0 / len(g), k) for k, g in enumerate(groups) for e in g]
    if len(groups) < BRAIN_MIN_GROUPS:
        return None
    X, w = np.array([e[2] for e, _, _ in ex], float), np.array([v for _, v, _ in ex]) * 3
    y = np.array([1.0 if e[0] is not None and e[0] <= 60 else 0.0 for e, _, _ in ex])
    out = {"n": len(groups), "chance": [round(float(v), 4) for v in _logistic(X, y, w)] if y.any() else None}
    timed = [(e[0], e[1], k) for e, _, k in ex if e[0] is not None and e[1] is not None and abs(e[0] - e[1]) <= 60]
    waves = {}
    for _, _, k in timed:
        waves[k] = waves.get(k, 0) + 1
    out["waves"] = len(waves)
    if len(waves) >= BRAIN_MIN_GROUPS // 3:
        dt, raw = np.array([t[0] for t in timed], float), np.array([t[1] for t in timed], float)
        ks, tw = np.array([t[2] for t in timed]), np.array([1.0 / waves[t[2]] for t in timed])
        out["eta"] = [round(float(v), 3) for v in _median_line(raw, dt - raw, tw)]
        g, out["band"] = np.digitize(raw, LEADS), []
        for k in range(len(LEADS) + 1):
            m = g == k
            m = m if len(set(ks[m])) >= 5 else np.ones(len(raw), bool)
            out["band"].append([round(_quantile((dt - raw)[m], tw[m], q), 1) for q in BAND_Q])
    return out


# ------------------------------------------------------------------ החיזוי

def predict(model, r, shown=None, thr=None):
    """מה שנלמד אומר על הפריים הזה, ולידו מה שהבוט אומר היום. shown: (טווח מוצג, סיכוי מוצג או None).
    p/p0 סיכוי, eta/e0 זמן, b/b0 טווח (הראשון נלמד, עם 0 = של היום), raw = הבסיס ללמידה הבאה"""
    if not model or not in_range(r):
        return None
    out = {}
    if model.get("chance"):
        z = float(np.dot(features(r), model["chance"]))
        out["p"] = round(1 / (1 + math.exp(-max(-30.0, min(30.0, z)))), 3)
        if shown and shown[1] is not None:
            out["p0"] = round(shown[1], 3)
    raw = raw_eta(r)
    if raw is not None:
        out["raw"], out["e0"] = round(raw, 1), round(raw * (r.get("scale") or 1.0), 1)
        if model.get("eta"):
            d = model["eta"][0] + model["eta"][1] * (raw / 30 - 1)
            out["eta"] = round(max(1.0, raw + max(-SHIFT_MAX, min(SHIFT_MAX, d))), 1)
            lo, hi = model["band"][_lead_group(raw)]
            mid = raw + (lo + hi) / 2
            half = max(BAND_MIN_HALF, (hi - lo) / 2)
            out["b"] = [round(max(0.0, mid - half), 1), round(mid + half, 1)]
        if shown and shown[0]:
            out["b0"] = [round(float(v), 1) for v in shown[0]]
    if thr is not None:
        out["thr"] = thr
    return out


# ------------------------------------------------------------------ המבחן

def losses(rows, onset):
    """הטעות של היום ושל הנלמד באירוע אחד: {"chance": [היום, נלמד], ...}. rows: שורות עם "brain", אחת לפריים.
    onset: תחילת הגשם, או None כשלא ירד. נמוך = טוב"""
    acc = {}

    def add(k, now, new):
        acc.setdefault(k, []).append((now, new))

    for r in rows:
        b, dt = r["brain"], None if onset is None else (onset - r["_t"]).total_seconds() / 60
        if b.get("p") is not None and b.get("p0") is not None:
            y = 1.0 if dt is not None and dt <= 60 else 0.0
            add("chance", (b["p0"] - y) ** 2, (b["p"] - y) ** 2)
        if dt is None or b.get("raw") is None or abs(dt - b["raw"]) > 60:
            continue
        if b.get("eta") is not None:
            add("eta", abs(dt - b["e0"]), abs(dt - b["eta"]))
        if b.get("b") and b.get("b0"):
            add("band", _interval(b["b0"], dt), _interval(b["b"], dt))
    return {k: [round(sum(x[i] for x in v) / len(v), 4) for i in (0, 1)] for k, v in acc.items()}


def _interval(b, x):
    """ציון לטווח של 50%: הרוחב, ועוד עונש על כמה הגשם נפל מחוצה לו"""
    return (b[1] - b[0]) + 4 * max(b[0] - x, x - b[1], 0.0)


def verdict(pairs, waves):
    """pairs: [היום, נלמד] לכל אירוע. עובר רק כשיש מספיק גלים, הממוצע טוב יותר ב-EXAM_GAIN לפחות, ההפרש גדול
    מהרעש, והוא מנצח ברוב האירועים"""
    out = {"n": len(pairs), "waves": waves}
    if not pairs:
        return dict(out, res="wait")
    now, new = np.array(pairs, float).T
    d = now - new
    ties = np.abs(d) < 1e-9
    out.update(now=round(float(now.mean()), 4), new=round(float(new.mean()), 4), wins=int((d > 1e-9).sum()),
               losses=int((d < -1e-9).sum()))
    if waves < EXAM_MIN_WAVES:
        return dict(out, res="wait")
    noise = float(d.std(ddof=1) / math.sqrt(len(d))) if len(d) > 1 else float("inf")
    better = d.mean() > max(EXAM_GAIN * now.mean(), noise, 1e-9)
    ok = better and not ties.all() and out["wins"] >= EXAM_WIN_SHARE * (out["wins"] + out["losses"])
    return dict(out, res="pass" if ok else "fail")


def exam(groups, since=None):
    """התוצאה לכל דבר שנלמד. groups: [{"t", "wave", "x": losses}] לפי הזמן. since: {דבר: מתי הוחזר לאחור}, ומאז סופרים מחדש"""
    out = {}
    for k in KINDS:
        after = (since or {}).get(k) or ""
        g = [x for x in groups if k in (x.get("x") or {}) and x["t"] > after]
        out[k] = verdict([x["x"][k] for x in g], sum(bool(x["wave"]) for x in g))
    return out


def supervise(mem, groups, now_iso):
    """מפעיל דבר שאושר ועבר, ומחזיר לאחור דבר פעיל שהתחיל להפסיד. מחזיר [(מה קרה, דבר)] להודעה"""
    on, back = mem.setdefault("on", {}), mem.setdefault("back", {})
    mem["exam"] = exam(groups, back)
    done = []
    for k in KINDS:
        if k in on:
            g = [x["x"][k] for x in groups if k in (x.get("x") or {}) and x["t"] > on[k]][-EXAM_BACK_N:]
            worse = len(g) >= EXAM_BACK_N // 2 and sum(x[1] for x in g) > sum(x[0] for x in g) * (1 + EXAM_GAIN)
            if worse or k not in LEARN_APPROVED:
                del on[k]
                back[k] = now_iso
                done.append(("back", k))
        elif k in LEARN_APPROVED and mem["exam"][k]["res"] == "pass":
            on[k] = now_iso
            done.append(("on", k))
    return done


def active(state, kind):
    return kind in LEARN_APPROVED and kind in ((state.get("mem") or {}).get("on") or {})


def apply(res, state, pred, age_min):
    """מחליף את מה שפעיל. בלי אישור ובלי מבחן שעבר, לא עושה כלום"""
    if not pred:
        return res
    if active(state, "eta") and pred.get("eta") is not None and not res.get("nearby"):
        d = pred["eta"] - pred["e0"]
        res["eta"] = tuple(int(round(max(0.0, x + d))) for x in res["eta"])
        res["eta_mid"] = int(round(pred["eta"]))
        left = res["eta_mid"] - age_min
        res["stage"], res["eta_now"] = "imminent" if left <= IMMINENT_MIN else "early", round(left, 1)
    if active(state, "band") and pred.get("b") and not res.get("nearby"):
        res["band"] = tuple(pred["b"])
    if active(state, "chance") and pred.get("p") is not None:
        res["chance60"] = pred["p"]
    return res
