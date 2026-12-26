"""5.0, שלב 4: מנוע תחזית משופר במצב צל. רץ בכל פריים ליד המנוע הרגיל, לא שולח כלום ולא משנה כלום.

מה שונה מהמנוע הרגיל (כל אחד נרשם ב-"by", כדי לדעת מה עזר):
  cell5    מעקב אחרי תאים בתמונות של 5 דקות (המנוע הרגיל: 10 דקות). תא שנולד קרוב נראה מוקדם יותר, ולפי יותר נקודות.
  confirm  תא עם סיכוי מתחת ל-20% מחכה לפריים שני. בארכיון זה הוריד 5 אזעקות שווא, ועלה 5-10 דקות בשני גלים.
  range    טווח זמן כן לגשם רחוק, לפי הטעויות שנמדדו ב-1-10.12 ונבדקו ב-14-17.12 (RANGE).
  thr      ספים שזזים לכל היותר צעד אחד ביום, ורק כשההבדל ברור. ב-17.12 nearby_dbz עלה מ-25 ל-30 תוך 11 שעות.

התוצאה בשורת ה-JSON של הריצה, במפתח "shadow". scripts/shadow_score.py משווה אותה למנוע הרגיל באותו מדד.
הוא עולה לאוויר רק אחרי 10 גלים חדשים לפחות שבהם הוא טוב יותר, ורק בעדכון נפרד.
"""
from datetime import timedelta

from . import alerts, thresholds
from .analysis import analyze_cells
from .storage import parse_ts

STEP5_S = 300
N5 = 7                       # 30 דקות בתמונות של 5 דקות
MIN5 = 4                     # פחות מזה: אין מסלול תאים
WEAK_CELL_P = 0.20
CONFIRM_GAP_MIN = 12
# (מעל כמה דקות מעכשיו, כמה דקות לפני, כמה אחרי): חצי מהגשמים נפלו בטווח הזה
RANGE = ((45, 20, 20), (30, 12, 20), (20, 10, 20))
THR_MIN_GAIN = 2             # כמה "עלות" הסף החדש חייב לחסוך
THR_EVERY_H = 24


def five(frames):
    """{זמן: שדה} -> (שדות, זמנים) רצופים כל 5 דקות עד האחרון, או None"""
    if not frames:
        return None
    t = max(frames)
    times = []
    while t in frames and len(times) < N5:
        times.append(t)
        t -= STEP5_S
    return ([frames[x] for x in times[::-1]], times[::-1]) if len(times) >= MIN5 else None


def eta_range(mid, age_min=0.0):
    """(שעת ההתחלה הסבירה, המאוחרת) בדקות מעכשיו, או None כשהטווח הרגיל מתאים"""
    if mid is None:
        return None
    left = mid - age_min
    for above, before, after in RANGE:
        if left >= above:
            return [int(round(left - before)), int(round(left + after))]
    return None


def step_thresholds(sh, state, radar_time):
    """אותם מקרים כמו בלמידה הרגילה, אבל צעד אחד ביום ורק כשהסף החדש חוסך THR_MIN_GAIN לפחות"""
    cases = (((state.get("learn") or {}).get("thr") or {}).get("cases")) or {}
    values = sh.setdefault("thr", dict(thresholds.DEFAULTS))
    moved = sh.setdefault("thr_t", {})
    for k in thresholds.DEFAULTS:
        cs, cur = cases.get(k) or [], float(values.get(k, thresholds.DEFAULTS[k]))
        pos, last = sum(c["y"] for c in cs), parse_ts(moved.get(k))
        lim = thresholds.THR_LEARN
        if (pos < lim["min_pos"] or len(cs) - pos < lim["min_neg"]
                or (last is not None and radar_time - last < timedelta(hours=THR_EVERY_H))):
            continue
        target = thresholds.best(cs, k, cur)
        if thresholds.cost(cs, cur) - thresholds.cost(cs, target) < THR_MIN_GAIN:
            continue
        size = lim[k]["range"][2]
        values[k] = round(cur + (size if target > cur else -size), 2)
        moved[k] = radar_time.isoformat(timespec="seconds")
    return values


def candidate(res, frames5, by):
    """התוצאה של המנוע הרגיל, או תא שנראה רק בתמונות של 5 דקות"""
    c = dict(res)
    if alerts.qualifies(res) or not frames5:
        return c
    a = analyze_cells(*frames5, res.get("motion"))["alert"]
    if not a or a["stage"] == "now":       # "יורד עכשיו" נשאר רק של המנוע הרגיל
        return c
    by.append("cell5")
    c.update(src="cell", stage=a["stage"], eta=a["eta"], eta_mid=a["eta_mid"], score=a["score"],
             min_score=a["min_score"], cell=a, peak_dbz=a["peak"], front_km=a["edge_km"], boost=None, nearby=False)
    return c


def weak_cell(c):
    """תא (לא כזה שנולד ליד הבית) שהחיזוי לנקודה כמעט לא רואה מגיע"""
    p = (c.get("nowcast") or {}).get("p")
    return (c.get("src") == "cell" and c["stage"] != "now" and p is not None and p < WEAK_CELL_P
            and not (c.get("cell") or {}).get("popup"))


def step(state, res, frames, radar_time, now, age_min=0.0):
    """פריים אחד. frames: {זמן: שדה} של מכ"ם השירות (כולל תמונות הביניים). מחזיר מילון קצר לשורת ה-JSON, או None"""
    sh, iso = state.setdefault("shadow", {}), radar_time.isoformat(timespec="seconds")
    if sh.get("frame") == iso:
        return None
    sh["frame"] = iso
    by = []
    c = candidate(res, five(frames), by)
    values = step_thresholds(sh, state, radar_time)
    prev, sh["weak"] = parse_ts(sh.get("weak")), None
    st = sh.setdefault("st", {})
    st["learn"] = {"user": (state.get("learn") or {}).get("user") or []}      # "גשם" / "יבש" שלך, לקריאה בלבד
    go, why = False, None
    if c["stage"] is not None and alerts.qualifies(c):
        diag = c.get("diag") or {}
        go, why = alerts.send_decision(st, c["stage"], now, iso, c.get("peak_dbz"), diag.get("max_dbz_4km"),
                                       near={"d10": diag.get("max_dbz_10km"), "up": diag.get("upwind20_km"),
                                             "p": (c.get("nowcast") or {}).get("p")})
        sig = (res.get("thr_sig") or {}).get("nearby_dbz")
        if go and c.get("boost") == "nearby" and sig is not None and sig < values["nearby_dbz"]:
            go, why = False, "thr"
            by.append("thr")
        if weak_cell(c):
            sh["weak"] = iso
            if go and (prev is None or radar_time - prev > timedelta(minutes=CONFIRM_GAP_MIN)):
                go, why = False, "confirm"
                by.append("confirm")
    c["sent_why"] = why if go else None
    alerts.update_state(st, c, now, radar_time, go)
    st.pop("learn", None)
    st["alerts"] = (st.get("alerts") or [])[-1:]
    if c["stage"] is None:
        return None
    rng = eta_range(c.get("eta_mid"), age_min) if c["stage"] != "now" and c.get("eta") else None
    if rng:
        by.append("range")
    out = {"stage": c["stage"], "src": c.get("src"), "eta": c.get("eta"), "eta_mid": c.get("eta_mid"),
           "sent": go, "why": why, "by": by, "rng": rng, "nb": c.get("boost") == "nearby"}
    if values != thresholds.current(state):
        out["thr"] = dict(values)
    return {k: v for k, v in out.items() if v not in (None, [], False)}


def safe_step(*a, **k):
    """הצל לא יכול להפיל את הבוט"""
    try:
        return step(*a, **k)
    except Exception as e:  # noqa: BLE001
        print(f"מצב צל: {type(e).__name__}: {e}")
        return None

