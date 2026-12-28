"""5.0: הגישה למצב הלמידה (state["learn"]) ולדיווחים ששמורים בו. משותף ל-learn, cards, reports, family ו-site_reports"""
import copy
import os
import traceback
from datetime import timedelta

from .config import REPORTS_KEEP, USER_MATCH_MIN, USER_SAME_EVENT_MIN
from .storage import parse_ts


TOUCHED = ("learn", "wave", "wave_log", "family")       # מה שדיווח יכול לשנות במצב


def guarded(state, who, read, *args):
    """תקלה בקריאת דיווח לא משאירה חצי שינוי במצב, ולא עוצרת את ההתראות. מחזיר None בתקלה. ללוג, שפתוח לכולם, נכתב רק
    סוג התקלה ואיפה היא קרתה, בלי מה שהיה בדיווח"""
    before = copy.deepcopy({k: state[k] for k in TOUCHED if k in state})
    try:
        return read(*args)
    except Exception as e:  # noqa: BLE001
        at = traceback.extract_tb(e.__traceback__)[-1]
        print(f"{who}: {type(e).__name__} ({os.path.basename(at.filename)}:{at.lineno})")
        for k in TOUCHED:
            state.pop(k, None)
        state.update(before)
        return None


def _learn(state):
    lr = state.setdefault("learn", {})
    for k, v in (("pending", []), ("samples", []), ("events", []), ("params", {}),
                 ("false_alarms", 0), ("misses", 0), ("verify", []), ("frames", []), ("user", [])):
        lr.setdefault(k, v)
    return lr


def newest(user):
    """הדיווחים האחרונים, לפי הסדר. כשהרשימה מלאה יוצאות קודם לחיצות ישנות מהאתר הציבורי שרק אישרו גשם שכבר נרשם (5.7):
    בגשם אחד יכולות להגיע עשרות, והן לא ידחקו החוצה את הדיווחים שלך ושל המשפחה"""
    over = len(user) - REPORTS_KEEP
    if over <= 0:
        return user
    drop = set([i for i, u in enumerate(user) if u.get("pub") and u.get("same_as")][:over])
    return [u for i, u in enumerate(user) if i not in drop][-REPORTS_KEEP:]


def _recent_user(lr, kind, t, minutes=USER_MATCH_MIN):
    for u in reversed(lr.get("user", [])):
        if u.get("undone"):
            continue
        ut = parse_ts(u.get("t"))
        if u.get("kind") == kind and ut and abs((t - ut).total_seconds()) <= minutes * 60:
            return u
    return None


def _user_rain_before(lr, t, minutes=USER_SAME_EVENT_MIN):
    """הדיווח "גשם" האחרון שלך עד minutes לפני t, אם לא דיווחת "יבש" אחריו. אחרת None"""
    for u in reversed(lr.get("user", [])):
        if u.get("undone"):
            continue
        ut = parse_ts(u.get("t"))
        if not ut or ut > t:
            continue
        if t - ut > timedelta(minutes=minutes):
            return None
        if u.get("kind") == "dry":
            return None
        if u.get("kind") == "rain":
            return u
    return None
