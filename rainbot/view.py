"""5.0: מצב אחד לאתר. הבוט מחליט מה קורה עכשיו (לפי גל הגשם ומה שנאמר בטלגרם), והאתר רק מציג.

עד 4.2 האתר הרכיב את המצב בעצמו מ-stage, arrival ו-told, ולפעמים הראה "שקט" בזמן שבטלפון עמדה התראה.

state:  now / imminent / early / stalled / delayed / watch / quiet / blind (אין מכ"ם)
eta:    {"mid", "lo", "hi", "close", "conf"} בשעון, {"nearby": true}, או null
since:  מתי התחיל הגשם / נשלחה ההתראה
"""
from datetime import timedelta

from . import messages, wave
from .config import DELAY_EXPIRE_MIN
from .storage import parse_ts

RAIN_DRY_MIN = 15       # עד כמה דקות יבשות עוד אומרים "יורד"
RAIN_FRESH_MIN = 40     # וכמה זמן מהפריים הרטוב האחרון, גם כשאין פריימים חדשים


def raining(state, now):
    w = wave.current(state)
    last = parse_ts((w or {}).get("last_wet"))
    return (last is not None and w.get("by") != "report" and wave.dry_minutes(state, since_wet=True) < RAIN_DRY_MIN
            and now - last <= timedelta(minutes=RAIN_FRESH_MIN))


def delayed(state, now):
    """אחרי "הגשם מתעכב": עד השעה שנאמרה בהודעה, או עד ההודעה הבאה. ב-28.12 האתר חזר ל"אין התראה" 4 דקות אחרי ההודעה
    של 06:48 (הבוט הפסיק לעקוב אחרי ההתראה), ואחרי "הגשם נגמר" של 09:43 הוא הראה "מתעכב" עוד רבע שעה"""
    at = state.get("delayed_alert")
    t = parse_ts(at)
    if t is None or state.get("cancelled_alert") != at or now - t > timedelta(minutes=DELAY_EXPIRE_MIN):
        return None
    said = (parse_ts(state.get(k)) for k in ("last_alert", "last_now_seen", "rain_ended_at"))
    return None if any(x and x > t for x in said) else at


def _told_eta(told):
    if told.get("kind") == "nearby":
        return {"nearby": True}
    if not told.get("mid"):
        return None
    return {"mid": told["mid"], "lo": told.get("lo") or told["mid"], "hi": told.get("hi") or told["mid"],
            "close": told.get("close"), "conf": told.get("conf")}


def build(state, res, status, now):
    """status: השדות שכבר חושבו (told, arrival, conf, watch, radar_down_since)"""
    told = status.get("told") or {}
    out = {"state": "quiet", "eta": None, "since": None, "told_at": told.get("t"), "upd": told.get("upd")}
    active = told and not told.get("cancelled")
    stage = status.get("stage")
    if res is None:
        return dict(out, state="blind", since=status.get("radar_down_since"))
    if stage == "now" or raining(state, now):
        return dict(out, state="now", since=(wave.current(state) or {}).get("start"), eta=None)
    if active:
        mid = parse_ts(told.get("mid"))
        soon = mid is not None and mid - now <= timedelta(minutes=20)
        st = "stalled" if told.get("stalled") else "imminent" if soon or told.get("stage") == "imminent" else "early"
        eta = _told_eta(told)
        if st == "stalled" and eta:
            eta["conf"] = "low"          # נאמר במפורש שזו הערכה גסה
        return dict(out, state=st, eta=eta, since=told.get("t"))
    if stage in ("early", "imminent"):
        a = status.get("arrival")
        return dict(out, state=stage, eta=dict(a, conf=status.get("conf")) if a and not a.get("nearby") else a)
    if since := delayed(state, now):
        return dict(out, state="delayed", since=since)
    if status.get("watch"):
        return dict(out, state="watch")
    return dict(out, cancelled_at=told.get("cancelled_at") if told.get("cancelled") else None)


def facts(res, on):
    """מה שהאתר מראה על הגשם שבדרך, באותם מספרים כמו בהודעה: סיכוי מכויל, ועוצמה מעל הבית"""
    nc = (res or {}).get("nowcast")
    return {"chance": round(messages.chance(nc["p"]), 2) if on and nc and nc.get("p") is not None else None,
            "home_dbz": round(messages.expected_dbz(res), 1) if on else None}


# 5.3: כל מה שהאתר הציבורי מקבל. שדה חדש ב-status לא מגיע לציבור עד שמוסיפים אותו כאן
PUBLIC = ("updated", "radar", "radar_src", "radar_down_since", "ims_down_since", "rain_ended_at", "nearest15_km",
          "front_km", "heading", "speed", "home_dbz", "intensity_trend", "chance", "report", "push")
PUBLIC_IN = {"now": ("state", "since", "told_at", "upd", "cancelled_at"), "nowcast": ("dur",), "watch": ("eta", "front_km"),
             "frames": ("bounds",)}
PUBLIC_ETA = ("mid", "lo", "hi", "close", "conf", "nearby")


def public(status):
    """public.json: מצב ההתראה עכשיו, בלי הודעות, היסטוריה, למידה, דיווחים, שלבים פנימיים או בריאות המקורות.
    report: הקוד הגלוי של כפתור הדיווח באתר (config.PUBLIC_REPORT_CODE), לא של המשפחה.
    push: המפתח הציבורי של ההתראות לטלפונים (push.py)"""
    pick = lambda d, keys: {k: d[k] for k in keys if d.get(k) is not None} if d else None
    out = pick(status, PUBLIC)
    out.update({k: pick(status.get(k), keys) for k, keys in PUBLIC_IN.items()})
    out["now"]["eta"] = pick(status["now"].get("eta"), PUBLIC_ETA)
    out["trend"] = [pick(r, ("t", "n15")) for r in status.get("trend") or []]
    if out["frames"]:
        out["frames"]["list"] = [pick(f, ("t", "file")) for f in status["frames"]["list"]]
    return out
