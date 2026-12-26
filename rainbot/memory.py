"""5.1: זיכרון האירועים. כל גל, פספוס והתראת שווא נשמר לתמיד, עם מה שהבוט ראה, אמר, ולמה זה קרה.

עד 5.0 התיקון לזמן ההגעה נשען על 60 התמונות האחרונות, שהיו כולן מיומיים. עכשיו:
  docs/memory_seed.json       האירועים מ-29.11 עד 26.12 (מהלוגים, scripts/memory_seed.py)
  rainbot/data/examples.json  מה שנלמד מהם
  state["mem"]                מה שקרה מאז, עד EVENTS_KEEP אירועים

בכל ריצה היומיים האחרונים של history.jsonl נבדקים מחדש, כך שדיווח שהגיע באיחור או בוטל מתקן גם את הזיכרון.

state["mem"] = {"events": [כרטיס], "groups": [{"t", "wave", "ex": דוגמאות, "x": תוצאות המבחן}], "model", "exam", "on",
                "back", "told"}
כרטיס = {"t", "k": wave/false, "by", "lead", "err1", "err2", "n", "c": הסיבה, "snap": {דקות לפני: [ק"מ, סיכוי, דקות]}, "g": מד גשם}
"""
import json
import os
from datetime import datetime, timedelta

from . import autopsy, brain, scorecard, thresholds
from .config import EVENTS_KEEP, EXAMPLES_PER_GROUP
from .season import PENDING_H, SINCE, WARMUP_H
from .storage import parse_ts

HERE = os.path.dirname(os.path.abspath(__file__))
SEED_EXAMPLES = os.path.join(HERE, "data", "examples.json")
SEED_EVENTS = os.path.join(HERE, "..", "docs", "memory_seed.json")
AHEAD_MIN = 120              # כמה דקות קדימה בודקים אם ירד
SNAPS = (90, 60, 45, 30, 15)
DRY_H = 3                    # שלוש שעות בלי גשם = קבוצה אחת
_seed = {}


def _load(path, key):
    if path not in _seed:
        try:
            with open(path) as f:
                _seed[path] = json.load(f)[key]
        except (OSError, ValueError, KeyError):
            _seed[path] = []
    return _seed[path]


def _iso(t):
    return t.isoformat(timespec="minutes")


def _usable(rows):
    """שורה אחת לכל תמונה של מכ"ם השירות, עם "_t" = זמן התמונה"""
    out = {}
    for r in rows:
        if r.get("radar") and r.get("radar_src") == "ims" and "stage" in r and r["radar"] not in out:
            out[r["radar"]] = dict(r, _t=parse_ts(r["radar"]))
    return sorted(out.values(), key=lambda r: r["_t"])


def _thin(items):
    if len(items) <= EXAMPLES_PER_GROUP:
        return items
    step = (len(items) - 1) / (EXAMPLES_PER_GROUP - 1)
    return [items[round(k * step)] for k in range(EXAMPLES_PER_GROUP)]


def _example(r, dt):
    raw = (r.get("brain") or {}).get("raw", brain.raw_eta(r))
    return [None if dt is None else round(dt), None if raw is None else round(raw, 1),
            [round(v, 2) for v in brain.features(r)]]


def _groups(fr, ser, onsets, start, end):
    """הדוגמאות והמבחן, לפי קבוצות: כל גל, וכל 3 שעות שבהן לא ירד. תמונה שעוד לא ידוע מה קרה אחריה מחכה"""
    wet = [ft for ft, w in ser.items() if w]
    got = {}
    for r in fr:
        t = r["_t"]
        ts = t.timestamp()
        if not brain.in_range(r) or any(ts - 1800 <= ft <= ts for ft in wet):
            continue
        nxt = next((o for o in onsets if o > t), None)
        dt = (nxt - t).total_seconds() / 60 if nxt else None
        if dt is not None and dt <= AHEAD_MIN:
            key, onset = nxt, nxt
        else:
            if sum(ts <= ft <= ts + AHEAD_MIN * 60 for ft in ser) < 6 or t + timedelta(minutes=AHEAD_MIN) > end:
                continue
            key, onset, dt = datetime.fromtimestamp(ts // (DRY_H * 3600) * DRY_H * 3600, t.tzinfo), None, None
        got.setdefault((key, onset), []).append((r, dt))
    out = []
    for (key, onset), items in sorted(got.items(), key=lambda x: (x[0][0], x[0][1] is None)):
        if key < start:
            continue
        g = {"t": _iso(key), "wave": onset is not None, "ex": [_example(r, dt) for r, dt in _thin(items)]}
        x = brain.losses([r for r, _ in items if r.get("brain")], onset)
        if x:
            g["x"] = x
        out.append(g)
    return out


def _snap(before, t):
    out = {}
    for m in SNAPS:
        near = min(before, key=lambda r: abs((t - r["_t"]).total_seconds() / 60 - m), default=None)
        if near is not None and abs((t - near["_t"]).total_seconds() / 60 - m) <= 8:
            raw = brain.raw_eta(near)
            out[str(m)] = [near.get("nearest15_km"), (near.get("nc") or {}).get("p"), None if raw is None else round(raw)]
    return out


def _gauge(rows, t):
    """כמה מ"מ מדדו מדי הגשם הקרובים סביב התחלת הגשם. עדות בלבד: הם 6 ק"מ ויותר מהגבעה"""
    best = {}
    for r in rows:
        for name, g in (r.get("gauges") or {}).items():
            for hhmm, mm in {g[0]: g[1], **(g[3] if len(g) > 3 else {})}.items():
                at = r["_at"].replace(hour=int(hhmm[:2]), minute=int(hhmm[3:]), second=0)
                at -= timedelta(days=1) if at > r["_at"] else timedelta(0)
                if timedelta(minutes=-10) <= at - t <= timedelta(minutes=40):
                    best[name] = max(best.get(name, 0.0), mm)
    return best


def _events(rows, fr, score, start, now):
    out = []
    timed = [dict(r, _at=parse_ts(r["t"])) for r in rows if r.get("gauges")]
    for c in score["cards"]:
        t = parse_ts(c["t"])
        before = [r for r in fr if timedelta(0) < t - r["_t"] <= timedelta(minutes=95)]
        e = {"t": c["t"], "k": "wave", **{k: c[k] for k in ("by", "lead", "err1", "err2", "n")},
             "c": autopsy.wave_cause(before, dict(c, _t=t)), "snap": _snap(before, t)}
        if e["c"] == "unsent":
            held = [r["hold"] for r in before if r.get("hold") and r.get("stage")]
            if held:
                e["hold"] = max(set(held), key=held.count)
        g = _gauge(timed, t)
        if g:
            e["g"] = g
        out.append(e)
    last = None
    for s in score["false_list"]:
        t = parse_ts(s)
        if now - t < timedelta(hours=PENDING_H) or (last and t - last < timedelta(minutes=90)):
            continue             # התראה טרייה, או עוד הודעה על אותו גשם שלא הגיע
        last = t
        after = [r for r in fr if timedelta(minutes=-15) <= r["_t"] - t <= timedelta(minutes=AHEAD_MIN)]
        out.append({"t": s, "k": "false", "c": autopsy.false_cause(after), "snap": _snap([r for r in after if r["_t"] <= t], t)})
    return sorted(out, key=lambda e: e["t"])


def _threshold_exam(rows, events, groups):
    """הסף היציב מול הסף הנלמד: האם הוא היה עוצר התראת "גשם באזור", ומה זה היה עולה (פספוס = 2, שווא = 1)"""
    sent = [(parse_ts(r["t"]), r) for r in rows if r.get("sent") and r.get("boost") == "nearby" and r.get("brain")]
    for e in events:
        t = parse_ts(e["t"])
        lo, hi = (t - timedelta(minutes=90), t) if e["k"] == "wave" else (t - timedelta(minutes=1), t + timedelta(minutes=1))
        mine = [r for a, r in sent if lo <= a <= hi]
        if not mine:
            continue
        stop = all((r.get("sig") or {}).get("nearby_dbz") is not None and r["brain"].get("thr") is not None
                   and r["sig"]["nearby_dbz"] < r["brain"]["thr"] for r in mine)
        cost = [0, 2 if stop else 0] if e["k"] == "wave" else [1, 0 if stop else 1]
        g = next((g for g in groups if g["t"] == e["t"] and g["wave"] == (e["k"] == "wave")), None)
        if g is None:
            g = {"t": e["t"], "wave": e["k"] == "wave", "ex": []}
            groups.append(g)
        g.setdefault("x", {})["thr"] = cost


def build(rows, reports, now, start):
    """(אירועים, קבוצות) מהשורות, מ-start והלאה"""
    score = scorecard.score(rows, reports, start)
    ser, fr = scorecard.series(rows), _usable(rows)
    rain, dry = scorecard.reports_of(reports)
    onsets = [o["t"] for o in scorecard.onsets(ser, rain, dry, now.tzinfo)]
    events = _events(rows, fr, score, start, now)
    groups = _groups(fr, ser, onsets, start, now)
    _threshold_exam(rows, events, groups)
    return events, sorted(groups, key=lambda g: g["t"])


def update(state, now, rows):
    """אחרי כל ריצה: בודק מחדש את היומיים האחרונים, לומד אם משהו השתנה, ומריץ את המבחן. מחזיר [(מה קרה, דבר)]"""
    mem = state.setdefault("mem", {})
    if rows:
        start = max(parse_ts(rows[0]["t"]) + timedelta(hours=WARMUP_H), parse_ts(SINCE))
        events, groups = build(rows, ((state.get("learn") or {}).get("user")) or [], now, start)
        old = lambda x: parse_ts(x["t"]) < start
        mem["events"] = ([e for e in mem.get("events") or [] if old(e)] + events)[-EVENTS_KEEP:]
        mem["groups"] = ([g for g in mem.get("groups") or [] if old(g)] + groups)[-2 * EVENTS_KEEP:]
    seen = [g for g in mem.get("groups") or [] if g["ex"]]
    key = [len(seen), sum(len(g["ex"]) for g in seen), seen[-1]["t"] if seen else None]
    if not mem.get("model") or mem["model"].get("key") != key:
        model = brain.fit(_load(SEED_EXAMPLES, "groups") + [g["ex"] for g in seen])
        if model:
            mem["model"] = dict(model, key=key, t=_iso(now))
    return brain.supervise(mem, mem.get("groups") or [], _iso(now))


def model(state):
    """המודל האחרון, או (בריצה הראשונה) מה שנלמד מהגלים שהיו לפני 5.1"""
    mem = state.setdefault("mem", {})
    if not mem.get("model"):
        m = brain.fit(_load(SEED_EXAMPLES, "groups"))
        if m:
            mem["model"] = m
    return mem.get("model")


def stable_threshold(state):
    return ((state.get("shadow") or {}).get("thr") or {}).get("nearby_dbz", thresholds.DEFAULTS["nearby_dbz"])


def _fresh(mem, now):
    told = max(mem.get("told") or "", _iso(now - timedelta(hours=12)))
    return [dict(e, _t=parse_ts(e["t"])) for e in mem.get("events") or [] if e["t"] > told]


def lesson_lines(state, now):
    mem = state.get("mem") or {}
    return autopsy.lesson_lines(_load(SEED_EVENTS, "events") + (mem.get("events") or []), _fresh(mem, now))


def mark_told(state, now):
    fresh = _fresh(state.get("mem") or {}, now)
    if fresh:
        state["mem"]["told"] = fresh[-1]["t"]


def public(state, now):
    """memory.json לאתר: האירועים מאז SINCE, התוצאות של המבחן, וכמה נלמד"""
    mem = state.get("mem") or {}
    m = mem.get("model") or {}
    return {"updated": _iso(now), "events": mem.get("events") or [], "exam": mem.get("exam") or {},
            "on": mem.get("on") or {}, "back": mem.get("back") or {}, "learned": {"groups": m.get("n"), "waves": m.get("waves")}}


def safe(fn, *a, **k):
    """הלמידה לא יכולה להפיל את הבוט או לעכב התראה"""
    try:
        return fn(*a, **k)
    except Exception as e:  # noqa: BLE001
        print(f"זיכרון האירועים: {type(e).__name__}: {e}")
        return None
