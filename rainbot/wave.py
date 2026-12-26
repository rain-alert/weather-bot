"""5.0: גל גשם אחד. רישום אחד שמלווה את הגשם אצלך מהרגע שהתחיל ועד שנגמר, עם הגדרה אחת ל"יורד גשם אצלך".

עד 4.2 אותו גשם תואר ב-20 משתנים נפרדים, ולכל חלק בקוד הייתה הגדרה משלו ל"גשם חדש" (15 דקות בזמני הפריימים,
20 דקות בזמני הריצות, 30 דקות בלמידה). לכן 9 מ-35 הודעות "יורד גשם" ב-4.2 היו על גשם שכבר דווח.

ההגדרה (כמו במדד הרשמי, scorecard.py):
  רטוב   20+ dBZ עד 2.5 ק"מ מהבית, במכ"ם השירות.
  גל     מהפריים הרטוב הראשון (או "יורד גשם" שנשלח, או דיווח "גשם") ועד 30 דקות יבשות שנצפו בפועל.
פריים מהגיבוי, פריים שחסר ופריים שנשמר מריצה קודמת הם לא ראיה ליובש: מעבר בין מקורות לא יכול ליצור גשם חדש.

state["wave"] = {"start", "last_wet", "last_near", "dry_since", "ended", "frame", "said", "by"}
  last_near  הפריים האחרון עם 20+ dBZ עד 4 ק"מ     dry_since  הפריים היבש הראשון אחרי הגשם
  said       מתי נשלח "יורד גשם" על הגל הזה        by         radar / message / report
state["wave_log"] = הגלים שנסגרו (עד 60)
"""
from datetime import timedelta

from .config import LEARN_DRY_MIN, THRESH_DBZ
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
    if src != "ims":
        return current(state)
    w, iso = current(state), _iso(radar_time)
    if w and w.get("frame") and parse_ts(w["frame"]) >= radar_time:
        return w
    if at:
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
    return w


def reported(state, t):
    """דיווח "גשם" שלך או של המשפחה"""
    return current(state) or _open(state, t, "report")


def dry_minutes(state):
    """כמה דקות יבשות נצפו ברצף מאז הגשם האחרון בגל הפתוח (0 = עוד יורד / אין מידע)"""
    w = current(state) or {}
    a, b = parse_ts(w.get("dry_since")), parse_ts(w.get("frame"))
    return max(0.0, (b - a).total_seconds() / 60.0) if a and b else 0.0
