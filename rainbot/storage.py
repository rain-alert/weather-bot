"""קבצים: מצב, לוג, status.json לדשבורד, ושמירת נתוני מכ"ם להרצה חוזרת (3.1)"""
import json
import math
import os
from datetime import datetime, timedelta

import numpy as np

from . import config


def atomic_write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def load_state():
    try:
        with open(config.STATE_FILE) as f:
            st = json.load(f)
            return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


TG_KEEP = 300   # 4.1: כמה הודעות טלגרם נשמרות לאתר (מראה + היסטוריה)


def merge_tg_log(state):
    """4.1: מעביר את ההודעות שנשלחו בריצה הזו (telegram.LOG) למצב השמור"""
    from . import telegram
    new = telegram.drain()
    if new:
        state["tg_log"] = (state.get("tg_log", []) + new)[-TG_KEEP:]


def save_state(state):
    merge_tg_log(state)
    atomic_write(config.STATE_FILE, json.dumps(state, ensure_ascii=False))


def append_history(entry):
    os.makedirs(config.STATE_DIR, exist_ok=True)
    try:
        with open(config.HISTORY_FILE) as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    lines.append(json.dumps(entry, ensure_ascii=False))
    atomic_write(config.HISTORY_FILE, "\n".join(lines[-config.HISTORY_MAX_LINES:]) + "\n")


def parse_ts(s):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def read_trend(n=24):
    trend = []
    try:
        with open(config.HISTORY_FILE) as f:
            for line in f.read().splitlines()[-n:]:
                h = json.loads(line)
                trend.append({"t": h["t"], "n15": h.get("nearest15_km"), "m10": h.get("max_dbz_10km")})
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return trend


def watch_ok(res):
    from .alerts import watch_ok as _ok   # ייבוא מאוחר: alerts מייבא את storage
    return _ok(res)


def write_status(res, summary, state, radar_time, now, sources=None, active=False):
    """status.json: מה שהדשבורד מציג. השדות של 3.0 נשמרים בדיוק; שדות 3.1 כולם אופציונליים:
    sources, intensity_trend, forecast_agree, boost, radar_down_since, rain_ended_at.
    res=None כשאין מכ"ם (הריצה נכשלה)"""
    mu = res.get("motion_used") if res else None
    on = bool(res) and active
    status = {"updated": now.isoformat(timespec="seconds"),
              "radar": radar_time.isoformat(timespec="seconds") if radar_time else None,
              "version": config.VERSION,
              "stage": res["stage"] if on else None, "src": res["src"] if on else None,
              "eta": res["eta"] if on else None, "score": res["score"] if on else None,
              "peak_dbz": res.get("peak_dbz") if on else None,
              "front_km": res.get("front_km") if on else None,
              "speed": round(mu["speed"]) if (on and mu) else None,
              "heading": round(math.degrees(math.atan2(mu["vx"], mu["vy"])) % 360) if (on and mu) else None,
              "nearest15_km": summary.get("nearest15_km"), "max_dbz_10km": summary.get("max_dbz_10km"),
              "alerts": state.get("alerts", []), "trend": read_trend(),
              # 3.1
              "sources": sources or {},
              "intensity_trend": res.get("trend") if on else None,
              "forecast_agree": res.get("forecast_agree") if on else None,
              "boost": res.get("boost") if on else None,
              "radar_down_since": state.get("radar_fail_since"),
              "rain_ended_at": None,
              # 3.2: מערכת שבמעקב (45-90 דקות), רק כשאין התראה פעילה ועומדת בכל התנאים
              "watch": None,
              # 3.2: חיזוי לנקודה {"p", "eta", "dur"} או null
              "nowcast": ({k: res["nowcast"][k] for k in ("p", "eta", "dur")}
                          if (res and res.get("nowcast")) else None)}
    if res and not on and res.get("watch") and watch_ok(res):
        w = res["watch"]
        status["watch"] = {"eta": w["eta"], "peak_dbz": w["peak_dbz"], "front_km": round(w["front_km"], 1)}
    # 3.2: הלמידה. 5.0: באתר רק מה שמוצג; הגיבוי המלא בקובץ נפרד (learning.json), כי הוא היה 85 מ-92 KB
    from . import learn, season, view
    status["learning"] = learn.light(state)
    status["season"] = season.public(state)
    status["ims_down_since"] = state.get("ims_fail_since") if state.get("ims_down_notified") else None
    from . import family            # 30.11: מספר הלחיצות ושעת האחרונה, בלי שמות או קודים
    status["family"] = family.public(state)
    ended, last = parse_ts(state.get("rain_ended_at")), parse_ts(state.get("last_alert"))
    if ended and (last is None or ended > last):
        status["rain_ended_at"] = state["rain_ended_at"]
    status.update(_v4_fields(res, state, radar_time, now, on))
    status.update(view.facts(res, on), now=view.build(state, res, status, now))
    # 4.1: מראה של הטלגרם לאתר. status.json מחזיק רק את האחרונות, messages.json את כל ההיסטוריה
    merge_tg_log(state)
    log = state.get("tg_log", [])
    status["messages"] = log[-5:]
    status["messages_n"] = len(log)
    atomic_write(os.path.join(config.STATUS_DIR, "status.json"), json.dumps(status, ensure_ascii=False))
    atomic_write(os.path.join(config.STATUS_DIR, "messages.json"),
                 json.dumps({"updated": status["updated"], "messages": log}, ensure_ascii=False))
    full = learn.public(state)
    if full:
        atomic_write(os.path.join(config.STATUS_DIR, "learning.json"),
                     json.dumps({"updated": status["updated"], "learning": full, "season": state.get("season"),
                                 "mem": state.get("mem")}, ensure_ascii=False))
    from . import memory      # 5.1: "מה למדתי" באתר
    atomic_write(os.path.join(config.STATUS_DIR, "memory.json"), json.dumps(memory.public(state, now), ensure_ascii=False))
    return status


def _v4_fields(res, state, radar_time, now, on):
    """4.0: מה שהאתר צריך כדי להציג בדיוק את מה שבטלגרם - זמן ההגעה בשעון (אחרי גיל המכ"ם, אותו טווח כמו
    בהודעה), ביטחון בזמן, גיל הנתון, תפקיד ואמינות של כל מקור, ודיוק בגלים האחרונים"""
    from . import messages, sources
    out = {"age_min": round((now - radar_time).total_seconds() / 60.0, 1) if radar_time else None,
           "radar_src": (state.get("sources") or {}).get("used"), "arrival": None, "conf": None,
           "src_stats": sources.public(state), "accuracy": None, "frames": state.get("_frames_pub")}
    if on and res.get("stage") in ("early", "imminent") and res.get("eta") and not res.get("nearby"):
        age = out["age_min"] or 0.0
        conf = (res.get("conf") or {}).get("level")
        mid, lo, hi = messages.shown_eta(res, age)
        at = lambda m: (now + timedelta(minutes=m)).isoformat(timespec="minutes")
        out["arrival"] = {"mid": at(mid), "lo": at(lo), "hi": at(hi), "close": bool(messages.close_rain(res))}
        out["conf"] = conf
    elif on and res.get("nearby"):
        out["arrival"] = {"nearby": True}
    try:     # 4.1.1: מה שנאמר בטלגרם בהתראה האחרונה (האתר מציג את זה, לא את הפריים הנוכחי)
        from . import live as _live
        out["told"] = _live.told(state, now)
    except (ImportError, KeyError, TypeError, ValueError):
        out["told"] = None
    ev = ((state.get("learn") or {}).get("events")) or []
    rows = [{"onset": e.get("onset"), "lead": e.get("alert_lead"), "err": e.get("err_med"), "by": e.get("by")}
            for e in ev[-10:] if e.get("onset")]
    if rows:
        leads = [r["lead"] for r in rows if r["lead"] is not None]
        errs = [abs(r["err"]) for r in rows if r["err"] is not None]
        out["accuracy"] = {"events": rows, "warned": len(leads), "n": len(rows),
                           "lead_med": sorted(leads)[len(leads) // 2] if leads else None,
                           "err_med": round(sorted(errs)[len(errs) // 2], 1) if errs else None}
    return out


def write_overlays(fields, times):
    """4.0: שכבות המכ"ם לאתר (radar_0..3.png ליד status.json) - מהמכ"ם שהבוט ניתח, לא מ-RainViewer"""
    from .render import overlay_bounds, overlay_png
    os.makedirs(config.STATUS_DIR, exist_ok=True)
    pub = []
    for k, (f, t) in enumerate(zip(fields, times)):
        name = f"radar_{k}.png"
        tmp = os.path.join(config.STATUS_DIR, name + ".tmp")
        with open(tmp, "wb") as fh:
            fh.write(overlay_png(f))
        os.replace(tmp, os.path.join(config.STATUS_DIR, name))
        pub.append({"t": int(t), "file": name})
    return {"bounds": overlay_bounds(), "list": pub}


def save_snapshot(path, fields, times, meta=None):
    """3.1: שומר את שדות ה-dBZ (קובץ npz קטן) כדי שאפשר יהיה להריץ את הניתוח שוב על אירוע אמיתי:
    python -m rainbot.replay out/frames_*.npz"""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    np.savez_compressed(path, fields=np.stack(fields).astype(np.float16), times=np.array(times, np.int64),
                        meta=json.dumps(meta or {}, ensure_ascii=False))


def load_snapshot(path):
    with np.load(path, allow_pickle=False) as z:
        fields = [f.astype(np.float32) for f in z["fields"]]
        times = [int(t) for t in z["times"]]
        meta = json.loads(str(z["meta"])) if "meta" in z else {}
    return fields, times, meta
