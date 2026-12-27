"""5.0: הסטטיסטיקה של האתר, מהמדד הרשמי (scorecard.py) ולא מספירה נפרדת.

עד 26.12 (כולל) הגלים חושבו מהלוגים ונשמרו ב-rainbot/data/season_seed.json. מאז, בכל ריצה המדד רץ על היומיים האחרונים של
history.jsonl, והתוצאות נצברות ב-state["season"]. אותן הגדרות בדיוק כמו בדוח של בטא 5.

state["season"] = {"cards": [כרטיס לכל גל], "alerts" / "false" / "repeats" / "cancels" / "wrong" / "messages": [שעות]}
"""
import json
from datetime import timedelta

from . import config, scorecard
from .storage import parse_ts

SINCE = "2026-12-26T19:00+02:00"
WINDOW_H = 48
WARMUP_H = 3          # בתחילת החלון עוד לא יודעים מה היה לפניו
PENDING_H = 2.5       # התראה טרייה עוד לא אזעקת שווא
KEEP = 400
LISTS = ("alerts", "false", "repeats", "cancels", "wrong", "messages")


def read_rows(now):
    first = (now - timedelta(hours=WINDOW_H)).isoformat(timespec="seconds")
    rows = []
    try:
        with open(config.HISTORY_FILE) as f:
            for line in f:
                r = json.loads(line)
                if (r.get("t") or "") >= first:
                    rows.append(r)
    except (OSError, ValueError, TypeError):
        pass
    return rows


def update(state, now, rows=None):
    rows = read_rows(now) if rows is None else rows
    sea = state.setdefault("season", {"cards": []})
    if not rows:
        return sea
    start = max(parse_ts(rows[0]["t"]) + timedelta(hours=WARMUP_H), parse_ts(SINCE))
    r = scorecard.score(rows, ((state.get("learn") or {}).get("user")) or [], start)
    msgs = [m for m in scorecard.messages(rows) if m["t"] >= start]
    at = lambda kinds: [m["t"].isoformat(timespec="minutes") for m in msgs if m["k"] in kinds]
    ripe = now - timedelta(hours=PENDING_H)
    new = {"alerts": at(("alert",)), "cancels": at(("cancel",)), "false": [t for t in r["false_list"] if parse_ts(t) <= ripe],
           "repeats": r["repeat_list"], "wrong": r["wrong_list"],
           "messages": [m["t"].isoformat(timespec="minutes") for m in msgs]}
    old = lambda t: parse_ts(t) < start
    sea["cards"] = ([c for c in sea.get("cards") or [] if old(c["t"])] + r["cards"])[-KEEP:]
    for k in LISTS:
        sea[k] = ([t for t in sea.get(k) or [] if old(t)] + new[k])[-4 * KEEP:]
    return sea


def public(state):
    """לאתר: המספרים מאז SINCE, והגלים האחרונים. הגלים שלפני כן ב-rainbot/data/season_seed.json"""
    sea = state.get("season") or {}
    return {"since": SINCE, "cards": (sea.get("cards") or [])[-40:], "waves": len(sea.get("cards") or []),
            **{k: len(sea.get(k) or []) for k in LISTS}}
