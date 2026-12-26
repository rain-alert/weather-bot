"""5.0: הגישה למצב הלמידה (state["learn"]) ולדיווחים ששמורים בו. משותף ל-learn, cards ו-reports"""
from datetime import timedelta

from .config import USER_MATCH_MIN, USER_SAME_EVENT_MIN
from .storage import parse_ts


def _learn(state):
    lr = state.setdefault("learn", {})
    for k, v in (("pending", []), ("samples", []), ("events", []), ("params", {}),
                 ("false_alarms", 0), ("misses", 0), ("verify", []), ("frames", []), ("user", [])):
        lr.setdefault(k, v)
    return lr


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
