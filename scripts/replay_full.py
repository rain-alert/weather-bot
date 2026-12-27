"""5.0: הרצה חוזרת מלאה של הלוגים החיים דרך main.run של עץ קוד מסוים.

    python scripts/replay_full.py <tree> rows.json[.gz] status.json out.json [from] [to] [--messages messages.json]

הניתוח של המכ"ם (שלב, זמן הגעה, ציון, סיכוי) נלקח מהלוג כמו שהיה, וכל מה שאחריו רץ מחדש בקוד של העץ:
ההחלטה אם לשלוח, "יורד גשם", עדכונים, ביטולים, "הגשם נגמר", הלמידה והדיווחים. שום דבר לא נשלח ולא נשמר.
replay_live.py בדק רק עדכונים וביטולים, ולקח את ההתראות מהלוג. כאן גם ההתראות עצמן מחושבות מחדש.

מה משוער: שיא העוצמה לא נרשם בלוג (נלקח מנוסח ההודעה אם נשלחה, אחרת מהעוצמה עד 4 / 10 ק"מ).
שני עצים על אותם לוגים מקבלים בדיוק אותו קלט, ולכן הפרש בין הפלטים הוא הפרש בקוד בלבד.

הפלט: [{"t", "radar", "kind": alert/update/end/..., "why", "stage", "text"}], להשוואה עם scorecard.py ו-diff.
"""
import argparse
import gzip
import json
import math
import re
import sys
import tempfile
from datetime import datetime, timedelta

P = datetime.fromisoformat


def load(path):
    with (gzip.open(path, "rt") if path.endswith(".gz") else open(path)) as f:
        return json.load(f)


def peaks_from_messages(messages):
    """{דקת השליחה: dBZ} לפי "(~6 מ\"מ/שעה)" שבנוסח ההודעה"""
    out = {}
    for m in messages:
        g = re.search(r"\(~(\d+) מ\"מ/שעה\)", m.get("text", ""))
        if g and int(g.group(1)) > 0:
            out[m["t"][:16]] = 10 * math.log10(200 * int(g.group(1)) ** 1.6)
    return out


def result_from_row(r, peaks):
    """שורת לוג -> תוצאת ניתוח כמו זו שיוצאת מ-analyze ואחרי כל התיקונים"""
    stage, eta, score = r["stage"], r.get("eta"), r.get("score") or 0
    passed = stage is not None and r.get("hold") != "low_score"
    diag = {k: r.get(k) for k in ("nearest_km", "nearest15_km", "max_dbz_10km", "max_dbz_4km", "cells_20km",
                                  "raw20_10km", "upwind20_km")}
    diag["max_dbz_10km"], diag["raw20_10km"] = diag["max_dbz_10km"] or 0.0, diag["raw20_10km"] or 0
    motion = None
    if r.get("speed") is not None and r.get("heading") is not None:
        h = math.radians(r["heading"])
        motion = {"vx": r["speed"] * math.sin(h), "vy": r["speed"] * math.cos(h), "speed": r["speed"],
                  "quality": 0.6, "consistent": True, "n": 3}
    house = r.get("max_dbz_4km") or 0.0
    peak = r.get("pk") or peaks.get(r["t"][:16]) or (max(house, 20.0) if stage == "now" else max(diag["max_dbz_10km"], 20.0))
    c = r.get("cell") or {}
    cell = None
    if r.get("src") == "cell":
        cell = {"n": c.get("n") or 3, "popup": c.get("why") == "popup", "speed": c.get("v") or 0}
    w = r.get("watch")
    if w:
        w = {"eta": w["eta"], "eta_mid": sum(w["eta"]) / 2, "score": w["score"], "forecast_agree": w.get("fc"),
             "quality": 0.9 if w.get("ok") else 0.0, "cluster_km2": 1000.0, "trend": None, "checks": {},
             "peak_dbz": 25.0, "front_km": r.get("nearest_km") or 50.0}
    mid = r.get("eta_mid")
    if mid is None and eta:
        mid = sum(eta) / 2
    t0 = P(r["radar"])
    unclear = None
    if r.get("unc"):
        unclear = tuple(_clock(x, t0) for x in r["unc"])
    conf = r.get("conf")
    return {"rain_cells": r.get("rain_cells") or 0, "stage": stage, "src": r.get("src"),
            "eta": tuple(eta) if eta else None, "eta_mid": mid, "score": score,
            "min_score": score if passed else score + 1, "boost": r.get("boost"), "checks": {}, "diag": diag,
            "motion": motion, "motion_used": motion, "nowcast": dict(r["nc"], peak_dbz=None, n=40) if r.get("nc") else None,
            "nearby": bool(r.get("boost") == "nearby" and eta == [0, 60]), "watch": w, "trend": r.get("trend"),
            "peak_dbz": peak if stage else None, "front_km": r.get("nearest_km") or r.get("nearest15_km") or 0.0,
            "cluster_km2": 200.0, "cell": cell, "cell_dbg": r.get("cell"), "cell_draw": [], "unclear": unclear,
            "speed_outlier": r.get("so"), "thr_sig": r.get("sig") or {}, "forecast_agree": r.get("fc_agree"),
            "learn_scale": r.get("scale"), "eta_now": r.get("eta_now"), "stage_frame": r.get("stage_frame"),
            "rv_rejected": r.get("rv_rej"), "nearby_veto": r.get("nv"),
            "conf": {"level": {"h": "high", "m": "medium", "l": "low"}[conf[0]],
                     "why": conf[2:].split(",") if len(conf) > 2 else []} if conf else None}


def _clock(hhmm, near):
    """HH:MM -> זמן מלא, הקרוב ביותר ל-near"""
    h, m = map(int, hhmm.split(":"))
    base = near.replace(hour=h, minute=m, second=0)
    return min((base + timedelta(days=d) for d in (-1, 0, 1)), key=lambda x: abs(x - near))


def own_limits(alerts):
    """הספים של הגרסה שנבדקת, על כל הימים: מה שנעצר בזמנו בציון נמוך עובר אם החיזוי לנקודה מספיק לגרסה הזו"""
    real = alerts.apply_sources

    def apply(res, fc, gauge, radar_time, cmp=None, state=None):
        alerts.nc_steady(state, res, radar_time)
        if res["stage"] in ("early", "imminent") and not alerts.qualifies(res):
            b = real(dict(res, min_score=3, watch=None), None, None, radar_time, None, state)
            if alerts.qualifies(b) and b["boost"] == "nowcast":
                res.update(min_score=b["min_score"], boost="nowcast")
        return res
    return apply


def replay(tree, rows, status, start="", end="9", messages=(), limits=False):
    sys.path.insert(0, tree)
    import os
    # LOG_ROWS: מ-5.4 השורה המלאה מודפסת רק כשמבקשים
    os.environ.update(LOG_ROWS="1", STATE_DIR=tempfile.mkdtemp(), STATUS_DIR=tempfile.mkdtemp(), OUT_DIR=tempfile.mkdtemp(),
                      TELEGRAM_BOT_TOKEN="x", TELEGRAM_CHAT_ID="1", RADAR_PRIMARY="ims")
    import numpy as np
    from rainbot import (alerts, confidence, config, family, feedback, forecast, ims, learn, main, stability, storage,
                         telegram, timing, verify)
    from rainbot.radar import XX, YY
    peaks = peaks_from_messages(messages)
    dist = np.hypot(XX, YY)
    order = np.argsort(dist, axis=None)
    at_home = np.unravel_index(order[0], dist.shape)
    ring = np.unravel_index(next(i for i in order if dist.flat[i] > 2.6), dist.shape)
    cur, out, state = {}, [], {}
    reports = sorted((u for u in (status.get("learning") or {}).get("user", [])
                      if not u.get("undone") and u["t"] >= start), key=lambda u: u["t"])
    todo = list(reports)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cur["now"]

    def get_radar(session, now, *a, **k):
        r = cur["row"]
        main.RADAR_INFO.clear()
        main.RADAR_INFO.update(src=r.get("radar_src") or "rainviewer", cmp=r.get("ims_cmp"))
        if r.get("radar_err"):
            return None, None, r["radar_err"]
        t = int(P(r["radar"]).timestamp())
        raw = np.zeros(XX.shape, np.float32)
        d = (r.get("ims_cmp") or {}).get(main.RADAR_INFO["src"]) or {}
        house = r.get("max_dbz_4km") or 0.0
        raw[at_home if d.get("at") else ring] = max(house, 20.0) if d.get("at") else house
        return [raw] * 4, [{"time": t - 600 * k} for k in (3, 2, 1, 0)], None

    def note(kind, text):
        out.append({"t": cur["row"]["t"], "radar": cur["row"].get("radar"), "kind": kind, "text": text})
        return "ok"

    def deliver(_png, msg):
        telegram.LAST.clear()
        telegram.LAST.update(id=len(out) + 1, kind="photo")
        return note("alert", msg)

    def poll_reports(st, now, alert_times=(), **_k):
        done = []
        while todo and P(todo[0]["t"]) <= now:
            u = todo.pop(0)
            t = P(u["t"])
            if u.get("src") == "family":
                if not u.get("same_as"):
                    done.append(("family", family._submit(st, learn._learn(st), t, list(alert_times))))
                continue
            done.append((u["kind"], learn.user_report(st, u["kind"], t, list(alert_times))))
        return done

    keep = lambda res, *a, **k: res
    main.datetime = Clock
    main.get_radar = get_radar
    main.analyze = lambda *a, **k: result_from_row(cur["row"], peaks)
    main.render_png = lambda *a, **k: b""
    learn.apply = keep
    alerts.apply_sources = own_limits(alerts) if limits else keep
    timing.apply_age = alerts.indication_candidate = keep
    stability.track = lambda *a, **k: None
    confidence.assess = lambda res, *a, **k: res.get("conf")
    forecast.get_forecast = lambda *a, **k: None
    forecast.summary = lambda *a, **k: {"ok": True, "prob": cur["row"].get("fc_prob"), "mm_3h": 0.0, "next_rain": None}
    ims.fetch_gauge = lambda *a, **k: None
    ims.fetch_last_hour = lambda *a, **k: {}
    verify.step = lambda *a, **k: None
    feedback.poll, family.poll = poll_reports, lambda *a, **k: []
    telegram.deliver = deliver
    telegram.send_telegram = lambda msg, reply_to=None: note("text", msg)
    telegram.send_update = lambda _id, msg: note("update", msg)
    storage.load_state = lambda: state
    storage.save_state = storage.append_history = lambda *a, **k: None
    storage.write_status = storage.save_snapshot = lambda *a, **k: None
    storage.write_overlays = lambda *a, **k: {}         # עד 5.2
    if hasattr(main, "radar_pics"):
        main.radar_pics.publish = lambda *a: None       # מ-5.3
    if hasattr(alerts, "run_gap"):
        alerts.run_gap = lambda *a, **k: False      # 19-24.12 נשמרה רק כל ריצה שמינית: הפערים לא אמיתיים
    import builtins
    printed = []
    builtins_print, builtins.print = builtins.print, lambda *a, **k: printed.append(a[0] if a else "")
    try:
        for r in rows:
            if not (start <= r["t"] <= end) or not (r.get("radar") or r.get("radar_err")):
                continue
            if r.get("hold") == "old_frame" and "stage" not in r:
                continue
            cur.update(row=r, now=P(r["t"]))
            n = len(out)
            printed.clear()
            main.run()
            js = next((json.loads(x) for x in reversed(printed) if str(x).startswith('{"v"')), {})
            for m in out[n:]:
                if m["kind"] == "alert":
                    m.update(why=js.get("sent_why"), stage=js.get("stage"))
                elif m["kind"] == "update":
                    m["why"] = js.get("live")
                else:
                    m["why"] = ",".join(js.get("extra") or [])
                m.update({k: r.get(k) for k in ("eta", "eta_mid", "boost", "src", "nc")})
    finally:
        builtins.print = builtins_print
    return {"version": config.VERSION, "messages": out, "learn": {k: (state.get("learn") or {}).get(k) for k in
                                                                 ("events", "cards", "misses", "false_alarms")},
            "waves": state.get("wave_log")}


def main_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("rows")
    ap.add_argument("status")
    ap.add_argument("out")
    ap.add_argument("start", nargs="?", default="")
    ap.add_argument("end", nargs="?", default="9")
    ap.add_argument("--messages")
    ap.add_argument("--limits", action="store_true",
                    help="הספים של הגרסה הזו על כל הימים (בלי זה: כל שורה עוברת או נעצרת כמו בזמנו)")
    a = ap.parse_args()
    msgs = load(a.messages)["messages"] if a.messages else []
    res = replay(a.tree, load(a.rows), load(a.status), a.start, a.end, msgs, a.limits)
    with open(a.out, "w") as f:
        json.dump(res, f, ensure_ascii=False)
    print(res["version"], len(res["messages"]), "הודעות")


if __name__ == "__main__":
    main_cli()
