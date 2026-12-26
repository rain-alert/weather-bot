"""דיווחי "גשם" / "יבש" וביטולם: מה הם משנים בלמידה (5.0: הופרד מ-learn.py).
קריאת ההודעות מטלגרם: feedback.py. לחיצות המשפחה: family.py"""
from datetime import timedelta

from .config import NOW_CLEAR_FRAMES_MIN, USER_CONTINUE_MIN
from .learn import _evaluate, _refit, now_alert_times
from .learn_state import _learn, _user_rain_before
from .storage import parse_ts

UNDO_MAX_H = 12


def _same_rain(state, prev_rain, t):
    """30.11: "גשם" שני אחרי הפוגה של חצי שעה נספר כ"אותו גשם" (החלון היה 90 דקות). עכשיו: אותו גשם
    רק אם הוא עד USER_CONTINUE_MIN דקות אחרי הקודם, או שהמכ"ם ראה גשם מעל הבית ממש לפני"""
    pt = parse_ts(prev_rain.get("t")) if prev_rain else None
    if pt is None:
        return False
    if t - pt <= timedelta(minutes=USER_CONTINUE_MIN):
        return True
    now_radar = parse_ts(state.get("last_now_radar"))
    return now_radar is not None and t - now_radar < timedelta(minutes=NOW_CLEAR_FRAMES_MIN)


def user_report(state, kind, t, alert_times=()):
    """דיווח שלך: "rain" (התחיל לרדת אצלי) או "dry" (לא יורד אצלי). מחזיר תיאור קצר למה שנעשה.
    rain: אם המכ"ם עוד לא ראה גשם אצלך, זו התחלת הגשם לכל דבר (החיזויים נבדקים מול השעה שלך).
          אם המכ"ם כבר ראה, נרשם ההפרש בין המכ"ם למציאות.
    dry:  נספר כהתראת שווא אם הייתה התראה בשעה האחרונה"""
    lr = _learn(state)
    entry = {"t": t.isoformat(timespec="seconds"), "kind": kind}
    prev_rain = _user_rain_before(lr, t)
    lr["user"] = (lr["user"] + [entry])[-100:]
    if kind == "rain" and prev_rain is not None and not lr.get("wet") and _same_rain(state, prev_rain, t):
        # 29.11: "גשם" שני ב-17:58 אחרי "גשם" ב-17:43 נספר כהתחלה חדשה (ופספוס שני). זה אותו גשם
        entry["evaluated"] = True
        entry["same_as"] = prev_rain["t"]
        return "continued"
    tent = lr.pop("tent", None) if kind in ("rain", "dry") else None
    if kind == "dry" and tent:
        # 3.6: "יבש" אחרי התחלה זמנית לפי 4 ק"מ: הגשם עבר ליד הבית ולא אצלך. לא נרשמת התחלת גשם.
        # ממשיכים לחכות לגשם מעל הבית (wet=False), ובשעה הקרובה גשם עד 4 ק"מ לבד לא נרשם כהתחלה
        entry["tent_dropped"] = tent["t"]
        lr["wet"] = False
        if tent.get("dry_since"):
            lr["dry_since"] = tent["dry_since"]
        lr["tent_block"] = (t + timedelta(minutes=60)).isoformat(timespec="seconds")
    if kind == "rain" and tent:
        # 3.6: התחלה זמנית לפי 4 ק"מ, ואז דיווחת "גשם": הזמן שלך קובע
        ev = _evaluate(lr, t, alert_times, now_alert_times(state), rep=True)
        ev["by"] = "user"
        entry["evaluated"] = True
        return "onset"
    if kind == "rain":
        if lr.get("wet"):
            ev = lr.get("last_event")
            on = parse_ts(ev["onset"]) if ev else None
            if on and timedelta(0) <= t - on <= timedelta(minutes=90):
                entry["radar_lag"] = round((t - on).total_seconds() / 60.0, 1)
            entry["evaluated"] = True
            return "radar_already"
        ev = _evaluate(lr, t, alert_times, now_alert_times(state), rep=True)
        ev["by"] = "user"
        entry["evaluated"] = True
        return "onset"
    if kind == "dry":
        recent = [a for a in alert_times if a and timedelta(0) <= t - a <= timedelta(minutes=60)]
        if recent and prev_rain is None:
            lr["user_false"] = lr.get("user_false", 0) + 1
            entry["false"] = True
            return "false_alarm"
        if recent:      # ירד אצלך בשעה וחצי האחרונות: הגשם נעצר באמצע סערה, ההתראה לא הייתה שווא
            return "paused"
        return "noted"
    return "unknown"


def undo_report(state, t, target=None):
    """30.11: ביטול דיווח שלך ("בטל" בטלגרם). מבטל את הדיווח האחרון (או את target) עד UNDO_MAX_H שעות
    לפני t: הדיווח נשאר ברשימה עם undone, ואם הוא פתח גשם - האירוע, הפספוס, הדגימות שלו ורוחב הטווח
    שהוא שינה חוזרים למה שהיו. מחזיר undone או nothing"""
    lr = _learn(state)
    u = None
    for x in reversed(lr["user"]):
        xt = parse_ts(x.get("t"))
        if x.get("undone") or xt is None or xt > t or x.get("src") == "family":
            continue
        if target is not None and x.get("t") != target:
            continue
        if t - xt <= timedelta(hours=UNDO_MAX_H):
            u = x
        break
    if u is None:
        return "nothing"
    u["undone"] = True
    ut = parse_ts(u["t"])
    if u.get("kind") == "dry" and u.get("false"):
        lr["user_false"] = max(0, lr.get("user_false", 0) - 1)
    if u.get("kind") != "rain" or u.get("same_as"):
        return "undone"
    on = ut.isoformat(timespec="minutes")
    idx = [i for i, e in enumerate(lr["events"]) if e.get("onset") == on and e.get("by") == "user"]
    if not idx:
        return "undone"
    _undo_event(state, lr, ut, idx[-1])
    _promote_after(state, lr, u["t"])
    return "undone"


def _promote_after(state, lr, undone_t):
    """1.12: לחיצת משפחה ב-00:07 ו"גשם" ב-00:09 נרשמו כ"אותו גשם" של 23:53 שבוטל, ונשארו בלי אירוע.
    הדיווח המוקדם ביותר שנשען (גם דרך שרשרת) על הדיווח שבוטל הופך להתחלת הגשם, והשאר מצביעים עליו"""
    chain, first = {undone_t}, None
    for x in lr["user"]:
        if x.get("undone") or x.get("kind") != "rain" or x.get("same_as") not in chain:
            continue
        chain.add(x["t"])
        if first is None:
            first = x
            x.pop("same_as", None)
        else:
            x["same_as"] = first["t"]
    if first is None:
        return
    ft = parse_ts(first["t"])
    alerts = [parse_ts(a.get("t")) for a in state.get("alerts", [])]
    ev = _evaluate(lr, ft, [a for a in alerts if a and a <= ft], now_alert_times(state), rep=True)
    ev["by"] = "family" if first.get("src") == "family" else "user"


def _undo_event(state, lr, ut, i):
    ev = lr["events"].pop(i)
    if ev.get("alert_lead") is None and lr.get("misses", 0) > 0:
        lr["misses"] -= 1
    lr["samples"] = [x for x in lr["samples"] if not (
        parse_ts(x.get("m")) and abs((parse_ts(x["m"]) + timedelta(minutes=x["obs"]) - ut).total_seconds()) < 90)]
    sys_p = lr["params"].setdefault("system", {})
    if ev.get("spread") and abs(float(sys_p.get("spread", 0)) - ev["spread"][1]) < 1e-3:
        sys_p["spread"] = ev["spread"][0]       # רק אם שום אירוע אחר לא שינה אותו מאז
    _refit(lr, update_spread=False)
    lr["last_event"] = dict(lr["events"][-1]) if lr["events"] else None
    if lr.get("reported") == ev["onset"]:
        lr["reported"] = lr["last_event"]["onset"] if lr["last_event"] else None
