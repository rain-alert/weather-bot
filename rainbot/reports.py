"""דיווחי "גשם" / "יבש" וביטולם: מה הם משנים בלמידה (5.0: הופרד מ-learn.py).
קריאת ההודעות מטלגרם: feedback.py. לחיצות המשפחה: family.py. האתר האישי: site_reports.py"""
from datetime import timedelta

from .config import (LEARN_MATCH_MIN, LEARN_WINDOW_MIN, NOW_CLEAR_FRAMES_MIN, REPORT_LIVE_MAX_MIN, REPORT_RADAR_LATE_MIN,
                     USER_CONTINUE_MIN, USER_MATCH_MIN)
from .learn import _alerts_for, _errors, _evaluate, _refit, now_alert_times, params
from .learn_state import _learn, _user_rain_before, newest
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
    lr["user"] = newest(lr["user"] + [entry])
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


# ------------------------------------------------------------------ 5.6: דיווח על שעה שכבר עברה (האתר האישי)

def timed_report(state, t, now, alert_times=(), exact=True, **extra):
    """דיווח "גשם" מהאתר האישי. exact=False: "עכשיו". True: גשם שהתחיל ב-t, שעה שנבחרה בפירוש. נספר כאילו נכתב
    בטלגרם ב-t:
    על עכשיו                      בדיוק כמו "גשם" בטלגרם (user_report)
    על אותה שעה כבר נרשם גשם      לא סופרים אותו פעמיים. השעה שנבחרה מתקנת את ההתחלה שנרשמה
    לא נרשם כלום ב-t ומאז         התחלת גשם לכל דבר (user_report)
    ישן משעתיים, או שמאז כבר נרשם גשם אחר    saved: רק למדד הרשמי ולזיכרון, שנבנים מחדש מהיומיים האחרונים
    extra = מה שנשמר ליד הדיווח: src, id, at = מתי נשלח, how = איך נבחרה השעה (now / about / ago / hour)"""
    lr = _learn(state)
    i, age, near = _event_near(lr, t), now - t, timedelta(minutes=USER_MATCH_MIN)
    newer = [parse_ts(e["onset"]) for e in lr["events"]] + [parse_ts((lr.get("tent") or {}).get("t"))]
    fresh = not exact and age <= timedelta(minutes=USER_CONTINUE_MIN)
    if fresh or (i is None and age <= timedelta(minutes=REPORT_LIVE_MAX_MIN) and not _radar_rain(state, t)
                 and not any(x and x - t > near for x in newer)):
        what = user_report(state, "rain", t, alert_times)
        entry = lr["user"][-1]
        if what == "onset" and not fresh:
            _not_false(lr, t)
    else:
        entry = {"t": t.isoformat(timespec="seconds"), "kind": "rain", "evaluated": True}
        lr["user"] = lr["user"] + [entry]
        what = _same_event(state, lr, i, t, entry, alert_times, exact) if i is not None \
            else "radar_already" if _radar_rain(state, t) else "saved"
    entry.update(extra)
    lr["user"] = newest(sorted(lr["user"], key=lambda u: parse_ts(u.get("t")) or t))     # מי שקורא אותה הולך מהסוף אחורה
    return what


def _event_near(lr, t):
    """מספר האירוע שהתחיל הכי קרוב ל-t, עד USER_MATCH_MIN דקות לכל צד (כמו במדד הרשמי), גם לפי השעה שלפני תיקון.
    אחרת None"""
    def gap(i):
        ev = lr["events"][i]
        return min(abs((parse_ts(x) - t).total_seconds()) for x in [ev["onset"]] + (ev.get("was") or [])[:1])
    best = min(range(len(lr["events"])), key=gap, default=None)
    return best if best is not None and gap(best) <= USER_MATCH_MIN * 60 else None


def _radar_rain(state, t):
    """המכ"ם ראה גשם מעל הבית בחצי השעה שלפני t: זה לא גשם שלא ידענו עליו (כמו במדד הרשמי)"""
    for w in (state.get("wave_log") or []) + [state.get("wave") or {}]:
        a, b = parse_ts(w.get("start")), parse_ts(w.get("last_wet"))
        if a and b and (w.get("by") != "report" or b > a) and a <= t and t - b <= timedelta(minutes=USER_MATCH_MIN):
            return True
    return False


def _opener(lr, ev):
    """הדיווח שקבע את שעת ההתחלה של האירוע, או None"""
    return next((u for u in lr["user"] if u.get("kind") == "rain" and not u.get("undone") and not u.get("same_as")
                 and (u["t"] == ev["of"] if ev.get("of") else (u.get("t") or "")[:16] == ev["onset"][:16])), None)


def _same_event(state, lr, i, t, entry, alert_times, exact):
    """הגשם הזה כבר נרשם. מתקנים את ההתחלה כשהדיווח מוקדם ממנה, או כשהשעה נבחרה בפירוש והמכ"ם הוא שקבע אותה"""
    ev = lr["events"][i]
    on = parse_ts(ev["onset"])
    late = (t - on).total_seconds() / 60.0
    if ev.get("by") in ("user", "family"):
        first = _opener(dict(lr, user=lr["user"][:-1]), ev)          # בלי הדיווח הזה עצמו
        if late > -1:
            entry["same_as"] = first["t"] if first else ev["onset"]
            return "continued"
        _retime(state, lr, i, t, alert_times, "user", entry["t"])
        for u in lr["user"]:
            if first and u is not entry and (u is first or u.get("same_as") == first["t"]):
                u["same_as"] = entry["t"]
        return "onset"
    entry["radar_lag"] = round(late, 1)
    if exact or late < 0:
        _retime(state, lr, i, min(t, on + timedelta(minutes=REPORT_RADAR_LATE_MIN)), alert_times, "user", entry["t"])
    return "radar_already"


def _retime(state, lr, i, t, alert_times, by, of):
    """האירוע התחיל בעצם ב-t: השעה, הדגימות, ההתראה מראש והכרטיס שלו מתוקנים. of = הדיווח שקבע את זה.
    was = מה שנרשם לפני כל תיקון, בשביל ביטול"""
    ev = lr["events"][i]
    was, old, iso = ev["onset"], parse_ts(ev["onset"]), t.isoformat(timespec="minutes")
    mine, keep = [], []
    for x in lr["samples"]:
        made = parse_ts(x.get("m"))
        if made and abs((made + timedelta(minutes=x["obs"]) - old).total_seconds()) < 90:
            obs = round((t - made).total_seconds() / 60.0, 1)
            if not 5 <= obs <= LEARN_WINDOW_MIN or abs(obs - x["pred"]) > LEARN_MATCH_MIN:
                continue
            x = dict(x, obs=obs, err=round(obs - x["pred"], 1), rep=by in ("user", "family"))
            if x.get("lo") is not None:
                x["inside"] = x["lo"] - 3 <= obs <= x["hi"] + 3
            mine.append(x)
        keep.append(x)
    lr["samples"] = keep
    others = dict(lr, events=[e for k, e in enumerate(lr["events"]) if k != i])
    alerted = _alerts_for(others, t, alert_times, now_alert_times(state))
    lead = round((t - min(alerted)).total_seconds() / 60.0) if alerted else None
    lr["misses"] = max(0, lr.get("misses", 0) + (lead is None) - (ev.get("alert_lead") is None))
    _refit(lr, update_spread=False)
    ev.setdefault("was", [was, ev.get("by")])
    ev.update(_errors(mine), onset=iso, by=by, of=of, alert_lead=lead,
              scale=[(ev.get("scale") or [1.0])[0], round(params({"learn": lr})["system"]["eta_scale"], 3)])
    for c in reversed(lr.get("cards") or []):
        if c.get("onset") == was:
            move = round((t - old).total_seconds() / 60.0)
            c.update({k: c[k] + move for k in ("lead", "first_err", "last_err") if c.get(k) is not None}, onset=iso)
            if c.get("lead") is not None and c["lead"] < 0:
                c["res"] = "miss"          # ההתראה יצאה אחרי שכבר התחיל לרדת
            elif c["res"] == "miss" and lead is not None:
                c.update(res="hit", lead=lead)
            break
    thr = lr.get("thr") or {}
    for d, k in ((lr, "reported"), (thr, "last_onset")):
        if d.get(k) == was:
            d[k] = iso
    if (lr.get("last_event") or {}).get("onset") == was:
        lr["last_event"] = ev


def _not_false(lr, t):
    """התראה שכבר נספרה כשווא, והתברר שהגשם שלה כן ירד"""
    a, b = (t - timedelta(minutes=90)).isoformat()[:16], t.isoformat()[:16]
    back = [m for m in lr.get("fa_recent") or [] if a <= m[:16] <= b]
    if back:
        lr["fa_recent"] = [m for m in lr["fa_recent"] if m not in back]
        lr["false_alarms"] = max(0, lr.get("false_alarms", 0) - len(back))
    if lr.get("cards"):
        lr["cards"] = [c for c in lr["cards"] if not (c.get("res") == "false" and a <= c["start"] <= b)]


# ------------------------------------------------------------------ ביטול

def undo_report(state, t, target=None):
    """30.11: ביטול דיווח שלך ("בטל" בטלגרם, או "ביטול" באתר האישי). מבטל את הדיווח האחרון (או את target) עד
    UNDO_MAX_H שעות לפני t: הדיווח נשאר ברשימה עם undone, ואם הוא פתח גשם - האירוע, הפספוס, הדגימות שלו ורוחב
    הטווח שהוא שינה חוזרים למה שהיו. מחזיר undone או nothing.
    5.6: האחרון = שנשלח אחרון. לדיווח מהאתר השעה שבה נשלח היא at, ו-t היא השעה שבה ירד"""
    lr = _learn(state)
    u = None
    for x in sorted(lr["user"], key=lambda x: x.get("at") or x.get("t") or "", reverse=True):
        xt = parse_ts(x.get("at") or x.get("t"))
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
    idx = [i for i, e in enumerate(lr["events"]) if e.get("by") == "user" and (e.get("of") or e.get("onset")) in (u["t"], on)]
    if not idx or lr["events"][idx[-1]].get("was") and _back(state, lr, idx[-1], u["t"]):
        return "undone"
    _undo_event(state, lr, ut, idx[-1])
    _promote_after(state, lr, u["t"])
    return "undone"


def _back(state, lr, i, undone_t):
    """בוטל דיווח שתיקן את השעה של גשם שכבר נרשם. השעה חוזרת למה שנשאר: הדיווח המוקדם מבין אלה שנשענו עליו, או מה
    שהמכ"ם קבע. מחזיר False כשלא נשאר שום דבר שתומך בגשם הזה"""
    ev = lr["events"][i]
    was, by = ev["was"]
    on, radar = parse_ts(was), by not in ("user", "family")
    others = [_opener(lr, e) for e in lr["events"] if e is not ev]
    near = lambda x: radar and not x.get("same_as") and abs(parse_ts(x["t"]) - on) <= timedelta(minutes=USER_MATCH_MIN) \
        and not any(x is o for o in others)
    left = [x for x in lr["user"] if x.get("kind") == "rain" and not x.get("undone") and (x.get("same_as") == undone_t or near(x))]
    # מול המכ"ם: רק שעה שנבחרה בפירוש, או מוקדמת משלו, הייתה מתקנת את ההתחלה גם לבדה
    first = next((x for x in left if not radar or x.get("how", "now") != "now" or parse_ts(x["t"]) < on), None)
    if first is None and not radar:
        return False
    t = on
    if first:
        t, by = parse_ts(first["t"]), "family" if first.get("src") == "family" else "user"
        if radar:
            t = min(t, on + timedelta(minutes=REPORT_RADAR_LATE_MIN))
    _retime(state, lr, i, t, [parse_ts(a.get("t")) for a in state.get("alerts", [])], by, first["t"] if first else None)
    if [ev["onset"], ev["by"]] == ev["was"]:
        ev.pop("was"), ev.pop("of")
    for x in left:
        if x is first:
            x.pop("same_as", None)
        elif x.get("same_as"):
            x["same_as"] = first["t"] if first else was
    return True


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
    if lr.get("cards"):        # 5.6: גשם שבוטל לא מופיע ב"מה למדנו מהאירוע"
        lr["cards"] = [c for c in lr["cards"] if c.get("onset") != ev["onset"]]
    lr["samples"] = [x for x in lr["samples"] if not (
        parse_ts(x.get("m")) and abs((parse_ts(x["m"]) + timedelta(minutes=x["obs"]) - ut).total_seconds()) < 90)]
    sys_p = lr["params"].setdefault("system", {})
    if ev.get("spread") and abs(float(sys_p.get("spread", 0)) - ev["spread"][1]) < 1e-3:
        sys_p["spread"] = ev["spread"][0]       # רק אם שום אירוע אחר לא שינה אותו מאז
    _refit(lr, update_spread=False)
    lr["last_event"] = dict(lr["events"][-1]) if lr["events"] else None
    if lr.get("reported") == ev["onset"]:
        lr["reported"] = lr["last_event"]["onset"] if lr["last_event"] else None
