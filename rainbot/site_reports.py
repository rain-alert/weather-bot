"""5.6: הדיווחים מהאתר האישי: ירד גשם עכשיו, לפני כמה דקות, או בשעה מסוימת ביממה האחרונה.

הדף יוצר מסמך ב-reports (מי מותר ומה מותר: private/firestore.rules), והבוט קורא את החדשים בתחילת כל ריצה. הדיווח הוא שלך
לכל דבר, כמו "גשם" בטלגרם. הוא נכנס לאותה רשימה, ולכן הוא משפיע על אותם דברים: הלמידה, המדד הרשמי, זיכרון האירועים,
וההחלטה לא לשלוח "יורד גשם" כשכבר דיווחת. מה קורה כשהשעה כבר עברה: reports.timed_report.

התשובה נכתבת למסמך רק אחרי שהמצב של הבוט נשמר (main.save). ריצה שנפלה באמצע תקרא את הדיווח שוב, ודיווח שכבר נכנס
לא ייכנס פעמיים: state["site"]["seen"] = {המזהה של המסמך: התוצאה}
"""
import copy
from datetime import timedelta

from . import wave
from .config import REPORT_MAX_AGE_H, TZ, USER_CONTINUE_MIN
from .reports import timed_report, undo_report
from .storage import parse_ts

KEEP = 60
TOUCHED = ("learn", "wave", "wave_log")       # מה שדיווח יכול לשנות במצב


def poll(state, now, alert_times=(), docs=()):
    """docs = [(מזהה, מסמך)] שעוד לא טופלו. מחזיר את התוצאות. התשובות מחכות ב-state["_answers"] עד שהמצב נשמר"""
    if not docs and not state.get("site"):
        return []
    seen, out, answers = state.setdefault("site", {}).setdefault("seen", {}), [], {}
    docs = sorted(docs, key=lambda d: d[1]["at"])
    undone = {d.get("of") for _, d in docs if d.get("kind") == "undo"}
    for key, d in docs:
        if key not in seen:
            seen[key] = _guarded(state, key, d, now, alert_times, undone)
            out.append(seen[key])
        answers[key] = seen[key]
    # דיווח שהמצב שלו השתנה: בוטל (מהאתר או ב"בטל" בטלגרם), או שדיווח אחר על אותו גשם הוא עכשיו ההתחלה. גם המסמך מתעדכן
    for u in (state.get("learn") or {}).get("user") or []:
        was = seen.get(u.get("id"))
        what = "undone" if u.get("undone") else {"onset": "continued", "continued": "onset"}[was] \
            if (was, bool(u.get("same_as"))) in (("onset", True), ("continued", False)) else was
        if what != was:
            seen[u["id"]] = answers[u["id"]] = what
    state["site"]["seen"] = dict(list(seen.items())[-KEEP:])
    if answers:
        state["_answers"] = answers
    return out


def _guarded(state, key, d, now, alert_times, undone):
    """דיווח שלא נקלט בגלל תקלה לא משאיר חצי שינוי, ולא עוצר את ההתראות"""
    before = copy.deepcopy({k: state[k] for k in TOUCHED if k in state})
    try:
        return _undo(state, d, now) if d.get("kind") == "undo" else _rain(state, key, d, now, alert_times, key in undone)
    except Exception as e:  # noqa: BLE001
        print(f"דיווח מהאתר האישי: {type(e).__name__}: {e}")
        for k in TOUCHED:
            state.pop(k, None)
        state.update(before)
        return "failed"


def _rain(state, key, d, now, alert_times, cancelled):
    if cancelled:
        return "undone"          # בוטל עוד לפני שהבוט קרא אותו
    at = min(d["at"].astimezone(TZ), now)
    t = min(d["t"].astimezone(TZ), at)      # השעון בטלפון יכול להקדים קצת. at הוא השעון של השרת
    if now - t > timedelta(hours=REPORT_MAX_AGE_H):
        return "late"
    what = timed_report(state, t, now, alert_times, exact=d.get("mode") != "now", src="site", id=key,
                        at=at.isoformat(timespec="seconds"), how="about" if d.get("about") else d.get("mode"))
    if what in ("onset", "radar_already") and now - t <= timedelta(minutes=USER_CONTINUE_MIN):
        wave.reported(state, t)
    return what


def _undo(state, d, now):
    u = next((u for u in (state.get("learn") or {}).get("user") or [] if u.get("id") == d.get("of")), None)
    return undo_report(state, now, u["t"]) if u and parse_ts(u.get("t")) else "nothing"
