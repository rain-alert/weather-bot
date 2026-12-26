"""3.2: בדיקה לאחור על אירועי גשם אמיתיים מהארכיון של מכ"ם השירות המטאורולוגי.

    python -m rainbot.backtest --start 2026-11-07T06:00 --end 2026-11-08T16:00 [--out out/backtest.json]

מריץ את הבוט כאילו היה חי, פריים אחרי פריים (כל 10 דקות), כולל ההחלטות על התראות ומערכת
הלמידה, ומדפיס: מתי הגשם באמת התחיל אצלך, כמה זמן מראש הייתה התראה, וכמה החיזוי טעה בכל טווח.
--seed-state state/state.json שומר את מה שנלמד כנקודת התחלה לבוט החי (כיול לפני הסערה).
"""
import argparse
import importlib
import inspect
import json
import os
import statistics
from datetime import datetime, timedelta

import requests

from . import alerts, learn, live, stability, telegram, thresholds
from .analysis import analyze
from .config import TZ
from .ims_radar import HEADERS, IMS_RADAR_BASE, decode_image
from .radar import http_get

PATH = "/sites/default/files/ims_data/map_images/IMSRadar4GIS/IMSRadar4GIS_{:%Y%m%d%H%M}_0.png"


class Frames:
    def __init__(self, session):
        self.session, self.cache = session, {}

    def get(self, t):
        if t not in self.cache:
            try:
                self.cache[t] = decode_image(http_get(self.session, IMS_RADAR_BASE + PATH.format(t), tries=2,
                                                      headers=HEADERS).content)
            except (RuntimeError, OSError, ValueError):
                self.cache[t] = None
        return self.cache[t]


def _opt(name):
    """מודול שקיים רק בגרסאות חדשות (כדי שאותה בדיקה תרוץ גם על הגרסה הקודמת, compare_versions.py)"""
    try:
        return importlib.import_module(f"{__package__}.{name}")
    except ImportError:
        return None


def run(start, end, step=10, state=None, frames=None, log=print, lag=0.0):
    """lag: 4.0 - הדמיית האיחור של מכ"ם השירות. הפריים של זמן t "מגיע" ומנותח ב-t + lag דקות (בבוט החי: 7-10).
    כל ההחלטות (השתקה, שליחה, עדכונים) נעשות בזמן הזה, וזמן השליחה נרשם ב-tn"""
    state = state if state is not None else {}
    rows = []
    t = start
    timing, confidence, wave = _opt("timing"), _opt("confidence"), _opt("wave")
    shadow = _opt("shadow") if os.environ.get("SHADOW") else None
    one_now = hasattr(alerts, "same_wave")       # 5.0: "יורד גשם" פעם אחת לכל גל
    cfg = importlib.import_module(f"{__package__}.config")
    age_aware = getattr(cfg, "AGE_AWARE_STAGE", False)
    near_kw = "near" in inspect.signature(alerts.send_decision).parameters
    with requests.Session() as session:
        frames = frames or Frames(session)
        while t <= end:
            ts = [t - timedelta(minutes=step * k) for k in (3, 2, 1, 0)]
            fields = [frames.get(x) for x in ts]
            if any(f is None for f in fields):
                t += timedelta(minutes=step)
                continue
            now = t + timedelta(minutes=lag)
            times = [int(x.timestamp()) for x in ts]
            res = analyze(fields, times, spread=learn.params(state)["system"]["spread"], thr=thresholds.current(state))
            learn.apply(res, state)
            if timing and age_aware:
                timing.apply_age(res, lag)
            # 4.2: המצב עובר כשהגרסה תומכת ב"חיזוי לנקודה עקבי" (בגרסה הקודמת: כמו קודם)
            alerts.apply_sources(res, None, None, t, **({"state": state} if hasattr(cfg, "NC_STEADY_P") else {}))
            stability.track(state, res, t)
            if confidence:
                res["conf"] = confidence.assess(res, lag, "ims")
            iso, house = t.isoformat(timespec="seconds"), (res.get("diag") or {}).get("max_dbz_4km")
            if one_now:
                res["close_ok"] = alerts.close_two_frames(state, house, iso)
            if wave:
                wave.track(state, t, "ims", learn.point_wet(fields[-1]), house)
            sent, why = False, None
            if alerts.qualifies(res):
                diag = res.get("diag") or {}
                kw = {"near": {"d10": diag.get("max_dbz_10km"), "up": diag.get("upwind20_km"),
                               "p": (res.get("nowcast") or {}).get("p")}} if near_kw else {}
                go, why = alerts.send_decision(state, res["stage"], now, t.isoformat(timespec="seconds"),
                                               res.get("peak_dbz"), diag.get("max_dbz_4km"), **kw)
                if go and one_now:
                    if live.stalled_hold(state, res):
                        go, why = False, "stalled"
                    elif res["stage"] == "now":
                        go, why = alerts.same_wave(state, why, res.get("peak_dbz")) or (go, why)
                if go and res["stage"] != "now" and lag > getattr(cfg, "STALE_ALERT_MIN", 1e9):
                    go, why = False, "stale_frame"
                sent = go
            if sent:
                res["sent_why"] = why
            # 3.5: עדכוני ההתראה (הודעות חדשות) - נספרים בלי לשלוח
            upd = None
            if sent:
                telegram.LAST.clear()
                telegram.LAST.update(id=len(rows) + 1, kind="photo")
                live.remember(state, res, now, t.isoformat(timespec="seconds"), True)
            else:
                upd = live.update(state, res, t, now, t.isoformat(timespec="seconds"), send=lambda *_: "ok")
            if why == "same_wave":
                state.pop("live", None)
            alerts.update_state(state, res, now, t, sent, virtual="same_wave" if why == "same_wave" else False)
            if wave and sent and res["stage"] == "now":
                wave.said_now(state, now, t)
            alert_times = [learn.parse_ts(a["t"]) for a in state.get("alerts", [])]
            ev = learn.observe(state, fields[-1], t, alert_times)
            learn.record(state, res, t, sent)
            learn.verify_step(state, fields[-1], t, res.get("motion"))
            thr_ch = thresholds.step(state, res, t, learn.point_wet(fields[-1]))
            nc = res.get("nowcast") or {}
            sh = None
            if shadow:      # 5.0: תמונות הביניים (כל 5 דקות) רק למנוע הצל
                mid = [t - timedelta(minutes=step * k - 5) for k in (3, 2, 1)]
                five = {int(x.timestamp()): frames.get(x) for x in mid} | dict(zip(times, fields))
                sh = shadow.step(state, res, {k: v for k, v in five.items() if v is not None}, t, now, lag)
            row = {"t": t.strftime("%m-%d %H:%M"), "tn": now.strftime("%m-%d %H:%M"), "stage": res["stage"],
                   "src": res["src"], "eta": res["eta"], "mid": res.get("eta_mid"),
                   "p": nc.get("p"), "at": learn.point_wet(fields[-1]), "sent": why if sent else None,
                   "near": (res.get("diag") or {}).get("nearest_km"), "d10": (res.get("diag") or {}).get("max_dbz_10km"),
                   "score": res.get("score"), "spd": round((res.get("motion") or {}).get("speed") or 0, 1),
                   "nh": bool(res.get("nearby")), "bn": bool(res.get("by_nowcast")), "boost": res.get("boost"),
                   "upd": upd if upd not in ("pending", "wait") else None,
                   "hp": round(float(fields[-1][learn.POINT].max()), 1),
                   "h4": (res.get("diag") or {}).get("max_dbz_4km"), "pk": res.get("peak_dbz"),
                   "conf": (res.get("conf") or {}).get("level")}
            rows.append(row)
            if thr_ch:
                row["thr"] = thr_ch
            if sh:
                row["sh"] = sh
            if sent or ev or thr_ch or row["upd"]:
                log(json.dumps({**row, "event": ev}, ensure_ascii=False))
            t += timedelta(minutes=step)
    return state, rows


def report(state):
    lr = state.get("learn") or {}
    ss = lr.get("samples", [])
    out = {"events": lr.get("events", []), "params": learn.params(state),
           "false_alarms": lr.get("false_alarms", 0), "misses": lr.get("misses", 0), "by_lead": {},
           "thresholds": thresholds.public(state), "cards": lr.get("cards", [])}
    for lo, hi in ((0, 15), (15, 30), (30, 45), (45, 60), (60, 120)):
        e = [s["err"] for s in ss if lo <= s["obs"] < hi]
        if e:
            out["by_lead"][f"{lo}-{hi}"] = {"n": len(e), "median_err": round(statistics.median(e), 1),
                                            "median_abs_err": round(statistics.median(abs(x) for x in e), 1),
                                            "inside": round(sum(s["inside"] for s in ss if lo <= s["obs"] < hi)
                                                            / len(e), 2)}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="בדיקה לאחור על הארכיון של מכ\"ם השירות המטאורולוגי")
    ap.add_argument("--start", required=True, help="זמן מקומי, למשל 2026-11-07T06:00")
    ap.add_argument("--end", required=True)
    ap.add_argument("--out", help="קובץ JSON לדוח")
    ap.add_argument("--seed-state", help="שמירת מה שנלמד לקובץ מצב (נקודת התחלה לבוט החי)")
    a = ap.parse_args(argv)
    start = datetime.fromisoformat(a.start).replace(tzinfo=TZ)
    end = datetime.fromisoformat(a.end).replace(tzinfo=TZ)
    state, rows = run(start, end)
    rep = report(state)
    rep["frames"] = len(rows)
    rep["alerts"] = sum(1 for r in rows if r.get("sent"))
    rep["updates"] = sum(1 for r in rows if r.get("upd"))      # 3.5: הודעות עדכון (בתשובה להתראה)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w") as f:
            json.dump({"report": rep, "rows": rows}, f, ensure_ascii=False)
    if a.seed_state:
        seed = {"learn": {k: state["learn"].get(k) for k in ("params", "samples", "events")}}
        seed["learn"]["seeded_from"] = f"{a.start}..{a.end}"
        os.makedirs(os.path.dirname(a.seed_state) or ".", exist_ok=True)
        with open(a.seed_state, "w") as f:
            json.dump(seed, f, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
