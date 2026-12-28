"""מעקב אחרי ההתראה האחרונה (מוקדמת / מיידית / "גשם באזור") עד שהגשם מגיע.

3.2-3.4: ההודעה נערכה בשקט בכל פריים. 3.5: אף פעם לא עורכים. כל שינוי משמעותי נשלח כהודעה חדשה
בתשובה להתראה (עם צלצול), ושינוי קטן לא שולח כלום:
  - עדכון רק כשזמן ההגעה זז לפחות max(8 דק', רבע מהזמן שנשאר), ורק אחרי שגם הפריים הבא מראה את
    אותו כיוון (מקדים / מתעכב). קפיצה של פריים אחד לא שולחת הודעה.
  - הגשם מקדים ומגיע בתוך 15 דקות: עדכון מיד, בלי לחכות.
  - לכל היותר עדכון אחד בכל 10 דקות (חוץ מדחוף). העדכון הממתין נשלח בפריים שאחרי.
  - זמן ההגעה קופץ (3 חיזויים אחרונים רחוקים ביותר מ-20 דק'): הודעה אחת "לא ברור, כנראה בין X ל-Y",
    ואז שקט עד שזה מתבהר (הודעה עם הזמן החדש) או שיש גשם עד 4 ק"מ ("עלול להתחיל בכל רגע").
  - שני פריימים בלי גשם בדרך: "כבר לא צפוי" (הודעה חדשה). גשם שחוזר עד 15 דקות אחר כך = עדכון רגיל.

5.0:
  - ביטול כשיש עוד גשם עד DELAY_NEAR_KM: במקום "כבר לא צפוי" נשלח "מתעכב" (delayed), עם שעה שאחריה זה כנראה
    עבר לידנו. לא נשלח ביטול אחריו. מ-7 הביטולים השגויים מאז 3.3, ב-3 הגשם היה עד 7 ק"מ מהבית.
  - דחייה שנייה כשהגשם עד STALL_NEAR_KM: הודעה אחת "הגשם נתקע" (stalled), ואז שקט עד שהוא ממש קרוב או מעל הבית. ב-17.12
    בין 06:30 ל-08:33 נשלחו 11 הודעות על קו גשם שעמד 4 עד 8 ק"מ מהבית.

state["live"] = {"id", "kind", "t", "radar", "stage", "miss", "cancelled", "cancelled_at", "mkind", "src",
                 "arr" (זמן ההגעה שנאמר לאחרונה), "until", "pend", "last_upd", "unclear", "close", "n_upd",
                 "late" (כמה פעמים נאמר "מאוחר"), "stalled", "delayed" (נאמר "מתעכב" ולא "כבר לא צפוי")}
"""
from datetime import timedelta

from . import learn, messages, telegram
from .alerts import qualifies
from .config import (DELAY_EXPIRE_MIN, DELAY_NEAR_KM, STALL_NEAR_KM, CANCEL_REPEAT_MAX, CANCEL_REPEAT_WINDOW_MIN, EARLY_CANCEL_NEAR_KM, EARLY_CANCEL_WEAK_KM,
                     KIND_CHANGE_NEAR_KM, LIVE_AFTER_WINDOW_MIN, LIVE_CANCEL_FRAMES, LIVE_MAX_MIN, LIVE_TRACK_MAX_MIN,
                     DRIZZLE_DBZ, LIVE_OVERDUE_CANCEL_MIN, LIVE_OVERDUE_MIN, NC_MISS_P, UPD_GAP_MIN, UPD_OVERDUE_MAX_MIN, UPD_OVERDUE_MIN, UPD_MIN_SHIFT_MIN, UPD_REL_SHIFT, UPD_RESUME_MIN, UPD_URGENT_MIN)
from .storage import parse_ts

APPROACH = ("early", "imminent")


def remember(state, res, now, radar_iso, sent):
    """אחרי התראה שנשלחה: עוקבים אחריה אם היא על גשם שמתקרב"""
    if not sent:
        return
    if res["stage"] == "now" or res.get("sent_why") in ("first", "new_episode"):
        state.pop("cancels", None)     # 4.1.4: גשם מעל הבית או אירוע חדש: סופרים ביטולים מחדש
    if res["stage"] in APPROACH and telegram.LAST.get("id"):
        state["live"] = {"id": telegram.LAST["id"], "kind": telegram.LAST.get("kind", "photo"),
                         "t": now.isoformat(timespec="seconds"), "radar": radar_iso, "stage": res["stage"],
                         "miss": 0, "cancelled": False, "mkind": msg_kind(res), "src": res.get("src") or "system",
                         "n_upd": 0, "unclear": bool(res.get("unclear")), "close": bool(messages.close_rain(res))}
        arr = _arrival(res, now, radar_iso)
        _remember_said(state["live"], res, now, radar_iso)
        if arr:
            # 2.12: עוקבים רק עד סוף הטווח שהוצג (ועוד קצת). 3.5: כל עדכון מאריך עד סוף הטווח החדש
            _set_arr(state["live"], arr, now)
        if res.get("sent_why") not in ("heavier_soon", "heavy_soon"):
            # 4.1.4: "גשם חזק יותר בדרך" נשלח באמצע גשם, ולא פותח גל חדש בסיכום. ב-8.12 ההודעה של 20:33
            # נספרה כ"התראה 84 דק' לפני" הגשם של 21:57
            learn.wave_note(state, "alert", now, arr[0] if arr else None)
    else:
        state.pop("live", None)       # "כעת" או בלי מזהה: אין מה לעדכן


def _remember_said(live, res, now, radar_iso):
    """4.1.1: בדיוק מה שנאמר בהודעה (אותו חישוב כמו messages.build_message), כדי שהאתר יציג את אותו הדבר"""
    rt = parse_ts(radar_iso)
    if not res.get("eta") or rt is None or res.get("nearby"):
        live["said"] = None
        return
    age = max(0.0, (now - rt).total_seconds() / 60.0)
    conf = (res.get("conf") or {}).get("level")
    mid, lo, hi = messages.shown_eta(res, age)
    at = lambda m: (now + timedelta(minutes=m)).isoformat(timespec="minutes")
    live["said"] = {"mid": at(mid), "lo": at(lo), "hi": at(hi), "conf": conf}


def told(state, now):
    """4.1.1: ההתראה האחרונה כפי שנאמרה בטלגרם (כולל עדכונים וביטול), לאתר. לא משנה את state"""
    lv = active(dict(state), now, approaching=True)
    if not lv:
        return None
    said = lv.get("said") or {}
    return {"t": lv.get("t"), "stage": lv.get("stage"), "kind": lv.get("mkind"), "cancelled": bool(lv.get("cancelled")),
            "delayed": bool(lv.get("cancelled") and lv.get("delayed")), "stalled": bool(lv.get("stalled")),
            "cancelled_at": lv.get("cancelled_at") if lv.get("cancelled") else None, "upd": lv.get("last_upd"),
            "mid": lv.get("arr"), "lo": said.get("lo"), "hi": said.get("hi"), "conf": said.get("conf"),
            "close": bool(lv.get("close"))}


def _set_arr(live, arr, now):
    mid, hi = arr
    t0 = parse_ts(live.get("t")) or now
    live["arr"] = mid.isoformat(timespec="seconds")
    live["until"] = min(hi + timedelta(minutes=LIVE_AFTER_WINDOW_MIN),
                        t0 + timedelta(minutes=LIVE_TRACK_MAX_MIN)).isoformat(timespec="seconds")


def _rain_close(res):
    """4.1.3: יש גשם עד KIND_CHANGE_NEAR_KM מהבית (המרחק הלא-מסונן, כמו ב"גשם באזור")"""
    d = (res.get("diag") or {}).get("nearest15_km")
    return d is not None and d <= KIND_CHANGE_NEAR_KM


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


def active(state, now, approaching=False):
    """ההתראה שעוקבים אחריה, או None. אחרי סוף הטווח שנאמר (until) ממשיכים לעקוב רק כשהגשם עדיין בדרך,
    עד שעה נוספת. 3.5: בגל 26 (4.12) נאמר 06:25, המעקב נגמר ב-06:45, והגשם הגיע 07:27 בלי שום עדכון"""
    live = state.get("live")
    if not live:
        return None
    t = parse_ts(live.get("t"))
    until = parse_ts(live.get("until"))
    limit = until if until is not None else (t + timedelta(minutes=LIVE_MAX_MIN) if t else None)
    if until is not None and approaching:
        limit = until + timedelta(minutes=LIVE_OVERDUE_MIN)
    arr = parse_ts(live.get("arr"))
    if limit is not None and arr is not None and not live.get("cancelled"):
        # 3.6: ממשיכים לעקוב מספיק זמן אחרי הזמן שנאמר כדי לשלוח "כבר לא צפוי" (שני פריימים אחרי 10 דקות)
        limit = max(limit, arr + timedelta(minutes=LIVE_OVERDUE_CANCEL_MIN + 5 * LIVE_CANCEL_FRAMES + 5))
    if t is None or now > limit or now - t > timedelta(minutes=LIVE_TRACK_MAX_MIN):
        state.pop("live", None)
        return None
    return live


def resume(state, now, why):
    """אחרי "כבר לא צפוי", גשם שחוזר מקבל התראה חדשה (עם תמונה), גם אם ההשתקה עוד לא נגמרה.
    3.5: רק אחרי 15 דקות (קודם לכן זה עדכון רגיל בתשובה להתראה), וגם כשהמעקב כבר נגמר. ב-4.12 ההתראה
    של 23:48 בוטלה ב-23:57, המעקב נגמר, והתא של 00:48 (גל 22) נחסם בהשתקה"""
    if why != "cooldown":
        return False
    ca = parse_ts(state.get("cancelled_alert"))
    la = parse_ts(state.get("last_alert"))
    if ca is None or (la is not None and la > ca):
        return False
    live = active(state, now, approaching=True)
    if live and live.get("cancelled") and now - ca <= timedelta(minutes=UPD_RESUME_MIN):
        return False
    if repeated_cancels(state, now):
        return False      # 4.1.4: כבר בוטל פעמיים: לא חוזרים שוב (גשם קרוב או "יורד" עוברים בדרך הרגילה)
    return True


def repeated_cancels(state, now):
    """4.1.4: כמה "כבר לא צפוי" נשלחו בשעתיים האחרונות (מאז גשם מעל הבית / אירוע חדש) >= CANCEL_REPEAT_MAX"""
    lim = now - timedelta(minutes=CANCEL_REPEAT_WINDOW_MIN)
    n = sum(1 for t in state.get("cancels") or [] if (parse_ts(t) or lim) > lim)
    return n >= CANCEL_REPEAT_MAX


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


def _mins(a, b):
    return (a - b).total_seconds() / 60.0


def _send(live, text, send):
    return send(live["id"], text) in ("ok", "maybe")


def _sent(state, live, why, now, arr=None):
    live["last_upd"] = now.isoformat(timespec="seconds")
    live["n_upd"] = live.get("n_upd", 0) + 1
    live.pop("pend", None)
    if arr:
        _set_arr(live, arr, now)
        live["said"] = {"mid": arr[0].isoformat(timespec="minutes"), "lo": None, "hi": None,
                        "conf": (live.get("said") or {}).get("conf")}     # 4.1.1: בעדכון נאמר זמן אחד
    learn.wave_note(state, why, now, arr[0] if arr else None)
    return why


def update(state, res, radar_time, now, radar_iso, gauge=None, send=None):
    """בודק את ההתראה החיה מול הפריים הנוכחי, ושולח הודעת עדכון חדשה רק כשצריך.
    מחזיר: update / urgent / settled / unclear / close / back / kind_changed / cancel (נשלחה הודעה),
    pending (שינוי שמחכה לאישור בפריים הבא), wait (מחכה בגלל המרווח המינימלי), או None"""
    live = active(state, now, approaching=qualifies(res) and res["stage"] in APPROACH)
    if not live or live.get("radar") == radar_iso:
        return None
    send = send or telegram.send_update
    if _user_rain_since(state, parse_ts(live.get("t"))):
        # 30.11: כשכבר יורד אצלך (כתבת "גשם"), לא שולחים עדכונים על ההתראה הזו
        state.pop("live", None)
        return None
    live["radar"] = radar_iso
    approach = qualifies(res) and res["stage"] in APPROACH
    kind = msg_kind(res)
    if live.get("mkind") == "nearby" and res.get("boost") == "nearby":
        # 4.1.2: הפריים עובר את הסף רק בזכות "גשם באזור" - זה עדיין "גשם באזור", לא זמן הגעה. ב-7.12 18:04
        # "גשם באזור" (17:34) הפך ל"צפוי בעוד ~44 דק' (18:47)" ממערכת בציון 2 עם ביטחון בינוני, והגשם לא הגיע
        kind = "nearby"
    if approach and kind != live.get("mkind") and live.get("mkind") == "nearby" and _rain_close(res):
        # 4.1.3: הגשם כבר עד KIND_CHANGE_NEAR_KM מהבית - "גשם באזור" (יכול להתחיל בכל רגע) נשאר, בלי זמן הגעה רחוק.
        # ב-8.12 01:40 ו-02:42 העדכון אמר ~50 ו-~47 דק' כשהגשם היה 5.8 ק"מ, והגיע אחרי 8-10 דק'.
        # ב-7.12 04:07 (גשם 15.8 ק"מ, נאמר ~24 דק', ירד 04:27) העדכון היה נכון ונשאר
        live.pop("pend", None)
        return None
    if approach and kind != live.get("mkind") and live.get("mkind") == "nearby":
        # 3.4: "גשם באזור" הפך לגשם בדרך עם זמן הגעה. 3.5: עדכון בתשובה, לא התראה חדשה
        arr = _arrival(res, now, radar_iso)
        if arr and _send(live, messages.update_message("kind_changed", now, radar_time, arr[0]), send):
            live.update(mkind="approach", src=res.get("src") or "system", miss=0, cancelled=False)
            return _sent(state, live, "kind_changed", now, arr)
        return None
    if approach and kind == live.get("mkind"):
        live["miss"] = 0
        arr = _arrival(res, now, radar_iso)
        if live.get("cancelled"):
            ca = parse_ts(live.get("cancelled_at"))
            if ca is not None and now - ca <= timedelta(minutes=UPD_RESUME_MIN) and kind == "approach" and arr:
                if repeated_cancels(state, now) and not messages.close_rain(res):
                    # 4.1.4: אחרי שני ביטולים לא שולחים "שוב בדרך" (9.12: 05:52 ו-06:18 על פס שנתקע ולא הגיע)
                    return None
                if _send(live, messages.update_message("back", now, radar_time, arr[0]), send):
                    live["cancelled"] = False
                    state.pop("cancelled_alert", None)   # 3.6: אחרי "שוב בדרך" לא שולחים גם התראה חדשה (resume)
                    return _sent(state, live, "back", now, arr)
            return None           # אחרי 15 דקות: התראה חדשה (resume)
        if kind == "nearby":
            return None           # ל"גשם באזור" אין זמן הגעה לעדכן
        old = parse_ts(live.get("arr"))
        far = arr is None or _mins(arr[0], now) > 10
        if messages.close_rain(res) and not live.get("close") and far:
            # 3.5: גשם של 20+ dBZ עד 4 ק"מ, וההודעה אמרה שזה עוד רחוק: "עלול להתחיל בכל רגע" (דחוף)
            if _send(live, messages.update_close_message(now, radar_time), send):
                live["close"] = True
                return _sent(state, live, "close", now)
            return None
        rate_ok = _rate_ok(live, now)
        if live.get("stalled"):
            return None           # 5.0: כבר נאמר שהוא תקוע קרוב. מכאן רק "עד 4 ק"מ" או "יורד גשם"
        if res.get("unclear"):
            if live.get("unclear") or live.get("unclear_sent"):
                return None       # כבר אמרנו "לא ברור" (פעם אחת להתראה): שקט עד שמתבהר
            if not rate_ok:
                return "wait"
            if _send(live, messages.update_unclear_message(now, radar_time, res["unclear"]), send):
                live["unclear"] = live["unclear_sent"] = True
                lo, hi = res["unclear"]
                return _sent(state, live, "unclear", now, (max(lo, now) + (hi - max(lo, now)) / 2, hi))
            return None
        if arr is None or old is None:
            return None
        if live.get("unclear"):
            # 3.5: זמן ההגעה שוב יציב: הודעה עם הזמן (אחרי "לא ברור" צריך מספר אחד)
            if not rate_ok:
                return "wait"
            if _send(live, messages.update_message("settled", now, radar_time, arr[0], old), send):
                live["unclear"] = False
                return _sent(state, live, "settled", now, arr)
            return None
        d = _mins(arr[0], old)
        rem = max(0.0, _mins(old, now))
        if abs(d) < max(UPD_MIN_SHIFT_MIN, UPD_REL_SHIFT * rem):
            live.pop("pend", None)
            return None
        direction = "earlier" if d < 0 else "later"
        if d > 0 and _drizzle_here(res):
            # 3.5: יש כבר גשם חלש ליד הבית (15+ dBZ עד 4 ק"מ): לא שולחים "מתעכב". ב-07:27 (גל 26) החיזוי
            # קפץ ל-80 דק' כשהגשם היה 3 דקות מאיתנו
            live.pop("pend", None)
            return None
        # 3.5: הגשם מקדים ומגיע בקרוב, או שהזמן שנאמר כבר עבר והגשם קצת מתעכב: לא מחכים לפריים מאשר.
        # קפיצה גדולה (30+ דק') אחרי הזמן שנאמר עדיין צריכה אישור של פריים נוסף
        urgent = (d < 0 and _mins(arr[0], now) <= UPD_URGENT_MIN) or (
            d > 0 and _mins(now, old) >= UPD_OVERDUE_MIN and _mins(arr[0], now) <= UPD_OVERDUE_MAX_MIN)
        pend = live.get("pend") or {}
        if not urgent and pend.get("dir") != direction:
            live["pend"] = {"dir": direction, "radar": radar_iso}
            return "pending"
        if not urgent and not rate_ok:
            return "wait"
        if d > 0 and live.get("late") and _stuck(res):
            if _send(live, messages.stalled_message(now, radar_time, _nearest(res), arr[0]), send):
                live["stalled"] = now.isoformat(timespec="seconds")
                return _sent(state, live, "stalled", now, arr)
            return None
        why = "urgent" if urgent else "update"
        # 4.1.4: "דחוף" כי הזמן שנאמר עבר והגשם מתעכב: הכותרת אומרת "מתעכב" (9.12 23:18 נכתב "מקדים" ו"מאוחר ב-29")
        head = "urgent_late" if urgent and d > 0 else why
        if _send(live, messages.update_message(head, now, radar_time, arr[0], old), send):
            live["late"] = live.get("late", 0) + (d > 0)
            return _sent(state, live, why, now, arr)
        return None
    if (live.get("mkind") == "approach" and not live.get("cancelled") and not live.get("close")
            and messages.close_rain(res) and res["stage"] in APPROACH):
        # 3.6.1: גשם של 20+ dBZ עד 4 ק"מ אחרי התראה "בדרך", גם כשהפריים הזה מזוהה רק כ"גשם באזור" או בציון נמוך.
        # ב-6.12 03:52 זה נספר כ"כבר לא בדרך" במקום "עלול להתחיל בכל רגע", והגשם ירד ב-03:47
        arr = parse_ts(live.get("arr"))
        if arr is None or _mins(arr, now) > 10:
            if _send(live, messages.update_close_message(now, radar_time), send):
                live["close"] = True
                live["miss"] = 0
                return _sent(state, live, "close", now)
            return None
    if (no_rain_coming(res) or (approach and kind != live.get("mkind")) or _overdue_weak(live, res, now)) \
            and not live.get("cancelled"):
        if _early_cancel_hold(live, res, now):
            # 4.0.2: לפני הזמן שנאמר, ויש עדיין גשם עד 30 ק"מ: לא מבטלים בגלל שני פריימים בלי זיהוי. ב-2-7.12
            # מתוך 8 ביטולים לפני הזמן, ב-3 ירד גשם אחר כך וב-1 נשלח "שוב בדרך" אחרי 19 דק' (7.12 10:48 -> 11:07)
            live.pop("pend", None)
            return None
        # 3.4: גם "תא גשם בעוד דקות ספורות" שהפך ל"גשם באזור" נחשב "הגשם כבר לא בדרך"
        live["miss"] = live.get("miss", 0) + 1
        live.pop("pend", None)
        if live["miss"] >= LIVE_CANCEL_FRAMES:
            # 5.0: "מתעכב" הוא ביטול רך: גשם שחוזר מקבל "שוב בדרך" או התראה חדשה, בדיוק כמו אחרי ביטול
            late = _near(res, DELAY_NEAR_KM)
            text = (messages.delayed_message(now, radar_time, _nearest(res), now + timedelta(minutes=DELAY_EXPIRE_MIN))
                    if late else messages.live_cancel_message(radar_time, now))
            if _send(live, text, send):
                live["delayed"] = late
                live["cancelled"] = True
                live["cancelled_at"] = now.isoformat(timespec="seconds")
                state["cancelled_alert"] = live["cancelled_at"]
                state["delayed_alert"] = live["cancelled_at"] if late else None      # רק לאתר (view.delayed)
                state["cancels"] = (state.get("cancels") or [])[-5:] + [live["cancelled_at"]]
                live["unclear"] = False
                live["close"] = False
                return _sent(state, live, "delayed" if late else "cancel", now)
    return None


def _nearest(res):
    """המרחק לגשם הקרוב ביותר, גם חלש (15+ dBZ)"""
    d = res.get("diag") or {}
    v = [x for x in (d.get("nearest_km"), d.get("nearest15_km")) if x is not None]
    return min(v) if v else None


def _stuck(res):
    """גשם ממשי (20+ dBZ), לא רק הד חלש, עד STALL_NEAR_KM"""
    d = (res.get("diag") or {}).get("nearest_km")
    return d is not None and d <= STALL_NEAR_KM


def _near(res, km):
    d = _nearest(res)
    return d is not None and d <= km


def stalled_hold(state, res):
    """5.0: אחרי "נתקע" לא שולחים "בעוד דקות ספורות" או "ייתכן גשם חזק יותר" על אותו קו, רק "עד 4 ק"מ" ו"יורד גשם" """
    live = state.get("live") or {}
    return bool(live.get("stalled")) and res["stage"] in APPROACH and not live.get("cancelled")


def _early_cancel_hold(live, res, now):
    """4.0.2: עוד לא הגיע הזמן שנאמר, ויש גשם עד EARLY_CANCEL_NEAR_KM -> מחכים (אחרי הזמן: הכללים הרגילים)"""
    arr = parse_ts(live.get("arr"))
    if arr is None or live.get("mkind") != "approach" or now >= arr:
        return False
    diag = res.get("diag") or {}
    near, weak = diag.get("nearest_km"), diag.get("nearest15_km")
    # 4.1.4: גם הד חלש (15+ dBZ) קרוב מחזיק את ההתראה עד הזמן שנאמר
    return (near is not None and near <= EARLY_CANCEL_NEAR_KM) or (weak is not None and weak <= EARLY_CANCEL_WEAK_KM)


def _overdue_weak(live, res, now):
    """3.6: הזמן שנאמר עבר לפני 10+ דקות, ואין גשם שעובר את סף ההתראה (רק סימנים חלשים: חיזוי לנקודה / זיהוי
    מוקדם), ולא מטפטף ליד הבית. בלילה 6.12 נאמר ~23:45, הגשם נחלש ונעצר 14 ק"מ מכאן, ולא נשלח שום עדכון"""
    arr = parse_ts(live.get("arr"))
    if arr is None or live.get("mkind") != "approach" or qualifies(res):
        return False
    return _mins(now, arr) >= LIVE_OVERDUE_CANCEL_MIN and not _drizzle_here(res)


def _drizzle_here(res):
    v = (res.get("diag") or {}).get("max_dbz_4km")
    return v is not None and v >= DRIZZLE_DBZ


def _rate_ok(live, now):
    lu = parse_ts(live.get("last_upd"))
    return lu is None or now - lu >= timedelta(minutes=UPD_GAP_MIN)
