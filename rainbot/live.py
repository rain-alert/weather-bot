"""3.2: הודעה חיה - עדכון ההתראה האחרונה בטלגרם בכל פריים חדש, במקום הודעות חדשות.

state["live"] = {"id", "kind", "t", "radar", "stage", "miss", "cancelled", "arr", "until"}
2.12: עורכים רק עד "until" (סוף הטווח שהוצג + 10 דק'), וכשזמן ההגעה זז ב-20+ דקות שולחים הודעה חדשה
"""
from datetime import timedelta

from . import messages, telegram
from .alerts import qualifies
from .config import LIVE_AFTER_WINDOW_MIN, LIVE_CANCEL_FRAMES, LIVE_MAX_MIN, LIVE_SHIFT_MAX_MIN, NC_MISS_P
from .storage import parse_ts

APPROACH = ("early", "imminent")


def remember(state, res, now, radar_iso, sent):
    """אחרי התראה שנשלחה: שומרים את ההודעה לעדכון אם היא על גשם שמתקרב"""
    if not sent:
        return
    if res["stage"] in APPROACH and telegram.LAST.get("id"):
        state["live"] = {"id": telegram.LAST["id"], "kind": telegram.LAST.get("kind", "photo"),
                         "t": now.isoformat(timespec="seconds"), "radar": radar_iso, "stage": res["stage"],
                         "miss": 0, "cancelled": False, "mkind": msg_kind(res), "src": res.get("src") or "system"}
        arr = _arrival(res, now, radar_iso)
        if arr:
            # 2.12: עורכים רק עד סוף הטווח שהוצג (ועוד קצת), ולא 90 דקות כמו ההודעה של 08:37 שנערכה עד 10:07
            mid, hi = arr
            state["live"].update(arr=mid.isoformat(timespec="seconds"),
                                 until=min(hi + timedelta(minutes=LIVE_AFTER_WINDOW_MIN),
                                           now + timedelta(minutes=LIVE_MAX_MIN)).isoformat(timespec="seconds"))
    else:
        state.pop("live", None)       # "כעת" או בלי מזהה: אין מה לעדכן


def msg_kind(res):
    """3.4: סוג ההודעה. עריכה לא מחליפה סוג: "גשם באזור" שונה מ"גשם בדרך" (מערכת או תא)"""
    return "nearby" if res.get("nearby") else "approach"


def _arrival(res, now, radar_iso):
    """זמן ההגעה שמוצג בהודעה, בשעון: (חציון, סוף הטווח) או None"""
    rt = parse_ts(radar_iso)
    if not res.get("eta") or rt is None or res.get("nearby"):
        return None
    age = max(0.0, (now - rt).total_seconds() / 60.0)
    mid, _lo, hi = messages.display_eta(res["eta"], res.get("eta_mid"), age, messages.wide_window(res))
    return now + timedelta(minutes=mid), now + timedelta(minutes=hi)


def active(state, now):
    live = state.get("live")
    t = parse_ts((live or {}).get("t"))
    until = parse_ts((live or {}).get("until")) if live else None
    if until is not None and now > until:
        state.pop("live", None)
        return None
    if not live or t is None or now - t > timedelta(minutes=LIVE_MAX_MIN):
        state.pop("live", None)
        return None
    return live


def resume(state, now, why):
    """אחרי "כבר לא צפוי", גשם שחוזר מקבל התראה חדשה עם צלצול (ולא רק עריכה שקטה)"""
    live = active(state, now)
    return bool(live and live.get("cancelled") and why == "cooldown")


def _user_rain_since(state, t):
    """כתבת "גשם" בטלגרם אחרי t (ולא "יבש" אחריו)"""
    if t is None:
        return False
    for u in reversed(((state.get("learn") or {}).get("user")) or []):
        if u.get("undone"):
            continue
        ut = parse_ts(u.get("t"))
        if ut is None or ut < t:
            return False
        if u.get("kind") == "dry":
            return False
        if u.get("kind") == "rain":
            return True
    return False


def no_rain_coming(res):
    nc = res.get("nowcast")
    return res["stage"] is None and not res.get("watch") and not (nc and nc["p"] >= NC_MISS_P)


def stamp(radar_time, now, sent=None, change=None):
    """2.12: גם שעת השליחה. טלגרם מציג רק את שעת השליחה המקורית, ולא היה ברור מתי ההודעה נכתבה.
    3.4: ושורה קצרה של מה השתנה בעדכון הזה ("הוקדם ב-8 דק'")"""
    s = f"נשלח {sent.strftime('%H:%M')} · " if sent else ""
    c = f" · {change}" if change else ""
    return f"\n🔄 <i>{s}עודכן {now.strftime('%H:%M')} (מכ\"ם {radar_time.strftime('%H:%M')}){c}</i>"


def change_text(old_arr, new_arr):
    """3.4: "הוקדם ב-8 דק'" / "נדחה ב-6 דק'", או None כשהשינוי קטן מ-3 דקות"""
    if old_arr is None or new_arr is None:
        return None
    d = int(round((new_arr - old_arr).total_seconds() / 60.0))
    if abs(d) < 3:
        return None
    return f"נדחה ב-{d} דק'" if d > 0 else f"הוקדם ב-{-d} דק'"


def _user_dry_after(state, t):
    """3.4: זמן הדיווח "יבש" האחרון שלך אחרי t (בלי "גשם" אחריו), או None"""
    if t is None:
        return None
    for u in reversed(((state.get("learn") or {}).get("user")) or []):
        if u.get("undone") or u.get("src") == "family":
            continue
        ut = parse_ts(u.get("t"))
        if ut is None or ut < t:
            return None
        if u.get("kind") == "rain":
            return None
        if u.get("kind") == "dry":
            return ut
    return None


def _view(res, live):
    """3.4: ההודעה נשארת באותה כותרת. ב-20:52 (3.12) "תא גשם מגיע" נערך ל"גשם בעוד" כשהחישוב עבר מהתא
    למערכת. מציגים את העדכון בשם המקור המקורי"""
    src = live.get("src") or "system"
    if (res.get("src") or "system") == src:
        return res
    v = dict(res, src=src)
    if src != "cell":
        v["cell"] = None
    return v


def update(state, res, radar_time, now, radar_iso, gauge=None, send=None):
    """מעדכן את ההודעה החיה לפי הפריים הנוכחי. מחזיר "edit" / "cancel" / None (לא נעשה כלום)"""
    live = active(state, now)
    if not live or live.get("radar") == radar_iso:
        return None
    send = send or telegram.edit_message
    if _user_rain_since(state, parse_ts(live.get("t"))):
        # 30.11: כתבת "גשם" ב-19:34, וב-19:37 ההודעה נערכה ל"מגיע בין 19:50 ל-20:23" (המעקב עבר
        # מהתא הקרוב למערכת רחוקה יותר). כשכבר יורד אצלך, ההודעה המקורית נשארת ולא נערכת יותר
        state.pop("live", None)
        return None
    same_kind = msg_kind(res) == live.get("mkind", msg_kind(res))
    if qualifies(res) and res["stage"] in APPROACH and not same_kind and live.get("mkind") == "nearby":
        # 3.4: "גשם באזור" הפך לגשם בדרך עם זמן הגעה: הודעה חדשה (עם צלצול) ולא עריכה שקטה
        state.pop("live", None)
        state["realert"] = now.isoformat(timespec="seconds")
        state.pop("realert_dir", None)
        return "kind_changed"
    if qualifies(res) and res["stage"] in APPROACH and same_kind:
        live["miss"] = 0
        if live.get("cancelled"):
            return None               # תטופל כהתראה חדשה (resume)
        arr = _arrival(res, now, radar_iso)
        old_arr = parse_ts(live.get("arr"))
        if arr and old_arr and abs((arr[0] - old_arr).total_seconds()) > LIVE_SHIFT_MAX_MIN * 60:
            # 2.12: התחזית זזה הרבה (למשל 10:10 -> 10:45). עריכה שקטה של הודעה ישנה לא מורגשת ומבלבלת,
            # אז מפסיקים לערוך ומבקשים התראה חדשה (עם צלצול) בפריים הבא
            state.pop("live", None)
            state["realert"] = now.isoformat(timespec="seconds")
            state["realert_dir"] = "later" if arr[0] > old_arr else "earlier"      # 3.4: לכותרת "עדכון"
            return "shifted"
        view = _view(res, live)
        msg = messages.build_message(view, radar_time, now, gauge)
        dry = _user_dry_after(state, parse_ts(live.get("t")))
        if dry:
            # 3.4: כתבת "יבש" בזמן שההתראה פעילה (14:17, 20:53 ב-3.12): ההודעה אומרת שזה עוד לא הגיע
            msg += f"\n🌤️ עדיין לא הגיע אצלך (דיווחת {dry.strftime('%H:%M')})"
        shown_arr = parse_ts(live.get("shown_arr")) or old_arr
        msg += stamp(radar_time, now, parse_ts(live.get("t")), change_text(shown_arr, arr[0] if arr else None))
        if send(live["id"], live["kind"], msg) in ("ok", "maybe"):
            live.update(radar=radar_iso, stage=res["stage"])
            if arr:
                live["shown_arr"] = arr[0].isoformat(timespec="seconds")
            return "edit"
        return None
    if (no_rain_coming(res) or (qualifies(res) and res["stage"] in APPROACH and not same_kind)) \
            and not live.get("cancelled"):
        # 3.4: גם הודעת "תא גשם בעוד דקות ספורות" שהחישוב הפך ל"גשם באזור" (23:52, 12:48 ב-3.12) נחשבת
        # כ"הגשם כבר לא בדרך" ולא נערכת ל"גשם באזור"
        live["miss"] = live.get("miss", 0) + 1
        live["radar"] = radar_iso
        if live["miss"] >= LIVE_CANCEL_FRAMES:
            if send(live["id"], live["kind"], messages.live_cancel_message(radar_time, now)) in ("ok", "maybe"):
                live["cancelled"] = True
                return "cancel"
    return None
