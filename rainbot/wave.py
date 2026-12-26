"""5.0: גל גשם אחד. רישום אחד שמלווה את הגשם אצלך מהרגע שהתחיל ועד שנגמר, עם הגדרה אחת ל"יורד גשם אצלך".

עד 4.2 אותו גשם תואר ב-20 משתנים נפרדים, ולכל חלק בקוד הייתה הגדרה משלו ל"גשם חדש" (15 דקות בזמני הפריימים,
20 דקות בזמני הריצות, 30 דקות בלמידה). לכן 9 מ-35 הודעות "יורד גשם" ב-4.2 היו על גשם שכבר דווח.

ההגדרה (כמו במדד הרשמי, scorecard.py):
  רטוב   20+ dBZ עד 2.5 ק"מ מהבית, במכ"ם השירות.
  גל     מהפריים הרטוב הראשון (או "יורד גשם" שנשלח, או דיווח "גשם") ועד 30 דקות יבשות שנצפו בפועל.
פריים מהגיבוי, פריים שחסר ופריים שנשמר מריצה קודמת הם לא ראיה ליובש: מעבר בין מקורות לא יכול ליצור גשם חדש.

state["wave"] = {"start", "last_wet", "last_near", "dry_since", "ended", "frame", "said", "by", "lull"}
  last_near  הפריים האחרון עם 20+ dBZ עד 4 ק"מ     dry_since  הפריים היבש הראשון אחרי הגשם
  said       מתי נשלח "יורד גשם" על הגל הזה        by         radar / message / report
  lull       ההפסקה האחרונה של 20+ דקות בתוך הגל: מתי היא נגמרה
state["wave_log"] = הגלים שנסגרו (עד 60)

"יורד גשם" נשלח פעם אחת לכל גל (already_said), ושוב רק אחרי הפסקה של 20+ דקות שנצפתה, או אחרי שכתבת "יבש".
"""
from datetime import timedelta

from .config import IMS_OUTAGE_MIN, LEARN_DRY_MIN, THRESH_DBZ, WAVE_LULL_MIN
from .storage import parse_ts

LOG_KEEP = 60


def _iso(t):
    return t.isoformat(timespec="seconds")


def current(state):
    """הגל הפתוח, או None"""
    w = state.get("wave")
    return w if w and not w.get("ended") else None


def _open(state, t, by):
    old = state.get("wave")
    if old:
        state["wave_log"] = (state.get("wave_log") or [])[-(LOG_KEEP - 1):] + [old]
    state["wave"] = {"start": _iso(t), "last_wet": _iso(t), "by": by}
    return state["wave"]


def track(state, radar_time, src, at, house):
    """פעם אחת לכל פריים של מכ"ם השירות. at: יש 20+ dBZ עד 2.5 ק"מ. house: העוצמה עד 4 ק"מ"""
    w, iso = current(state), _iso(radar_time)
    if src == "ims":
        state["wave_ims"] = iso
    else:      # הגיבוי הוא ראיה רק כשמכ"ם השירות נפל לזמן ארוך. מעבר קצר בין מקורות לא יוצר הפסקה
        seen = parse_ts(state.get("wave_ims"))
        if seen is not None and radar_time - seen < timedelta(minutes=IMS_OUTAGE_MIN):
            return w
    if w and w.get("frame") and parse_ts(w["frame"]) >= radar_time:
        return w
    if at:
        if w and dry_minutes(state, since_wet=True) >= WAVE_LULL_MIN:
            w["lull"] = iso
        w = w or _open(state, radar_time, "radar")
        w["last_wet"] = iso
        w.pop("dry_since", None)
    elif w:
        w.setdefault("dry_since", iso)
        if radar_time - parse_ts(w["dry_since"]) >= timedelta(minutes=LEARN_DRY_MIN):
            w["ended"] = iso
    if w:
        w["frame"] = iso
        if (house or 0.0) >= THRESH_DBZ:
            w["last_near"] = iso
    return current(state)


def said_now(state, now, radar_time):
    """נשלח "יורד גשם" (או שנרשם כאילו נשלח, כי כבר דיווחת)"""
    w = current(state) or _open(state, radar_time, "message")
    w["said"] = _iso(now)
    if parse_ts(w["last_wet"]) <= radar_time:      # גם גשם 3-4 ק"מ מהבית: מה שנאמר עליו "יורד" נחשב רטוב
        w["last_wet"] = _iso(radar_time)
        w.pop("dry_since", None)
    return w


def reported(state, t):
    """דיווח "גשם" שלך או של המשפחה"""
    return current(state) or _open(state, t, "report")


def already_said(state):
    """"יורד גשם" כבר נשלח על הגשם הזה, ומאז לא הייתה הפסקה של WAVE_LULL_MIN דקות"""
    w = current(state)
    said = parse_ts((w or {}).get("said"))
    if said is None:
        return False
    lull = parse_ts(w.get("lull"))
    return not (lull is not None and lull > said) and dry_minutes(state, since_wet=True) < WAVE_LULL_MIN


def dry_minutes(state, since_wet=False):
    """כמה דקות יבשות נצפו ברצף מאז הגשם האחרון בגל הפתוח (0 = עוד יורד / אין מידע).
    since_wet: מהפריים הרטוב האחרון, ולא מהיבש הראשון (כמו במדד הרשמי)"""
    w = current(state) or {}
    if not w.get("dry_since"):
        return 0.0
    a, b = parse_ts(w["last_wet"] if since_wet else w["dry_since"]), parse_ts(w.get("frame"))
    return max(0.0, (b - a).total_seconds() / 60.0) if a and b else 0.0
