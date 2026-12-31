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

from . import (alerts, brain, confidence, family, feedback, forecast, ims, ims_radar, learn, live, memory, messages, mirror, push,
               radar_pics, season, shadow, site_reports, sources, stability, storage, telegram, thresholds, timing, wave)
from .analysis import analyze
from .config import (BACKUP_MIN_NC_P, AGE_AWARE_STAGE, HISTORY_FILE, IMS_RADAR_ENABLED, LOG_ROWS, MAX_FRAME_AGE_MIN, OUT_DIR, RADAR_PRIMARY, RESUME_NEARBY,
                     STALE_ALERT_MIN, STATUS_PUBLISH, STORM_HOLD_MIN, STORM_MIN_RUN_GAP_S,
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
    שני מקורות, והבחירה ביניהם ב-sources.choose"""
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


def sources_status(radar_ok, age_min, fsum, gauge, gauges=None):
    g = {"ok": True, "gauges": gauges} if gauges else None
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
    """ריצה אחת. 5.0: כל שלב בפונקציה משלו: collect -> analyze_frame -> decide -> deliver -> learn_from_frame ->
    extra_messages -> publish"""
    if not dry_run:
        missing = [n for n in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") if not getattr(telegram.config, n)]
        if missing:
            print(f"חסרים משתני סביבה: {', '.join(missing)}")
            return 1

    now = datetime.now(TZ)
    state = storage.load_state()
    if not dry_run and learn.missing(state) and learn.restore(state, mirror.safe("restore")):
        print("הלמידה שוחזרה מהמסד הפרטי")
    mirror.safe("catch_up", state.get("tg_log", []))
    fb = None if dry_run else read_reports(state, now)
    d = collect(state, now, dry_run)
    mirror.context(radar=d.get("iso"), src=RADAR_INFO.get("src"), seen=now)
    out = Sender(dry_run)
    health = alerts.radar_health(state, d["err"] is None, now)
    if not dry_run:
        system_notices(state, out, now, d["err"] is None)
    if d["err"]:
        return no_radar(state, now, d, out, health, dry_run)

    messages.set_source(RADAR_INFO.get("src") or "rainviewer")
    radar_time, radar_iso = d["time"], d["iso"]
    if older_frame(state, radar_time, RADAR_INFO.get("src")):
        # 4.1.1: המכ"ם החזיר פריים ישן מזה שכבר נותח (7.12 13:32: 13:15 אחרי 13:20). לא מנתחים אחורה בזמן
        summary = {"v": VERSION, "t": now.isoformat(timespec="seconds"), "radar": radar_iso, "hold": "old_frame",
                   "last": state.get("last_radar")}
        log_row(summary, dry_run)
        if not dry_run:
            save(state)
            storage.append_history(summary)
        return 0
    res = analyze_frame(state, d, dry_run)
    mirror.context(radar=radar_iso, src=RADAR_INFO.get("src"), seen=now, stage=res["stage"], score=res.get("score"),
                   eta=res.get("eta"))
    if health == "up":
        alerts.mark_health(state, "up", out.text("radar_up", messages.radar_up_message(radar_time)) in DELIVERED)

    memory.safe(learned_view, state, res, d)
    act = decide_and_send(state, res, d, now, dry_run)
    live_act = None
    if not dry_run:       # הודעה חיה (3.2)
        if act["sent"]:
            live.remember(state, res, now, radar_iso, True)
        else:
            live_act = live.update(state, res, radar_time, now, radar_iso, d["gauge"])
    learned = {} if dry_run else learn_from_frame(state, res, d, now, act["sent"])
    if not dry_run and RADAR_INFO.get("src") == "ims":      # 5.0: מנוע התחזית המשופר, רק לתיעוד
        learned["shadow"] = shadow.safe_step(state, res, ims_radar.FrameStore().fields, radar_time, now, d["age"])
    extra_messages(state, res, d, now, act["sent"], out)
    save_pictures(res, d, act, png, save_frames, dry_run)
    summary = summary_row(state, res, d, now, act, live_act, learned, fb, out)
    log_row(summary, dry_run)
    if not dry_run:
        publish(state, res, d, now, act, summary)
    return 0


def log_row(row, full):
    """5.4: השורה המלאה של כל ניתוח נשמרת במצב ובמסד הפרטי. הלוג של GitHub פתוח לכל אחד, ולכן בו רק שהריצה עברה"""
    if full or LOG_ROWS:
        print(json.dumps(row, ensure_ascii=False))
    else:
        print(f"{row['v']} {row['t'][11:16]}: " + (f"נבדקה תמונת מכ\"ם מ-{row['radar'][11:16]}" if row.get("radar") else "אין מכ\"ם"))


def read_reports(state, now):
    """הדיווחים שלך מטלגרם ("גשם" / "יבש", 3.2) ומהאתר האישי (5.6), ולחיצות המשפחה (30.11) והאתר הציבורי (5.7), בלי קודים"""
    alert_times = lambda: [storage.parse_ts(a.get("t")) for a in state.get("alerts", [])]
    site = mirror.safe("reports")          # ברקע, בזמן שטלגרם והמשפחה נקראים
    fb = feedback.poll(state, now, alert_times())
    fam = family.poll(state, now, alert_times())
    if fam:
        fb = (fb or []) + [("family", x) for x in dict.fromkeys(fam)]       # 5.7: כל תוצאה פעם אחת, גם כשלחצו עשרות באתר
    if fb:
        # 2.12: דיווח "גשם" שהגיע באיחור מוחק מקרה "התראת שווא" של אותו זמן מלמידת הספים
        thresholds.drop_rainy_negatives(state)
        if any(x[1] in ("onset", "radar_already") for x in fb):
            wave.reported(state, now)
    mine = site_reports.poll(state, now, alert_times(), site() if site else ())
    if mine:
        thresholds.drop_rainy_negatives(state)
        fb = (fb or []) + [("site", x) for x in mine]
    return fb


def save(state):
    """שומר את המצב, ורק אז מסמן באתר האישי שהדיווחים ממנו טופלו"""
    answers = state.pop("_answers", None)
    storage.save_state(state)
    if answers:
        mirror.safe("answer", answers)


def collect(state, now, dry_run=False):
    """כל הנתונים של הריצה: מכ"ם, תחזית, מד גשם"""
    with requests.Session() as session:
        fields, frames, err = get_radar(session, now, keep=not dry_run)
        fc = forecast.get_forecast(session, state, now)
        gauge = ims.fetch_gauge(session, now)
        # 5.0: כשהאתר של השירות לא עונה למכ"ם אין טעם לחכות לו שוב
        site = (RADAR_INFO.get("cmp") or {}).get("ims") or {"err": "off"}
        gauges = {} if site.get("err") or site.get("stored") else ims.fetch_last_hour(session, now)
    d = {"fields": fields, "frames": frames, "err": err, "fc": fc, "fsum": forecast.summary(fc, now), "gauge": gauge,
         "gauges": gauges}
    if not err:
        d["times"] = [f["time"] for f in frames]
        d["time"] = datetime.fromtimestamp(d["times"][-1], TZ)
        d["iso"] = d["time"].isoformat(timespec="seconds")
        d["age"] = (now - d["time"]).total_seconds() / 60.0
    return d


def no_radar(state, now, d, out, health, dry_run):
    """אין אף מכ"ם. זה מצב צפוי שהבוט מטפל בו בעצמו (נרשם בלוג ובדשבורד, והודעה בטלגרם אחרי
    RADAR_DOWN_ALERT_MIN דקות). הריצה לא מסומנת כנכשלת, כדי שתקלה רגעית לא תשלח מייל "Run failed" מ-GitHub"""
    print(f"שגיאה בקבלת נתוני מכ\"ם: {d['err']}")
    if health == "down":
        sent = out.text("radar_down", messages.radar_down_message(storage.parse_ts(state.get("radar_fail_since")),
                                                                 d["err"]))
        alerts.mark_health(state, "down", sent in DELIVERED)
    summary = {"v": VERSION, "t": now.isoformat(timespec="seconds"), "radar_err": d["err"],
               "fc_prob": (d["fsum"] or {}).get("prob"), "ims_mm": (d["gauge"] or {}).get("mm"), "extra": out.sent}
    log_row(summary, dry_run)
    if not dry_run:
        save(state)
        storage.append_history(summary)
        to_private(state, storage.write_status(None, {}, state, storage.parse_ts(state.get("last_radar")), now,
                                               sources_status(False, None, d["fsum"], d["gauge"], d.get("gauges"))), now)
    return 0


def to_private(state, status, now):
    """5.2: המצב המלא והשורה של הניתוח, לאתר הפרטי. 5.4: גם מה שנלמד, והגיבוי שממנו משחזרים"""
    mirror.safe("state", {"status": status, "memory": memory.public(state, now)}, storage.backup(state, now), now)
    mirror.safe("rows", HISTORY_FILE)


def analyze_frame(state, d, dry_run=False):
    """הניתוח, וכל התיקונים שאחריו: כיול שנלמד, גיל הפריים, מקורות נוספים, יציבות וביטחון"""
    lp = learn.params(state)["system"]
    thr = thresholds.current(state)
    if brain.active(state, "thr"):       # 5.1
        thr["nearby_dbz"] = memory.stable_threshold(state)
    res = analyze(d["fields"], d["times"], spread=lp["spread"], rot=lp.get("rot", 0.0), thr=thr)
    learn.apply(res, state)          # 3.2: תיקון זמני ההגעה לפי מה שנלמד מאירועים קודמים
    if AGE_AWARE_STAGE:
        timing.apply_age(res, d["age"])   # 4.0: השלב לפי הזמן שנשאר מעכשיו (המכ"ם מגיע באיחור של 7-15 דק')
    alerts.apply_sources(res, d["fc"], d["gauge"], d["time"], RADAR_INFO.get("cmp"), state)
    alerts.indication_candidate(res)      # 2.12: מערכת בציון 2 מועמדת לזיהוי מוקדם
    stability.track(state, res, d["time"])   # 3.5: מהירות חריגה, וזמן הגעה שקופץ בין פריימים
    res["conf"] = confidence.assess(res, d["age"], RADAR_INFO.get("src") or "rainviewer")   # 4.0: ביטחון בזמן
    res["close_ok"] = alerts.close_two_frames(state, (res.get("diag") or {}).get("max_dbz_4km"), d["iso"])   # 5.0
    if not dry_run:
        sources.track(state, RADAR_INFO.get("cmp"), RADAR_INFO.get("src"))
        wave.track(state, d["time"], RADAR_INFO.get("src"), learn.point_wet(d["fields"][-1]),
                   (res.get("diag") or {}).get("max_dbz_4km"))
    return res


def learned_view(state, res, d):
    """5.1: מה שנלמד מכל האירועים, ליד הערכים הרגילים. משנה את התוצאה רק מה שאושר ועבר את המבחן (brain.apply)"""
    if RADAR_INFO.get("src") != "ims":
        return
    row = brain.seen(res, (d["fsum"] or {}).get("prob"))
    res["brain"] = brain.predict(memory.model(state), row, messages.shown_now(res), memory.stable_threshold(state))
    brain.apply(res, state, res["brain"], d["age"])


def decide(state, res, d, now):
    """האם לשלוח התראה על הפריים הזה: (שולחים?, סיבה)"""
    stage, diag = res["stage"], res.get("diag") or {}
    near = {"d10": diag.get("max_dbz_10km"), "up": diag.get("upwind20_km"), "p": (res.get("nowcast") or {}).get("p")}
    go, why = alerts.send_decision(state, stage, now, d["iso"], res.get("peak_dbz"), diag.get("max_dbz_4km"), near=near)
    if go and why == "escalation" and alerts.age_only_repeat(res, state, d["iso"]):
        # 4.0.2: השלב עלה רק כי הפריים התיישן, והפריים הזה כבר נבדק בריצה קודמת: בלי מידע חדש אין החמרה.
        # ב-7.12 11:15 נשלחה "מיידית" על פריים 11:05 שב-11:12 היה "מוקדמת"
        go, why = False, "same_frame"
    if not go and live.resume(state, now, why) and (RESUME_NEARBY or not res.get("nearby")):
        go, why = True, "resumed"     # 3.2: הגשם חזר אחרי "כבר לא צפוי". 3.4: לא על "גשם באזור"
    if go and alerts.no_chance(stage, near):
        go, why = False, "no_chance"     # 5.5: גם לא כשהגשם "חזר" (resumed)
    if go and live.stalled_hold(state, res):
        go, why = False, "stalled"       # 5.0: כבר נאמר שהגשם נתקע קרוב. מודיעים שוב רק כשהוא באמת מגיע
    if go and stage == "now":
        go, why = alerts.same_wave(state, why, res.get("peak_dbz")) or (go, why)   # 5.0: פעם אחת לכל גל
    if go and stage != "now" and d["age"] > STALE_ALERT_MIN:
        go, why = False, "stale_frame"   # 3.4: 11:07 (3.12) נשלח "גשם באזור" על פריים מ-10:50
    if go and backup_unconfirmed(res, RADAR_INFO.get("src"), state, d["iso"]):
        go, why = False, "backup_unconfirmed"
    return go, why


def decide_and_send(state, res, d, now, dry_run):
    """מחזיר {"sent", "delivery", "hold", "why", "png"}"""
    act = {"sent": False, "delivery": None, "hold": None, "why": None, "png": None}
    if res["stage"] is None:
        act["hold"] = "no_rain"
        return act
    if not alerts.qualifies(res):
        act["hold"] = "low_score"
        return act
    go, why = decide(state, res, d, now)
    msg = messages.build_message(res, d["time"], now, d["gauge"], why)
    if dry_run:
        print(msg)
        print(f"[dry-run] לפי המצב השמור ההתראה {'הייתה נשלחת' if go else 'לא הייתה נשלחת'} ({why})")
        act["hold"] = "dry_run"
    elif not go:
        act["hold"] = why
    else:
        act["png"] = render_png(d["fields"][-1], res, d["time"])
        act["delivery"] = telegram.deliver(act["png"], msg)
        act["sent"] = act["delivery"] != "fail"
        act["why"], act["hold"] = (why, None) if act["sent"] else (None, "send_failed")
        res["sent_why"] = act["why"]
    return act


def learn_from_frame(state, res, d, now, sent):
    """למידה (3.2): מה קרה בפועל מול מה שנחזה"""
    raw, radar_time = d["fields"][-1], d["time"]
    alert_times = [storage.parse_ts(a.get("t")) for a in state.get("alerts", [])]
    if sent and res["stage"] != "now":       # 1.12: "יורד גשם עכשיו" אינה התראה מראש
        alert_times.append(now)
    event = learn.observe(state, raw, radar_time, alert_times)
    learn.record(state, res, radar_time, sent)
    # 3.2: למידה מכל פריים - גם מגשם חלש ורחוק (בודק את התנועה של לפני 30 דקות מול עכשיו)
    sample = learn.verify_step(state, raw, radar_time, res.get("motion"))
    return {"learn": event, "verify": sample,
            "thr": thresholds.step(state, res, radar_time, learn.point_wet(raw))}   # 3.3: הספים לומדים


def extra_messages(state, res, d, now, sent, out):
    """הודעות נוספות (3.1): הגשם נגמר, זיהוי מוקדם, צפוי גשם בשעות הקרובות"""
    if sent:
        return
    if alerts.rain_end_decision(state, res, now):
        end_msg = "\n".join([messages.rain_end_message(d["fsum"])] + learn.summary_lines(state)
                            + (memory.safe(memory.lesson_lines, state, now) or []))
        delivered = out.text("rain_end", end_msg) in DELIVERED
        alerts.mark_rain_end(state, now, delivered)
        if delivered:
            learn.mark_reported(state)
            memory.safe(memory.mark_told, state, now)
    elif alerts.watch_decision(state, res, now):
        if out.text("watch", messages.watch_message(res, d["time"], now)) in DELIVERED:
            state["last_watch"] = now.isoformat(timespec="seconds")
    elif alerts.headsup_decision(state, d["fsum"], now, res):
        if out.text("headsup", messages.headsup_message(d["fsum"])) in DELIVERED:
            state["last_headsup"] = now.isoformat(timespec="seconds")


def save_pictures(res, d, act, png, save_frames, dry_run):
    """תמונות ונתונים לבדיקה: של כל התראה, ושל חשד לפספוס"""
    raw, sent = d["fields"][-1], act["sent"]
    suspicious = (not sent) and res["diag"]["raw20_10km"] >= SUSPICIOUS_MIN_CELLS
    meta = {"radar": d["iso"], "stage": res["stage"], "src": res["src"], "sent": sent, "v": VERSION}
    if png:
        with open(png, "wb") as f:
            f.write(render_png(raw, res, d["time"]))
    if save_frames:
        storage.save_snapshot(save_frames, d["fields"], d["times"], meta)
    if not dry_run and (sent or suspicious):
        os.makedirs(OUT_DIR, exist_ok=True)
        base = f"{'alert' if sent else 'suspicious'}_{d['time']:%Y%m%d_%H%M}"
        with open(os.path.join(OUT_DIR, base + ".png"), "wb") as f:
            f.write(act["png"] or render_png(raw, res, d["time"]))
        path = os.path.join(OUT_DIR, base + ".npz")
        storage.save_snapshot(path, d["fields"], d["times"], meta)
        mirror.safe("frames", base, d["time"], path)


def summary_row(state, res, d, now, act, live_act, learned, fb, out):
    """שורת ה-JSON של הריצה (הלוג, history.jsonl, והמדד הרשמי)"""
    m, fsum, gauge = res["motion"], d["fsum"], d["gauge"]
    summary = {"v": VERSION, "t": now.isoformat(timespec="seconds"), "radar": d["iso"],
               "rain_cells": res["rain_cells"], "stage": res["stage"], "src": res["src"], "eta": res["eta"],
               "score": res["score"],
               "speed": round(m["speed"], 1) if m else None,
               "heading": round(math.degrees(math.atan2(m["vx"], m["vy"])) % 360) if m else None,
               **res["diag"], "cell": res["cell_dbg"], "sent": act["sent"], "hold": act["hold"],
               "sent_why": act["why"],
               "trend": res.get("trend"), "boost": res.get("boost"), "fc_agree": res.get("forecast_agree"),
               "fc_prob": (fsum or {}).get("prob"), "ims_mm": (gauge or {}).get("mm"),
               "frames": len(d["frames"]),
               # 3.2: חיזוי לנקודה - סיכוי, טווח זמן ההתחלה, ומספר האזורים עם תנועה מקומית
               "nc": ({k: res["nowcast"][k] for k in ("p", "eta", "eta_mid", "dur", "blocks")}
                      if res.get("nowcast") else None),
               "watch": ({"eta": res["watch"]["eta"], "score": res["watch"]["score"],
                          "fc": res["watch"].get("forecast_agree"), "ok": alerts.watch_ok(res)}
                         if res.get("watch") else None)}
    if RADAR_INFO.get("src") and RADAR_INFO["src"] != "rainviewer":
        summary["radar_src"] = RADAR_INFO["src"]
    if d.get("gauges"):
        summary["gauges"] = {k: [v["t"][11:16], v["mm"], v["mm_h"], v["wet"]] for k, v in d["gauges"].items()}
    if RADAR_INFO.get("cmp"):
        summary["ims_cmp"] = RADAR_INFO["cmp"]
    if live_act:
        summary["live"] = live_act
    if learned.get("learn"):
        summary["learn"] = learned["learn"]
    if learned.get("verify"):
        summary["verify"] = learned["verify"]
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
    if learned.get("thr"):
        summary["thr"] = learned["thr"]
    if learned.get("shadow"):
        summary["shadow"] = learned["shadow"]
    if res.get("brain"):
        summary["brain"] = res["brain"]        # 5.1: מה שנלמד מול מה שנאמר, לפריים הזה
    if fb:
        summary["user"] = fb
    if res.get("learn_scale") not in (None, 1.0):
        summary["scale"] = res["learn_scale"]
    if out.sent:
        summary["extra"] = out.sent
    if act["delivery"] and act["delivery"] != "ok":
        summary["delivery"] = act["delivery"]
    return summary


def publish(state, res, d, now, act, summary):
    """שומר את המצב, הלוג, ומה שהאתר מציג"""
    radar_time, radar_iso = d["time"], d["iso"]
    try:      # 5.3: תמונות המכ"ם לאתר. רק של השירות המטאורולוגי, גם כשהניתוח נעשה על הגיבוי (5.4)
        state["_frames_pub"] = None
        radar_pics.update(ims_radar.ORIGINALS)
        state["_frames_pub"] = radar_pics.publish(now)
    except (OSError, ValueError) as e:
        print(f"תמונות המכ\"ם לאתר לא נשמרו: {type(e).__name__}")
    virtual = act["hold"] if act["hold"] in ("user_rain", "same_wave") else False
    if virtual == "same_wave":
        state.pop("live", None)     # הגשם שהתרענו עליו הגיע, גם אם לא נשלחה עליו הודעה נוספת
    alerts.update_state(state, res, now, radar_time, act["sent"], act["delivery"], virtual=virtual)
    if res["stage"] == "now" and (act["sent"] or virtual == "user_rain"):
        wave.said_now(state, now, radar_time)
    alerts.remember_rv(state, RADAR_INFO.get("cmp"))
    if storm_weather(res):
        state["storm_seen"] = now.isoformat(timespec="seconds")
    state["last_radar"] = radar_iso
    state["last_radar_src"] = RADAR_INFO.get("src")
    state["last_near"] = {"km": res["diag"].get("nearest_km"), "raw_km": res["diag"].get("nearest15_km"),
                          "t": radar_iso}   # לדיווחי משפחה (3.4: גם המרחק בשדה הגולמי)
    storage.append_history(summary)
    rows = season.read_rows(now, state)
    season.update(state, now, rows)       # 5.0: הסטטיסטיקה של האתר, מהמדד הרשמי
    for what, kind in memory.safe(memory.update, state, now, rows) or []:       # 5.1: זיכרון האירועים
        telegram.send_telegram(messages.learned_message(what, kind))
    save(state)
    status = storage.write_status(res, summary, state, radar_time, now,
                                  sources_status(True, d["age"], d["fsum"], d["gauge"], d.get("gauges")), alerts.qualifies(res))
    push.safe("step", status, state.get("last_now_alert"), now)      # 5.8: הטלפונים שנרשמו באתר
    to_private(state, status, now)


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
    if not a.dry_run:
        mirror.start()          # 5.2: האתר הפרטי. בלי הסוד FIREBASE_KEY לא קורה כלום
        push.start()            # 5.8: התראות לטלפונים, מאותו מסד
    try:
        if a.test_telegram:
            sys.exit(test_telegram())
        if a.storm > 0 and not a.dry_run:
            sys.exit(storm_loop(a.storm))
        sys.exit(run(a.dry_run, a.png, a.save_frames))
    finally:
        push.safe("flush")
        mirror.safe("flush")
