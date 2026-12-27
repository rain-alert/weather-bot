"""החלטות: מתי שולחים התראה, השתקה, חיזוק ממקורות נוספים, והודעות מערכת (3.1)"""
from datetime import timedelta

from . import forecast as fcst
from . import ims, sources, wave
from .config import (CLOSE_RAIN_DBZ, NO_CHANCE_P, PRIMARY_DOWN_ALERT_MIN, RUN_GAP_ALERT_MIN, RUN_GAP_REPEAT_H, HEAVY_REARM_FRAMES, HEAVY_SOON_GAP_MIN, HEAVY_SOON_HOUSE_MAX, HEAVY_SOON_MIN_P, HEAVY_SOON_UPWIND_KM, NEARBY_VETO_FC_P, NEW_WAVE_IMMINENT_FRAMES_MIN, NOW_MIN_SCORE, NOWCAST_BOOST_P, NC_STEADY_GAP_MIN, NC_STEADY_MAX_ETA, NC_STEADY_P, OTHER_RADAR_MAX_AGE_MIN, RV_CONFIRM_FRAMES, THRESH_DBZ,
                     USER_RAIN_NOW_MIN,
                     CELL_MIN_DBZ, COOLDOWN_MIN, EPISODE_GAP_MIN, FORECAST_BOOST_MM, FORECAST_BOOST_PROB,
                     HEADSUP_AFTER_ALERT_H, HEADSUP_GAP_H, HEADSUP_MM, HEADSUP_PROB, HEAVY_DBZ,
                     DRIZZLE_DBZ, HEAVY_PREV_MAX_DBZ, INDICATION_DRY_H, NOW_CLEAR_FRAMES_MIN, NOW_CLEAR_MIN, RADAR_DOWN_ALERT_MIN, RAIN_END_CLEAR_MIN,
                     RAIN_END_MAX_AGE_H, RAIN_END_UPWIND_SPEED, STAGE_RANK, STRONGER_WAVE_DBZ, STRONGER_WAVE_FRAMES_MIN, WATCH_AFTER_ALERT_MIN, WATCH_GAP_MIN, WATCH_MIN_AREA_KM2,
                     WATCH_MIN_QUALITY, WATCH_MIN_SCORE)
from .storage import parse_ts


def qualifies(res):
    return res["stage"] is not None and res["score"] >= res["min_score"]


def age_only_repeat(res, state, radar_iso):
    """4.0.2: השלב עלה רק בגלל גיל הפריים, והפריים הזה כבר נבדק בריצה קודמת (7.12 11:12 מוקדמת, 11:15 מיידית)"""
    return bool(res.get("stage_frame")) and state.get("last_radar") == radar_iso


def no_chance(stage, near):
    """5.5: גשם שמתקרב, ואף אחד מ-40 תרחישי התנועה של החיזוי לנקודה לא מביא אותו לבית. כשהחיזוי לא רץ: לא חל"""
    p = (near or {}).get("p")
    return stage != "now" and p is not None and p < NO_CHANCE_P


def send_decision(state, stage, now, radar_iso=None, peak=None, house=None, near=None):
    """האם לשלוח התראה בשלב stage. מחזיר (שולחים?, סיבה). הסיבה נרשמת בלוג:
    first / new_episode / escalation / new_wave / intensify / cooldown_over  -> שולחים
    same_frame / cooldown / no_chance                          -> לא שולחים"""
    go, why = _send_reason(state, stage, now, radar_iso, peak, house, near)
    return (False, "no_chance") if go and no_chance(stage, near) else (go, why)


def _send_reason(state, stage, now, radar_iso, peak, house, near):
    if stage == "now" and user_rain_recent(state, now):
        # 3.4: כתבת "גשם" בשעה האחרונה: אתה כבר יודע שיורד. ב-20:20 (3.12) נשלח "יורד גשם" 49 דקות אחרי
        # ה"גשם" שלך מ-19:31, ובאותה דקה כתבת "יבש". הבוט עובר למצב "יורד" בלי לשלוח (update_state)
        return False, "user_rain"
    last = parse_ts(state.get("last_alert"))
    if last is None:
        return True, "first"
    last_stage = state.get("last_stage")
    rank, last_rank = STAGE_RANK[stage], STAGE_RANK.get(last_stage, 0)
    if radar_iso and state.get("last_alert_radar") == radar_iso and rank <= last_rank:
        return False, "same_frame"                    # ריצה כפולה על אותו פריים
    if radar_iso and state.get("last_alert_radar") == radar_iso and stage != "now":
        # 4.0.1: בלי מידע חדש אין החמרה. ב-7.12 06:07 נשלחה "מוקדמת" (בעוד ~21) וב-06:10 "מיידית" (בעוד ~17)
        # על אותו פריים של 06:00, רק כי הפריים התיישן. הפריים הבא יחליט
        return False, "same_frame"
    seen = parse_ts(state.get("last_rain_seen"))
    if seen is None or now - seen > timedelta(minutes=EPISODE_GAP_MIN):
        return True, "new_episode"
    if rank > last_rank:
        return True, "escalation"                     # החמרה: early -> imminent -> now
    if last_stage == "now" and stage != "now":
        go, why = _after_now(state, now, last, radar_iso, peak, house)
        if not go and stage == "imminent" and _house_dry_frames(state, house, radar_iso):
            go, why = True, "new_wave"
        if go and _drizzling(state, house, radar_iso) and not _user_dry_since(state, parse_ts(state.get("last_now_alert")) or last):
            # 3.5: עוד מטפטף אצלנו (15+ dBZ עד 4 ק"מ). ב-4.12 (גלים 23, 24, 27) נשלח "גל חדש" 9-18 דקות
            # אחרי "יורד גשם" כשעוד טפטף. במקום זה: הודעה אחת "גשם חזק יותר בדרך", ולא יותר בגל הזה
            return (False, "drizzle") if state.get("heavier_sent") else (True, "heavier_soon")
        if go:
            return go, why
    if stage == "now" and last_stage == "now":
        # 2.12: גשם רציף. "יורד גשם" נשלח שוב רק אחרי הפסקה (גל חדש), לא כל 90 דקות. בלילה נשלחו
        # "יורד גשם" ב-03:05 (סוף ההשתקה) ושוב ב-03:12 ("מתחזק"), וכך גם ב-12:22 וב-12:42
        now_seen = parse_ts(state.get("last_now_seen"))
        now_radar = parse_ts(state.get("last_now_radar"))
        gap = (now_seen is not None and now - now_seen >= timedelta(minutes=NOW_CLEAR_MIN)) or (
            radar_iso and now_radar is not None
            and parse_ts(radar_iso) - now_radar >= timedelta(minutes=NOW_CLEAR_FRAMES_MIN))
        if gap:
            return True, "new_wave"
    elif now - last >= timedelta(minutes=COOLDOWN_MIN):
        return True, "cooldown_over"
    # 3.2: באמצע הגשם הוא הפך לחזק, וההתראה האחרונה הייתה על גשם חלש/בינוני. 2.12: פעם אחת בכל גשם.
    # 3.6.1: שוב מותר אחרי שהגשם מעל הבית נחלש (2 פריימים מתחת ל-30 dBZ), אם לא נשלח "גשם חזק מתקרב" בחצי השעה האחרונה
    if stage == "now" and peak is not None and peak >= HEAVY_DBZ and not state.get("intensified") \
            and (state.get("last_alert_peak") or 0.0) <= HEAVY_PREV_MAX_DBZ:
        return True, "intensify"
    rearmed = state.get("intensified") and state.get("intensify_armed")
    if (stage == "now" and rearmed and peak is not None and peak >= HEAVY_DBZ
            and house is not None and house >= HEAVY_DBZ - 5
            and not _recent(state, "heavy_soon_t", now, HEAVY_SOON_GAP_MIN)):
        return True, "intensify"
    if _heavy_coming(state, stage, now, peak, house, near):
        return True, "heavy_soon"
    return False, "cooldown"


def same_wave(state, why, peak):
    """5.0: "יורד גשם" על גשם שכבר דווח. מחזיר (שולחים?, סיבה), או None כשזה באמת גשם חדש.
    ב-4.2 9 מ-35 הודעות "יורד גשם" היו על אותו גשם. "מתחזק" נשאר: אם הגשם הפך לחזק, זו ההודעה שנשלחת"""
    if why in ("intensify", "heavy_soon", "heavier_soon") or not wave.already_said(state):
        return None
    if _user_dry_since(state, parse_ts(wave.current(state)["said"])):
        return None
    if (peak or 0.0) >= HEAVY_DBZ and not state.get("intensified") \
            and (state.get("last_alert_peak") or 0.0) <= HEAVY_PREV_MAX_DBZ:
        return True, "intensify"
    return False, "same_wave"


def _recent(state, key, now, minutes):
    t = parse_ts(state.get(key))
    return t is not None and now - t < timedelta(minutes=minutes)


def _heavy_coming(state, stage, now, peak, house, near):
    """3.6.1: גשם חזק (40+ dBZ) בדרך, באמצע גשם רציף, כשמעל הבית עכשיו חלש יותר (פחות מ-30 dBZ).
    near = {"d10": העוצמה הגבוהה עד 10 ק"מ, "up": המרחק לגשם הקרוב במעלה הזרם, "p": הסתברות החיזוי}"""
    if house is None or house >= HEAVY_SOON_HOUSE_MAX:
        return False
    if _recent(state, "heavy_soon_t", now, HEAVY_SOON_GAP_MIN) or _recent(state, "last_alert", now, 10):
        return False
    near = near or {}
    if stage == "imminent":
        return ((peak or 0.0) >= HEAVY_DBZ and (near.get("d10") or 0.0) < HEAVY_DBZ
                and (near.get("p") or 0.0) >= HEAVY_SOON_MIN_P)
    if stage == "now":
        up = near.get("up")
        return ((near.get("d10") or 0.0) >= HEAVY_DBZ and up is not None and up <= HEAVY_SOON_UPWIND_KM
                and house < THRESH_DBZ)
    return False


def _after_now(state, now, last, radar_iso, peak, house):
    """אחרי "יורד גשם": האם הגשם שמתקרב עכשיו הוא גל חדש. מחזיר (כן?, "new_wave")"""
    # הגשם מעל הגבעה נגמר וגל חדש מתקרב: לא מחכים לסוף ההשתקה
    now_seen = parse_ts(state.get("last_now_seen")) or last
    if now - now_seen >= timedelta(minutes=NOW_CLEAR_MIN):
        return True, "new_wave"
    # 30.11: לפי זמני הפריימים, לא זמני הריצות. המכ"ם הישראלי מגיע באיחור של 7-17 דקות, והבוט
    # ראה "כעת" על פריים 19:35 עד 19:47, אז הגל השני (פריים 19:50) נחסם. 3 פריימים יבשים = גל חדש
    now_radar = parse_ts(state.get("last_now_radar"))
    if (radar_iso and now_radar is not None
            and parse_ts(radar_iso) - now_radar >= timedelta(minutes=NOW_CLEAR_FRAMES_MIN)):
        return True, "new_wave"
    # 2.12 23:15: כתבת "יבש" אחרי "יורד גשם" -> הגשם הבא הוא גל חדש, לא מחכים 20 דקות
    if _user_dry_since(state, parse_ts(state.get("last_now_alert")) or last):
        return True, "new_wave"
    # 2.12 23:22: "יורד גשם" נשלח על גשם קל (28 dBZ) שרק נגע בקצה, ורצועה חזקה (42 dBZ) התקרבה 5 ק"מ
    # מכאן. אין גשם מעל הבית עכשיו והגשם שמגיע חזק בהרבה -> גל חדש אחרי פריים יבש אחד (10 דקות)
    if (house is not None and house < THRESH_DBZ and peak is not None
            and peak >= (state.get("last_alert_peak") or 0.0) + STRONGER_WAVE_DBZ
            and radar_iso and now_radar is not None
            and parse_ts(radar_iso) - now_radar >= timedelta(minutes=STRONGER_WAVE_FRAMES_MIN)):
        return True, "new_wave"
    return False, None


def _house_dry_frames(state, house, radar_iso):
    """3.6: אחרי "יורד גשם", גל חדש "בעוד דקות ספורות" לא מחכה 15 דקות: מספיקים 10 דקות בזמני הפריימים מהגשם
    האחרון מעל הבית, ושני פריימים ברצף (זה והקודם) עם פחות מ-15 dBZ עד 4 ק"מ. ב-4.12 22:00 "בעוד דקות ספורות"
    נבלע בהשתקה (10 דקות אחרי הגשם הקודם) והגשם הגיע ב-22:05, בלי התראה מראש"""
    now_radar = parse_ts(state.get("last_now_radar"))
    if not radar_iso or now_radar is None or house is None:
        return False
    if parse_ts(radar_iso) - now_radar < timedelta(minutes=NEW_WAVE_IMMINENT_FRAMES_MIN):
        return False
    if state.get("last_house_radar") == radar_iso:
        prev = state.get("last_house_prev")      # ריצה שנייה על אותו פריים: הפריים הקודם נשמר בצד
    else:
        prev = state.get("last_house_dbz")
    return prev is not None and max(house, prev) < DRIZZLE_DBZ


def close_two_frames(state, house, radar_iso):
    """5.0: גשם של 20+ dBZ עד 4 ק"מ גם בפריים הזה וגם בקודם. ב-14.12 05:22 "עלול להתחיל בכל רגע" נשלח על פריים
    אחד, והגשם הגיע אחרי 28 דקות"""
    prev = state.get("last_house_prev" if state.get("last_house_radar") == radar_iso else "last_house_dbz")
    return min(house or 0.0, prev or 0.0) >= CLOSE_RAIN_DBZ


def _drizzling(state, house, radar_iso=None):
    """3.5: 15+ dBZ עד 4 ק"מ מהבית בפריים הזה או בקודם (3.6: גם בריצה שנייה על אותו פריים)"""
    if radar_iso and state.get("last_house_radar") == radar_iso:
        prev = state.get("last_house_prev")
    else:
        prev = state.get("last_house_dbz")
    vals = [v for v in (house, prev) if v is not None]
    return bool(vals) and max(vals) >= DRIZZLE_DBZ


def user_rain_recent(state, now):
    """3.4: הדיווח "גשם" האחרון שלך (לא של המשפחה) עד שעה אחורה, בלי "יבש" אחריו, ואחרי ה"יורד גשם"
    האחרון (שנשלח או שנרשם בגלל הדיווח)"""
    last_now = parse_ts(state.get("last_now_alert"))
    for u in reversed(((state.get("learn") or {}).get("user")) or []):
        if u.get("undone") or u.get("src") == "family":
            continue
        ut = parse_ts(u.get("t"))
        if ut is None or now - ut > timedelta(minutes=USER_RAIN_NOW_MIN):
            return False
        if u.get("kind") == "dry":
            return False
        if u.get("kind") == "rain":
            return ut <= now and (last_now is None or last_now < ut)
    return False


def _user_dry_since(state, t):
    """דיווח "יבש" (שלא בוטל) אחרי t, בלי דיווח "גשם" אחריו"""
    if t is None:
        return False
    for u in reversed(((state.get("learn") or {}).get("user")) or []):
        ut = parse_ts(u.get("t"))
        if u.get("undone") or ut is None:
            continue
        if ut < t:
            return False
        if u.get("kind") == "rain":
            return False
        if u.get("kind") == "dry":
            return True
    return False


def update_state(state, res, now, radar_time, sent, delivery=None, virtual=False):
    """מעדכן את המצב אחרי ריצה (בלי לשמור לקובץ).
    3.4: virtual=True - "יורד גשם" שלא נשלח כי כבר דיווחת "גשם" (5.0: או כי כבר נאמר על הגשם הזה): נרשם
    כאילו נשלח (בלי רשימת ההתראות)"""
    stage = res["stage"]
    if virtual and not sent and stage == "now":
        state.update(last_alert=now.isoformat(), last_stage="now", last_now_alert=now.isoformat(),
                     last_alert_radar=radar_time.isoformat(timespec="seconds"),
                     last_alert_peak=res.get("peak_dbz"))
        if virtual != "same_wave":
            state.pop("intensified", None)
        state.pop("heavier_sent", None)
    house = (res.get("diag") or {}).get("max_dbz_4km")
    if house is not None and state.get("last_house_radar") != radar_time.isoformat(timespec="seconds"):
        if state.get("last_house_dbz") is not None:
            state["last_house_prev"] = state["last_house_dbz"]   # 3.6: הפריים שלפני
        # 3.6.1: כמה פריימים ברצף הגשם מעל הבית חלש (פחות מ-30 dBZ) - ל"מתחזק" שוב
        state["house_weak_frames"] = (state.get("house_weak_frames", 0) + 1) if float(house) < HEAVY_SOON_HOUSE_MAX else 0
        if state.get("intensified") and state["house_weak_frames"] >= HEAVY_REARM_FRAMES:
            state["intensify_armed"] = True
        state["last_house_dbz"] = round(float(house), 1)     # 3.5: לטפטוף (הפריים הקודם)
        state["last_house_radar"] = radar_time.isoformat(timespec="seconds")
    if qualifies(res):
        state["last_rain_seen"] = now.isoformat()    # רק זיהוי שעובר את הסף ממשיך את האירוע
        if stage == "now":
            state["last_now_seen"] = now.isoformat()
            state["last_now_radar"] = radar_time.isoformat(timespec="seconds")
    if sent:
        state.update(last_alert=now.isoformat(), last_stage=stage,
                     last_alert_radar=radar_time.isoformat(timespec="seconds"),
                     last_alert_peak=res.get("peak_dbz"))
        if stage == "now":
            state["last_now_alert"] = now.isoformat()
        # 2.12: "מתחזק" פעם אחת בכל גשם. גשם חדש (התראה שאינה "כעת", או "כעת" של גל חדש) מאפס
        why = res.get("sent_why")
        if why == "heavier_soon":
            state["heavier_sent"] = True
        elif (stage == "now" and why != "intensify") or why in ("new_episode", "first", "new_wave"):
            state.pop("heavier_sent", None)     # הגשם הגיע (או גל חדש): "חזק יותר בדרך" מותר שוב בהמשך
        if why == "intensify":
            state["intensified"] = True
            state["house_weak_frames"] = 0
            state.pop("intensify_armed", None)
        if why == "heavy_soon":
            state["heavy_soon_t"] = now.isoformat()
        elif stage != "now" or why in ("new_wave", "new_episode", "first"):
            state.pop("intensified", None)
        alert = {"t": now.isoformat(timespec="seconds"), "stage": stage,
                 "src": res["src"], "eta": res["eta"], "score": res["score"]}
        if res.get("boost"):
            alert["boost"] = res["boost"]
        if delivery and delivery != "ok":
            alert["delivery"] = delivery
        state["alerts"] = (state.get("alerts", []) + [alert])[-15:]
    return state


# ------------------------------------------------------------------ מקורות נוספים

def _ims_says_dry(cmp):
    """3.4: מכ"ם השירות המטאורולוגי עדכני (עד 20 דק') ולא רואה גשם מעל הבית.
    3.6: גם כשהוא רואה גשם 3-4 ק"מ מהבית. עד עכשיו גשם של 20+ dBZ עד 4 ק"מ במכ"ם השירות הספיק כדי שפריים אחד
    של RainViewer יקבע "יורד גשם". בלילה של 6.12 (00:10) RainViewer ראה 22 dBZ מעל הבית בפריים אחד, מכ"ם השירות
    ראה גשם 3.2 ק"מ מכאן ולא מעל הבית, נשלח "יורד גשם", ובשעה 00:12 כתבת "יבש". כך גם ב-4.12 04:10"""
    d = (cmp or {}).get("ims")
    return bool(d and not d.get("err") and d.get("age") is not None and d["age"] <= OTHER_RADAR_MAX_AGE_MIN
                and not d.get("at"))


def rv_confirmed(cmp, state):
    """3.4: RainViewer רואה גשם מעל הבית גם בפריים הקודם שלו (שני פריימים ברצף)"""
    d = (cmp or {}).get("rainviewer") or {}
    ft, prev = d.get("ft"), ((state or {}).get("rv_wet") or [])
    if ft is None:
        return False
    need = RV_CONFIRM_FRAMES - 1
    older = [int(x) for x in prev if 0 < int(ft) - int(x) <= 15 * 60 * need]
    return len(set(older)) >= need


def remember_rv(state, cmp):
    """3.4: זוכרים את הפריימים של RainViewer שבהם הוא ראה גשם מעל הבית (לאישור בפריים הבא)"""
    d = (cmp or {}).get("rainviewer") or {}
    if d.get("at") and d.get("ft") is not None:
        state["rv_wet"] = sorted({int(x) for x in (state.get("rv_wet") or [])} | {int(d["ft"])})[-4:]


def _radar_override(res, cmp, state=None):
    """29.11: מכ"ם אחד רואה גשם ממש מעל הבית (בטווח 2.5 ק"מ) והשני לא. ביום הראשון של הסערה
    RainViewer ראה את הגשם 7 ק"מ מכאן, בזמן שבמכ"ם השירות המטאורולוגי (ובחלון) כבר ירד גשם.
    3.4: RainViewer לבד, כשמכ"ם השירות עדכני ולא רואה גשם עד 4 ק"מ, רק אם ראה גשם גם בפריים הקודם שלו.
    ב-20:20 (3.12) נשלח "יורד גשם" לפי פריים אחד של RainViewer, וכתבת "יבש" באותה דקה"""
    if not cmp:
        return None
    for name, d in cmp.items():
        if d and d.get("at") and d.get("age") is not None and d["age"] <= OTHER_RADAR_MAX_AGE_MIN:
            if name == "rainviewer" and not sources.backup_allowed(cmp):
                # 4.0: RainViewer גיבוי בלבד. כשמכ"ם השירות עדכני, הוא לא קובע "יורד גשם" (גם לא בשני פריימים).
                # 6.12 20:35-20:45: שני פריימים של RainViewer "מעל הבית", במכ"ם השירות 0 dBZ עד 4 ק"מ והרצועה
                # של 50 dBZ 5-8 ק"מ מכאן. הבוט נשאר ב"יורד גשם" ולא שלח "גשם חזק בעוד דקות" לפני 20:51
                res["rv_rejected"] = True
                continue
            if name == "rainviewer" and state is not None and _ims_says_dry(cmp) and not rv_confirmed(cmp, state):
                res["rv_rejected"] = True
                continue
            return name, d
    return None


def apply_sources(res, fc, gauge, radar_time, cmp=None, state=None):
    """3.1: מצרף לתוצאה את התחזית ומד הגשם, ומחזק ודאות במקרים מוגדרים בלבד:
      - "כעת" שחסרה לו נקודת ודאות אחת, ומד הגשם מודד גשם עכשיו  -> boost="ims"
      - מערכת בציון 2 עם תנועה עקבית (חסר רק גודל או יציבות), שהתחזית צופה לה גשם
        בחלון ההגעה (0.2+ מ"מ ו-60%+)                             -> boost="forecast"
    הציון עצמו נשאר אמיתי, רק הסף יורד (min_score), כדי שההודעה תציג ודאות כנה"""
    res["boost"] = None
    res["forecast_agree"] = None
    res["gauge_wet"] = ims.is_wet(gauge)
    steady = nc_steady(state, res, radar_time)
    hit = _radar_override(res, cmp, state)
    if hit and res["stage"] != "now":
        name, d = hit
        res.update(stage="now", eta=(0, 0), eta_mid=0, src=res.get("src") or "system",
                   peak_dbz=max(float(d.get("pk") or 0.0), (res.get("diag") or {}).get("max_dbz_4km") or 0.0)
                   or THRESH_DBZ,     # 2.12: העוצמה מעל הבית, לא של מערכת רחוקה
                   score=max(res.get("score") or 0, 2), min_score=max(res.get("score") or 0, 2),
                   boost="radar_" + name, checks=res.get("checks") or {})
        return res
    stage = res["stage"]
    w = res.get("watch")
    if w:
        t0, t1 = radar_time + timedelta(minutes=w["eta"][0]), radar_time + timedelta(minutes=w["eta"][1])
        w["forecast_agree"] = fcst.rain_between(fc, t0, t1)
    if stage is None:
        return res
    if stage != "now" and res.get("eta"):
        lo, hi = res["eta"]
        t0, t1 = radar_time + timedelta(minutes=lo), radar_time + timedelta(minutes=hi)
        res["forecast_agree"] = fcst.rain_between(fc, t0, t1)
    if qualifies(res):
        return res
    if stage == "now" and res["gauge_wet"] and res["score"] >= res["min_score"] - 1:
        res.update(min_score=res["score"], boost="ims")
    elif stage == "now" and hit:
        res.update(min_score=res["score"], boost="radar_" + hit[0])
    elif stage == "now" and res["score"] >= NOW_MIN_SCORE:
        # 29.11: גשם מעל הבית הוא גשם, גם כשהתאים קטנים מדי לבדיקת "גודל" (גשם קונבקטיבי)
        res.update(min_score=res["score"], boost="near")
    elif stage != "now" and (res.get("nearby") or res.get("nearby_also")) and res["score"] >= 1:
        if _nearby_fc_veto(res, fc, radar_time):
            res["nearby_veto"] = "nowcast_forecast"
        else:
            res.update(min_score=res["score"], boost="nearby")     # 3.3
    elif (stage != "now" and res["src"] == "system" and res["score"] >= 2
          and (res.get("nowcast") or {}).get("p", 0) >= NOWCAST_BOOST_P):
        # 29.11: החיזוי לנקודה בטוח (NOWCAST_BOOST_P מהתרחישים פוגעים בבית) - לא מחכים לציון 3
        res.update(min_score=res["score"], boost="nowcast")
    elif (stage != "now" and res["src"] == "system" and res["score"] >= 1 and steady and res.get("eta")
          and (res.get("eta_mid") if res.get("eta_mid") is not None else sum(res["eta"]) / 2.0) <= NC_STEADY_MAX_ETA):
        # 4.2 (B): החיזוי לנקודה בטוח בשני פריימים רצופים - מספיק גם ציון 1 (8.12 20:05: פספוס בלי התראה)
        res.update(min_score=res["score"], boost="nowcast", nc_steady=True)
    elif (stage != "now" and res["src"] == "system" and res["score"] == 2
          and res.get("checks", {}).get("motion") and res.get("eta")):
        lo, hi = res["eta"]
        t0, t1 = radar_time + timedelta(minutes=lo), radar_time + timedelta(minutes=hi)
        if fcst.rain_between(fc, t0, t1, mm=FORECAST_BOOST_MM, prob=FORECAST_BOOST_PROB):
            res.update(min_score=res["score"], boost="forecast")
    return res


def nc_steady(state, res, radar_time):
    """4.2 (B): החיזוי לנקודה NC_STEADY_P+ גם בפריים הזה וגם בפריים הקודם (עד NC_STEADY_GAP_MIN דק' לפניו).
    נרשם בכל פריים (גם בלי שלב), כדי שהפריים הבא יוכל לבדוק. ריצה נוספת על אותו פריים לא משנה את הרישום"""
    if state is None or radar_time is None:
        return False
    p = (res.get("nowcast") or {}).get("p") or 0.0
    iso = radar_time.isoformat(timespec="seconds")
    rec = state.get("nc_track") or {}
    if rec.get("t") != iso:
        pt = parse_ts(rec.get("t"))
        gap = (radar_time - pt).total_seconds() / 60.0 if pt is not None else None
        prev_ok = bool(gap is not None and 0 < gap <= NC_STEADY_GAP_MIN and (rec.get("p") or 0.0) >= NC_STEADY_P)
        rec = state["nc_track"] = {"t": iso, "p": p, "prev_ok": prev_ok}
    return bool(rec.get("prev_ok")) and p >= NC_STEADY_P


def _nearby_fc_veto(res, fc, radar_time):
    """3.6: "גשם באזור" בלי תמיכה: החיזוי לנקודה מתחת ל-20% והתחזית לא צופה גשם בשעה הקרובה.
    5.12 10:33 ("גשם באזור" על 26 dBZ 6 ק"מ מכאן, החיזוי לנקודה 10%, התחזית לא הסכימה, ולא ירד גשם כל היום)"""
    nc = res.get("nowcast")
    if not nc or nc.get("p") is None or nc["p"] >= NEARBY_VETO_FC_P:
        return False
    agree = res.get("forecast_agree")
    if agree is None and fc is not None:
        agree = fcst.rain_between(fc, radar_time, radar_time + timedelta(minutes=60))
    return agree is False


# ------------------------------------------------------------------ הודעות מערכת

def radar_health(state, ok, now):
    """3.1: מחזיר "down" (צריך להודיע שהמכ"ם לא זמין), "up" (חזר), או None.
    המצב מסומן רק כשההודעה באמת נשלחה (mark_health)"""
    if ok:
        state.pop("radar_fail_since", None)
        return "up" if state.get("radar_down_notified") else None
    since = parse_ts(state.get("radar_fail_since"))
    if since is None:
        state["radar_fail_since"] = now.isoformat()
        since = now
    if not state.get("radar_down_notified") and now - since >= timedelta(minutes=RADAR_DOWN_ALERT_MIN):
        return "down"
    return None


def primary_health(state, ok, now):
    """5.0: כמו radar_health, אבל רק על מכ"ם השירות (הראשי) כשהגיבוי עובד: "down" אחרי שעה רצופה, "up" כשחזר"""
    if ok:
        state.pop("ims_fail_since", None)
        return "up" if state.get("ims_down_notified") else None
    since = parse_ts(state.get("ims_fail_since"))
    if since is None:
        state["ims_fail_since"] = now.isoformat(timespec="seconds")
        return None
    if not state.get("ims_down_notified") and now - since >= timedelta(minutes=PRIMARY_DOWN_ALERT_MIN):
        return "down"
    return None


def run_gap(state, prev, now):
    """5.0: עברו 15+ דקות מהריצה הקודמת (prev), ועוד לא הודענו על כך ב-6 השעות האחרונות"""
    if prev is None or now - prev < timedelta(minutes=RUN_GAP_ALERT_MIN):
        return False
    return not _recent(state, "run_gap_sent", now, RUN_GAP_REPEAT_H * 60)


def mark_health(state, kind, delivered):
    if not delivered:
        return
    if kind == "down":
        state["radar_down_notified"] = True
    elif kind == "up":
        state.pop("radar_down_notified", None)


def headsup_decision(state, fsum, now, res):
    """3.1: "צפוי גשם בשעות הקרובות" לפי התחזית. לא אם כבר יש התראת מכ"ם (עכשיו או ב-3 השעות
    האחרונות), ולכל היותר פעם ב-12 שעות"""
    if not fsum or not fsum.get("ok") or qualifies(res):
        return False
    if (fsum.get("prob") or 0) < HEADSUP_PROB or (fsum.get("mm_3h") or 0) < HEADSUP_MM:
        return False
    last_h = parse_ts(state.get("last_headsup"))
    if last_h and now - last_h < timedelta(hours=HEADSUP_GAP_H):
        return False
    for key in ("last_alert", "last_watch"):
        last_a = parse_ts(state.get(key))
        if last_a and now - last_a < timedelta(hours=HEADSUP_AFTER_ALERT_H):
            return False
    return True


def rain_end_decision(state, res, now):
    """3.1: "הגשם עבר" - פעם אחת אחרי התראת "כעת": אין הד ב-10 ק"מ, שום גשם לא מתקרב,
    ו-25 דקות לא נצפה גשם מעל הגבעה"""
    now_alert = parse_ts(state.get("last_now_alert"))
    now_seen = parse_ts(state.get("last_now_seen"))
    if now_alert is None or now_seen is None or now_seen < now_alert - timedelta(minutes=1):
        return False
    if state.get("rain_end_for") == state.get("last_now_seen"):
        return False
    if not (timedelta(minutes=RAIN_END_CLEAR_MIN) <= now - now_seen <= timedelta(hours=RAIN_END_MAX_AGE_H)):
        return False
    if res["stage"] is not None or res["diag"]["max_dbz_10km"] >= CELL_MIN_DBZ:
        return False
    m = res.get("motion") or {}
    if res["diag"].get("upwind20_km") is not None and (m.get("speed") or 0) >= RAIN_END_UPWIND_SPEED:
        return False      # 2.12: עוד גשם בדרך אלינו (19:30 "הגשם נגמר", 19:35 שוב ירד)
    return True


def mark_rain_end(state, now, delivered):
    if delivered:
        state["rain_end_for"] = state.get("last_now_seen")
        state["rain_ended_at"] = now.isoformat(timespec="seconds")


def indication_candidate(res):
    """2.12: גם מערכת בשלב "מוקדמת" שלא עברה את סף הוודאות (ציון 2) היא מועמדת לזיהוי מוקדם.
    בלילה של 1-2.12 מערכת התקרבה מ-20 ק"מ (הגעה בעוד 30-80 דק') והוחזקה שעה בציון 2"""
    if res.get("watch") or res["stage"] != "early" or qualifies(res) or not res.get("eta"):
        return res
    if res.get("src") not in (None, "system") or res.get("eta_mid") is None:
        return res
    m = res.get("motion") or {}
    res["watch"] = {"eta": res["eta"], "eta_mid": res["eta_mid"], "score": res["score"],
                    "checks": res.get("checks") or {}, "quality": m.get("quality", 0.0),
                    "peak_dbz": res.get("peak_dbz") or THRESH_DBZ, "front_km": res.get("front_km") or 0.0,
                    "cluster_km2": res.get("cluster_km2") or 0.0, "trend": res.get("trend"),
                    "forecast_agree": res.get("forecast_agree"), "from_early": True}
    return res


def dry_spell(state, now, hours=INDICATION_DRY_H):
    """2.12: לא ירד גשם אצלך (מכ"ם "כעת" או דיווח "גשם") ולא נשלחה התראה כבר כמה שעות"""
    limit = now - timedelta(hours=hours)
    for key in ("last_alert", "last_now_seen"):
        t = parse_ts(state.get(key))
        if t and t > limit:
            return False
    for u in ((state.get("learn") or {}).get("user") or []):
        t = parse_ts(u.get("t"))
        if u.get("kind") == "rain" and not u.get("undone") and t and t > limit:
            return False
    return True


def watch_ok(res):
    """3.2: האם מועמד ה"זיהוי המוקדם" (לשעבר "מעקב") עומד בכל התנאים.
    2.12: ציון 2 מספיק (נשלח רק אחרי כמה שעות בלי גשם, וצריך גם הסכמה של התחזית)"""
    w = res.get("watch")
    return bool(w and w["score"] >= WATCH_MIN_SCORE and w["quality"] >= WATCH_MIN_QUALITY
                and w["cluster_km2"] >= WATCH_MIN_AREA_KM2 and w.get("trend") != "down"
                and w.get("forecast_agree") is True)


def watch_decision(state, res, now):
    """3.2: "זיהוי מוקדם" (לשעבר "מעקב") - מערכת גשם בדרך, 45-90 דקות לפני הגעה. 2.12: רק אחרי 6 שעות
    בלי גשם ובלי התראות, לכל היותר פעם ב-3 שעות"""
    if qualifies(res) or not watch_ok(res):
        return False
    if not dry_spell(state, now):
        return False      # 2.12: באמצע יום גשום זה רק רעש, יש כבר התראות רגילות
    lw = parse_ts(state.get("last_watch"))
    if lw and now - lw < timedelta(minutes=WATCH_GAP_MIN):
        return False
    la = parse_ts(state.get("last_alert"))
    if la and now - la < timedelta(minutes=WATCH_AFTER_ALERT_MIN):
        return False
    return True
