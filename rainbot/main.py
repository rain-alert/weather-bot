"""ריצה אחת של הבוט: מכ"ם + מקורות נוספים -> ניתוח -> החלטה -> טלגרם -> מצב, לוג ודשבורד"""
import argparse
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta

import numpy as np
import requests

from . import (alerts, confidence, family, feedback, forecast, ims, ims_radar, learn, live, messages, sources, stability,
               storage, telegram, thresholds, timing)
from .analysis import analyze
from .config import (BACKUP_MIN_NC_P, AGE_AWARE_STAGE, IMS_RADAR_ENABLED, MAX_FRAME_AGE_MIN, OUT_DIR, RADAR_PRIMARY, RADAR_STALE_SWITCH_MIN, RESUME_NEARBY,
                     STALE_ALERT_MIN, STATE_DIR, STATUS_PUBLISH, STORM_HOLD_MIN, STORM_MIN_RUN_GAP_S,
                     STORM_POLL_S, STORM_RADIUS_KM, STORM_TAIL_MIN, SUSPICIOUS_MIN_CELLS, TZ, VERSION)
from .radar import XX, YY, fetch_frames_index, load_fields
from .render import render_png

DELIVERED = ("ok", "maybe")


# 3.2: איזה מכ"ם שימש בריצה האחרונה, והשוואה בין שני המקורות (נרשם בלוג כ-ims_cmp)
RADAR_INFO = {}


def _quick_diag(fields, frames, now):
    raw = fields[-1]
    dist = np.hypot(XX, YY)
    m = raw >= 20.0
    return {"age": round((now.timestamp() - frames[-1]["time"]) / 60.0, 1),
            "near": round(float(dist[m].min()), 1) if m.any() else None,
            "at": bool(learn.point_wet(raw)),
            "pk": round(float(raw[dist <= 4.0].max()), 1),
            "ft": int(frames[-1]["time"])}      # 3.4: זמן הפריים (לאישור RainViewer בשני פריימים)


def get_radar(session, now, keep=True):
    """מחזיר (שדות, פריימים, None) או (None, None, הודעת שגיאה).
    3.2: שני מקורות. הראשי (RADAR_PRIMARY, ברירת מחדל RainViewer) משמש כל עוד הוא תקין ולא ישן
    מהשני ביותר מ-RADAR_STALE_SWITCH_MIN דקות; אחרת המכ"ם השני"""
    RADAR_INFO.clear()
    got = {"rainviewer": get_rainviewer(session, now)}
    if IMS_RADAR_ENABLED and isinstance(session, requests.Session):
        got["ims"] = get_ims_radar(session, now, keep)
    cmp = {k: (_quick_diag(v[0], v[1], now) if v[2] is None else {"err": v[2][:60]}) for k, v in got.items()}
    if "ims" in got and got["ims"][2] is None and got["ims"][1][-1].get("stored"):
        cmp["ims"]["stored"] = got["ims"][1][-1]["stored"]      # 5.0: האתר לא ענה, הפריים מהשמורים
    order = [RADAR_PRIMARY] + [k for k in ("rainviewer", "ims") if k != RADAR_PRIMARY]
    ok = [k for k in order if k in got and got[k][2] is None]
    # 4.0: מכ"ם השירות ראשי כל עוד הוא עדכני (עד 20 דק' מזמן המדידה); RainViewer רק כגיבוי (sources.py)
    use = sources.choose(ok, cmp, RADAR_PRIMARY) if ok else None
    RADAR_INFO.update(src=use, cmp=cmp if len(got) > 1 else None)
    if use is None:
        return got["rainviewer"] if RADAR_PRIMARY not in got else got[RADAR_PRIMARY]
    return got[use]


def get_ims_radar(session, now, keep=True):
    """keep: 5.0 - הפריימים נשמרים בין ריצות (FrameStore), וכשהאתר לא עונה ממשיכים עם השמורים"""
    try:
        fields, frames = ims_radar.get_fields(session, ims_radar.FrameStore() if keep else None, now.timestamp())
        age = (now.timestamp() - frames[-1]["time"]) / 60.0
        if age > MAX_FRAME_AGE_MIN:
            raise RuntimeError(f"הפריים האחרון ישן ({age:.0f} דקות)")
        return fields, frames, None
    except (RuntimeError, KeyError, ValueError, TypeError, IndexError, OSError, requests.RequestException) as e:
        return None, None, str(e) or type(e).__name__


def get_rainviewer(session, now):
    """מחזיר (שדות, פריימים, None) או (None, None, הודעת שגיאה)"""
    try:
        host, frames = fetch_frames_index(session)
        fields, frames = load_fields(session, host, frames)
        age = (now.timestamp() - frames[-1]["time"]) / 60.0
        if age > MAX_FRAME_AGE_MIN:
            raise RuntimeError(f"הפריים האחרון ישן ({age:.0f} דקות)")
        return fields, frames, None
    except (RuntimeError, KeyError, ValueError, TypeError, IndexError, requests.RequestException) as e:
        return None, None, str(e) or type(e).__name__


def sources_status(radar_ok, age_min, fsum, gauge):
    g = None
    if gauge is not None:
        g = {"ok": bool(gauge.get("ok")), "mm_10min": gauge.get("mm"), "station": gauge.get("station"),
             "t": gauge.get("t")}
    return {"radar": {"ok": radar_ok, "age_min": None if age_min is None else round(age_min, 1)},
            "forecast": fsum, "ims": g}


class Sender:
    """שולח לטלגרם, או במצב dry-run רק מדפיס. מחזיר ok / maybe / fail / dry"""

    def __init__(self, dry_run):
        self.dry_run = dry_run
        self.sent = []

    def text(self, kind, msg):
        if self.dry_run:
            print(f"[dry-run] הודעה ({kind}):\n{msg}")
            return "dry"
        d = telegram.send_telegram(msg)
        self.sent.append(kind if d in DELIVERED else f"{kind}:fail")
        return d


def run(dry_run=False, png=None, save_frames=None):
    if not dry_run:
        missing = [n for n in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") if not getattr(telegram.config, n)]
        if missing:
            print(f"חסרים משתני סביבה: {', '.join(missing)}")
            return 1

    now = datetime.now(TZ)
    state = storage.load_state()
    if learn.restore_from_status(state, os.path.join(STATE_DIR, "published_status.json")):
        print("הלמידה שוחזרה מ-status.json")
    fixed = learn.repair(state)
    if fixed:
        print(f"תיקון הלמידה: {fixed}")
    fixed = learn.repair_2dec(state)
    if fixed:
        print(f"תיקון הלמידה (2.12): {fixed}")
    fb = None
    if not dry_run:     # 3.2: הדיווחים שלך מטלגרם ("גשם" / "יבש")
        fb = feedback.poll(state, now, [storage.parse_ts(a.get("t")) for a in state.get("alerts", [])])
        if fb:
            print(f"דיווחים מטלגרם: {fb}")
        fam = family.poll(state, now, [storage.parse_ts(a.get("t")) for a in state.get("alerts", [])])
        if fam:     # 30.11: כפתור "יורד גשם" של המשפחה. בלוג רק התוצאות, בלי קודים
            print(f"דיווחי משפחה: {fam}")
            fb = (fb or []) + [("family", x) for x in fam]
    with requests.Session() as session:
        fields, frames, radar_err = get_radar(session, now, keep=not dry_run)
        fc = forecast.get_forecast(session, state, now)
        gauge = ims.fetch_gauge(session, now)
    fsum = forecast.summary(fc, now)
    out = Sender(dry_run)
    health = alerts.radar_health(state, radar_err is None, now)
    if not dry_run:
        system_notices(state, out, now, radar_err is None)

    # ---------------------------------------------------------- אין מכ"ם
    if radar_err:
        print(f"שגיאה בקבלת נתוני מכ\"ם: {radar_err}")
        if health == "down":
            d = out.text("radar_down", messages.radar_down_message(storage.parse_ts(state.get("radar_fail_since")),
                                                                    radar_err))
            alerts.mark_health(state, "down", d in DELIVERED)
        summary = {"v": VERSION, "t": now.isoformat(timespec="seconds"), "radar_err": radar_err,
                   "fc_prob": (fsum or {}).get("prob"), "ims_mm": (gauge or {}).get("mm"), "extra": out.sent}
        print(json.dumps(summary, ensure_ascii=False))
        if not dry_run:
            storage.save_state(state)
            storage.append_history(summary)
            radar_time = storage.parse_ts(state.get("last_radar"))
            storage.write_status(None, {}, state, radar_time, now, sources_status(False, None, fsum, gauge))
        # תקלת מכ"ם היא מצב צפוי שהבוט מטפל בו בעצמו (נרשם בלוג ובדשבורד, והודעה בטלגרם אחרי
        # RADAR_DOWN_ALERT_MIN דקות). לא מסמנים את הריצה כנכשלת, כדי שתקלה רגעית אצל RainViewer
        # לא תשלח מייל "Run failed" מ-GitHub
        return 0

    # ---------------------------------------------------------- ניתוח
    messages.set_source(RADAR_INFO.get("src") or "rainviewer")
    times = [f["time"] for f in frames]
    radar_time = datetime.fromtimestamp(times[-1], TZ)
    radar_iso = radar_time.isoformat(timespec="seconds")
    age_min = (now - radar_time).total_seconds() / 60.0
    if older_frame(state, radar_time, RADAR_INFO.get("src")):
        # 4.1.1: המכ"ם החזיר פריים ישן מזה שכבר נותח (7.12 13:32: 13:15 אחרי 13:20). לא מנתחים אחורה בזמן
        summary = {"v": VERSION, "t": now.isoformat(timespec="seconds"), "radar": radar_iso, "hold": "old_frame",
                   "last": state.get("last_radar")}
        print(json.dumps(summary, ensure_ascii=False))
        if not dry_run:
            storage.save_state(state)
            storage.append_history(summary)
        return 0
    lp = learn.params(state)["system"]
    res = analyze(fields, times, spread=lp["spread"], rot=lp.get("rot", 0.0), thr=thresholds.current(state))
    learn.apply(res, state)          # 3.2: תיקון זמני ההגעה לפי מה שנלמד מאירועים קודמים
    if AGE_AWARE_STAGE:
        timing.apply_age(res, age_min)   # 4.0: השלב לפי הזמן שנשאר מעכשיו (המכ"ם מגיע באיחור של 7-15 דק')
    alerts.apply_sources(res, fc, gauge, radar_time, RADAR_INFO.get("cmp"), state)
    alerts.indication_candidate(res)      # 2.12: מערכת בציון 2 מועמדת לזיהוי מוקדם
    stability.track(state, res, radar_time)   # 3.5: מהירות חריגה, וזמן הגעה שקופץ בין פריימים
    res["conf"] = confidence.assess(res, age_min, RADAR_INFO.get("src") or "rainviewer")   # 4.0: ביטחון בזמן
    if not dry_run:
        sources.track(state, RADAR_INFO.get("cmp"), RADAR_INFO.get("src"))
    raw = fields[-1]

    if health == "up":
        alerts.mark_health(state, "up", out.text("radar_up", messages.radar_up_message(radar_time)) in DELIVERED)

    sent = False
    stage = res["stage"]
    png_bytes = None
    delivery, hold, sent_why = None, None, None
    if stage is None:
        hold = "no_rain"
    elif not alerts.qualifies(res):
        hold = "low_score"
    else:
        diag = res.get("diag") or {}
        go, why = alerts.send_decision(state, stage, now, radar_iso, res.get("peak_dbz"), diag.get("max_dbz_4km"),
                                       near={"d10": diag.get("max_dbz_10km"), "up": diag.get("upwind20_km"),
                                                     "p": (res.get("nowcast") or {}).get("p")})
        if go and why == "escalation" and alerts.age_only_repeat(res, state, radar_iso):
            # 4.0.2: השלב עלה רק כי הפריים התיישן, והפריים הזה כבר נבדק בריצה קודמת: בלי מידע חדש אין החמרה.
            # ב-7.12 11:15 נשלחה "מיידית" על פריים 11:05 שב-11:12 היה "מוקדמת"
            go, why = False, "same_frame"
        if not go and live.resume(state, now, why) and (RESUME_NEARBY or not res.get("nearby")):
            go, why = True, "resumed"     # 3.2: הגשם חזר אחרי "כבר לא צפוי". 3.4: לא על "גשם באזור"
        if go and stage != "now" and age_min > STALE_ALERT_MIN:
            go, why = False, "stale_frame"   # 3.4: 11:07 (3.12) נשלח "גשם באזור" על פריים מ-10:50
        if go and backup_unconfirmed(res, RADAR_INFO.get("src"), state, radar_iso):
            go, why = False, "backup_unconfirmed"
        msg = messages.build_message(res, radar_time, now, gauge, why)
        if dry_run:
            print(msg)
            print(f"[dry-run] לפי המצב השמור ההתראה {'הייתה נשלחת' if go else 'לא הייתה נשלחת'} ({why})")
            hold = "dry_run"
        elif not go:
            hold = why
        else:
            png_bytes = render_png(raw, res, radar_time)
            delivery = telegram.deliver(png_bytes, msg)
            sent = delivery != "fail"
            sent_why, hold = (why, None) if sent else (None, "send_failed")
            res["sent_why"] = sent_why

    # ---------------------------------------------------------- הודעה חיה (3.2)
    live_act = None
    if not dry_run:
        if sent:
            live.remember(state, res, now, radar_iso, True)
        else:
            live_act = live.update(state, res, radar_time, now, radar_iso, gauge)

    # ---------------------------------------------------------- למידה (3.2)
    learn_ev, verify_s, thr_ch = None, None, None
    if not dry_run:
        alert_times = [storage.parse_ts(a.get("t")) for a in state.get("alerts", [])]
        if sent and stage != "now":       # 1.12: "יורד גשם עכשיו" אינה התראה מראש
            alert_times.append(now)
        learn_ev = learn.observe(state, raw, radar_time, alert_times)
        learn.record(state, res, radar_time, sent)
        # 3.2: למידה מכל פריים - גם מגשם חלש ורחוק (בודק את התנועה של לפני 30 דקות מול עכשיו)
        verify_s = learn.verify_step(state, raw, radar_time, res.get("motion"))
        thr_ch = thresholds.step(state, res, radar_time, learn.point_wet(raw))   # 3.3: הספים לומדים

    # ---------------------------------------------------------- הודעות נוספות (3.1)
    if not sent and alerts.rain_end_decision(state, res, now):
        end_msg = "\n".join([messages.rain_end_message(fsum)] + learn.summary_lines(state))
        delivered = out.text("rain_end", end_msg) in DELIVERED
        alerts.mark_rain_end(state, now, delivered)
        if delivered:
            learn.mark_reported(state)
    elif not sent and alerts.watch_decision(state, res, now):
        if out.text("watch", messages.watch_message(res, radar_time, now)) in DELIVERED:
            state["last_watch"] = now.isoformat(timespec="seconds")
    elif not sent and alerts.headsup_decision(state, fsum, now, res):
        if out.text("headsup", messages.headsup_message(fsum)) in DELIVERED:
            state["last_headsup"] = now.isoformat(timespec="seconds")

    # ---------------------------------------------------------- תמונות ונתונים לבדיקה
    suspicious = (not sent) and res["diag"]["raw20_10km"] >= SUSPICIOUS_MIN_CELLS
    meta = {"radar": radar_iso, "stage": stage, "src": res["src"], "sent": sent, "v": VERSION}
    if png:
        with open(png, "wb") as f:
            f.write(render_png(raw, res, radar_time))
    if save_frames:
        storage.save_snapshot(save_frames, fields, times, meta)
    if not dry_run and (sent or suspicious):
        os.makedirs(OUT_DIR, exist_ok=True)
        base = f"{'alert' if sent else 'suspicious'}_{radar_time:%Y%m%d_%H%M}"
        with open(os.path.join(OUT_DIR, base + ".png"), "wb") as f:
            f.write(png_bytes or render_png(raw, res, radar_time))
        storage.save_snapshot(os.path.join(OUT_DIR, base + ".npz"), fields, times, meta)

    m = res["motion"]
    summary = {"v": VERSION, "t": now.isoformat(timespec="seconds"), "radar": radar_iso,
               "rain_cells": res["rain_cells"], "stage": stage, "src": res["src"], "eta": res["eta"],
               "score": res["score"],
               "speed": round(m["speed"], 1) if m else None,
               "heading": round(math.degrees(math.atan2(m["vx"], m["vy"])) % 360) if m else None,
               **res["diag"], "cell": res["cell_dbg"], "sent": sent, "hold": hold, "sent_why": sent_why,
               "trend": res.get("trend"), "boost": res.get("boost"), "fc_agree": res.get("forecast_agree"),
               "fc_prob": (fsum or {}).get("prob"), "ims_mm": (gauge or {}).get("mm"),
               "frames": len(frames),
               # 3.2: חיזוי לנקודה - סיכוי, טווח זמן ההתחלה, ומספר האזורים עם תנועה מקומית
               "nc": ({k: res["nowcast"][k] for k in ("p", "eta", "eta_mid", "dur", "blocks")}
                      if res.get("nowcast") else None),
               "watch": ({"eta": res["watch"]["eta"], "score": res["watch"]["score"],
                          "fc": res["watch"].get("forecast_agree"), "ok": alerts.watch_ok(res)}
                         if res.get("watch") else None)}
    if RADAR_INFO.get("src") and RADAR_INFO["src"] != "rainviewer":
        summary["radar_src"] = RADAR_INFO["src"]
    if RADAR_INFO.get("cmp"):
        summary["ims_cmp"] = RADAR_INFO["cmp"]
    if live_act:
        summary["live"] = live_act
    if learn_ev:
        summary["learn"] = learn_ev
    if verify_s:
        summary["verify"] = verify_s
    if res.get("thr_sig"):
        summary["sig"] = res["thr_sig"]
    if res.get("nearby_veto"):
        summary["nv"] = res["nearby_veto"]     # 3.4: "גשם באזור" נחסם (הגשם מתרחק / החיזוי בטוח שיחלוף)
    if res.get("unclear"):
        summary["unc"] = [x.strftime("%H:%M") for x in res["unclear"]]   # 3.5: זמן ההגעה לא ברור
    if res.get("speed_outlier"):
        summary["so"] = res["speed_outlier"]   # 3.5: מהירות חריגה [המהירות, החציון הקודם]
    if res.get("conf"):
        summary["conf"] = res["conf"]["level"][0] + (":" + ",".join(res["conf"]["why"]) if res["conf"]["why"] else "")
    if res.get("eta_now") is not None:
        summary["eta_now"] = res["eta_now"]      # 4.0: זמן ההגעה מעכשיו (אחרי גיל הפריים)
    if res.get("stage_frame"):
        summary["stage_frame"] = res["stage_frame"]   # 4.0: השלב לפי זמן הפריים, כשהוא שונה
    if res.get("eta_mid") is not None and res.get("stage") in ("early", "imminent"):
        summary["eta_mid"] = res["eta_mid"]
    if res.get("rv_rejected"):
        summary["rv_rej"] = True               # 3.4: RainViewer לבד, בלי אישור בפריים שני
    if thr_ch:
        summary["thr"] = thr_ch
    if fb:
        summary["user"] = fb
    if res.get("learn_scale") not in (None, 1.0):
        summary["scale"] = res["learn_scale"]
    if out.sent:
        summary["extra"] = out.sent
    if delivery and delivery != "ok":
        summary["delivery"] = delivery
    print(json.dumps(summary, ensure_ascii=False))

    if not dry_run:
        try:      # 4.0: שכבות המכ"ם לאתר (המכ"ם שנותח, עם זמני המדידה)
            state["_frames_pub"] = dict(storage.write_overlays(fields, times), src=RADAR_INFO.get("src"))
        except (OSError, ValueError) as e:
            print(f"שכבות המכ\"ם לאתר לא נשמרו: {type(e).__name__}")
        alerts.update_state(state, res, now, radar_time, sent, delivery, virtual=(hold == "user_rain"))
        alerts.remember_rv(state, RADAR_INFO.get("cmp"))
        if storm_weather(res):
            state["storm_seen"] = now.isoformat(timespec="seconds")
        state["last_radar"] = radar_iso
        state["last_radar_src"] = RADAR_INFO.get("src")
        state["last_near"] = {"km": res["diag"].get("nearest_km"), "raw_km": res["diag"].get("nearest15_km"),
                              "t": radar_iso}   # לדיווחי משפחה (3.4: גם המרחק בשדה הגולמי)
        storage.save_state(state)
        storage.append_history(summary)
        storage.write_status(res, summary, state, radar_time, now,
                             sources_status(True, age_min, fsum, gauge), alerts.qualifies(res))
    return 0


def system_notices(state, out, now, radar_ok):
    """5.0: הודעות על הבוט עצמו: המכ"ם הראשי נפל לשעה / חזר, והבוט לא רץ 15+ דקות"""
    prev = storage.parse_ts(state.get("last_run"))
    state["last_run"] = now.isoformat(timespec="seconds")
    if alerts.run_gap(state, prev, now) and out.text("run_gap", messages.run_gap_message(prev, now)) in DELIVERED:
        state["run_gap_sent"] = now.isoformat(timespec="seconds")
    ims = (RADAR_INFO.get("cmp") or {}).get("ims")
    if ims is None or not radar_ok:
        return          # אין שום מכ"ם: ההודעה "הבוט לא רואה מכ"ם" מטפלת בזה
    kind = alerts.primary_health(state, not ims.get("err") and not ims.get("stored"), now)
    if kind == "down":
        msg = messages.primary_down_message(storage.parse_ts(state["ims_fail_since"]))
        if out.text("primary_down", msg) in DELIVERED:
            state["ims_down_notified"] = True
    elif kind == "up" and out.text("primary_up", messages.primary_up_message()) in DELIVERED:
        state.pop("ims_down_notified", None)


def backup_unconfirmed(res, src, state, radar_iso):
    """4.1.4: התראה על גשם מתקרב לפי מכ"ם הגיבוי (RainViewer), כשהחיזוי לנקודה כמעט 0: רק אם גם הפריים
    הקודם של הגיבוי הראה את השלב הזה. ב-8.12 22:35 נשלח "תא גשם מגיע ממש עכשיו" לפי RainViewer (p=0.0, מכ"ם
    השירות בן 20 דק'), ומכ"ם השירות לא ראה גשם עד 4 ק"מ. מחזיר True = לא לשלוח עכשיו"""
    if src != "rainviewer" or res.get("stage") not in ("early", "imminent"):
        state.pop("backup_seen", None)
        return False
    p = (res.get("nowcast") or {}).get("p") or 0.0
    if p >= BACKUP_MIN_NC_P:
        return False
    prev = state.get("backup_seen")
    state["backup_seen"] = radar_iso
    return prev is None or prev == radar_iso


def older_frame(state, radar_time, src):
    """4.1.1: אותו מקור מכ"ם החזיר פריים ישן מהאחרון שנותח. מעבר בין מקורות (גיבוי -> ראשי) מותר"""
    last = storage.parse_ts(state.get("last_radar"))
    return bool(last and radar_time < last and src and state.get("last_radar_src") == src)


# ------------------------------------------------------------------ מצב סערה (3.2)

def storm_weather(res):
    """יש גשם עד 100 ק"מ, התראה, או מועמד למעקב"""
    near = res["diag"].get("nearest_km")
    return bool(alerts.qualifies(res) or res.get("watch") or (near is not None and near <= STORM_RADIUS_KM))


def storm_active(state, now):
    seen = storage.parse_ts(state.get("storm_seen"))
    return bool(seen and now - seen <= timedelta(minutes=STORM_HOLD_MIN))


def newest_frame_time(session):
    """זמן הפריים האחרון באינדקס של RainViewer (בקשה קטנה), או None בתקלה"""
    best = None
    try:
        _, frames = fetch_frames_index(session)
        best = int(frames[-1]["time"])
    except (RuntimeError, KeyError, ValueError, TypeError, IndexError, requests.RequestException):
        pass
    if IMS_RADAR_ENABLED:      # 3.2: המכ"ם הישראלי מתעדכן כל 5 דקות
        try:
            idx = ims_radar.http_get(session, ims_radar.IMS_RADAR_INDEX, tries=1, headers=ims_radar.HEADERS).json()
            frames = ims_radar.parse_index(idx)
            if frames:
                best = max(best or 0, int(frames[-1]["time"]))
        except (RuntimeError, KeyError, ValueError, TypeError, IndexError, requests.RequestException):
            pass
    return best


def publish_status():
    if not STATUS_PUBLISH:
        return
    try:
        subprocess.run(["bash", os.path.join(os.path.dirname(__file__), "..", "scripts", "publish_status.sh")],
                       timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"פרסום הדשבורד נכשל: {type(e).__name__}")


def storm_loop(budget_min, run_once=None, clock=time.monotonic, sleep=time.sleep, newest=None, publish=None):
    """ריצה רגילה, ואם יש מצב סערה: ממשיכים לחכות לפריימים חדשים עד budget_min דקות"""
    run_once = run_once or (lambda: run())
    publish = publish or publish_status
    start = clock()
    rc = run_once()
    last_run = clock()
    runs = 1
    if storm_active(storage.load_state(), datetime.now(TZ)):
        publish()          # בסערה הדשבורד מתעדכן אחרי כל פריים, לא רק בסוף הריצה
    with requests.Session() as session:
        newest = newest or (lambda: newest_frame_time(session))
        while True:
            state = storage.load_state()
            if not storm_active(state, datetime.now(TZ)):
                break
            last = storage.parse_ts(state.get("last_radar"))
            last_ts = last.timestamp() if last else 0
            if (clock() - start) / 60.0 > budget_min - STORM_TAIL_MIN:
                break
            sleep(STORM_POLL_S)
            t = newest()
            if t is None or t <= last_ts or clock() - last_run < STORM_MIN_RUN_GAP_S:
                continue
            rc = run_once()
            last_run = clock()
            runs += 1
            publish()
    print(f"מצב סערה: {runs} ניתוחים בריצה הזו")
    return rc


def test_telegram():
    """בדיקת חיבור. 3.2: ReadTimeout ("maybe") = טלגרם קיבל את הבקשה אבל ענה לאט. זו לא תקלה:
    ההודעה כמעט תמיד מגיעה, ובהתראות אמיתיות הבוט מתייחס לזה כנשלח. לכן גם כאן זה לא נכשל"""
    word = {"ok": "נשלחה", "maybe": "כנראה נשלחה (טלגרם ענה לאט)", "fail": "נכשלה"}
    r_msg = telegram.send_telegram(messages.test_message())
    r_img = telegram.send_telegram_photo(render_png(np.zeros(XX.shape, np.float32), {}, None),
                                         "🖼️ בדיקת שליחת תמונה")
    print(f"ההודעה {word.get(r_msg, r_msg)} | התמונה {word.get(r_img, r_img)}")
    return 0 if (r_msg in DELIVERED and r_img in DELIVERED) else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="בלי שליחה ובלי שמירת מצב")
    ap.add_argument("--png", help="שמירת תמונת בקרה (למשל out.png)")
    ap.add_argument("--save-frames", help="שמירת נתוני המכ\"ם (npz) להרצה חוזרת")
    ap.add_argument("--test-telegram", action="store_true", help="שולח הודעת בדיקה ותמונת בדיקה וסיים")
    ap.add_argument("--storm", type=float, default=0, metavar="MIN",
                    help="מצב סערה: כשיש גשם בטווח, להמשיך לנתח כל פריים חדש עד MIN דקות")
    a = ap.parse_args(argv)
    if a.test_telegram:
        sys.exit(test_telegram())
    if a.storm > 0 and not a.dry_run:
        sys.exit(storm_loop(a.storm))
    sys.exit(run(a.dry_run, a.png, a.save_frames))
