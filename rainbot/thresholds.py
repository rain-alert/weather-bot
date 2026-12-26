"""3.3: ספים נלמדים - הבוט לומד לבד מתי להתריע, לא רק כמה לתקן את זמני ההגעה.

שני ספים שקובעים התראות בלי תנועה עקבית (הלקח מ-29.11) נלמדים מהניסיון:
  nearby_dbz - "גשם באזור": מאיזו עוצמה גשם עד 10 ק"מ מהבית (בשני פריימים) מתריע.     ברירת מחדל 25
  solo_p     - חיזוי לנקודה שרץ לבד: מאיזה סיכוי (חלק מהתרחישים שפוגעים בבית) מתריעים. ברירת מחדל 0.6

איך זה עובד:
  1. בכל פריים נשמר "האות" של כל סף, גם כשהוא מתחת לסף: העוצמה הקרובה (המינימום של שני הפריימים)
     והסיכוי של החיזוי לנקודה. כך יודעים בדיעבד מה סף אחר היה עושה.
  2. התחלת גשם (מהמכ"ם, או מהדיווח "גשם" שלך) = מקרה חיובי: האות הגבוה ביותר 10-90 דקות לפני.
     סף שמתחת לאות הזה היה מתריע בזמן.
  3. אות שעברו אחריו 90 דקות בלי גשם = מקרה שלילי (אחד לכל שעה לכל היותר, כדי שיום אפור אחד לא ישלוט).
     סף שמתחת לאות הזה היה מתריע לשווא.
  4. אחרי כל מקרה חדש: בוחרים את הסף שממזער "עלות" על 40 המקרים האחרונים: פספוס עולה פי 2 מהתראת
     שווא. זזים לכיוונו צעד אחד בלבד בכל פעם (1 dBZ / 0.05), בתוך גבולות קשיחים, ורק כשיש מספיק
     מקרים משני הסוגים. כך אירוע חריג אחד לא מזיז את הסף רחוק.
"""
from datetime import timedelta

from .config import NC_SOLO_P, NEARBY_DBZ, RAIN_REPORT_BEFORE_MIN, THR_LEARN
from .storage import parse_ts

DEFAULTS = {"nearby_dbz": NEARBY_DBZ, "solo_p": NC_SOLO_P}


def _thr(state):
    lr = state.setdefault("learn", {})
    t = lr.setdefault("thr", {})
    t.setdefault("values", {})
    t.setdefault("cases", {k: [] for k in DEFAULTS})
    t.setdefault("sig", [])
    t.setdefault("last_neg", {})
    t.setdefault("changes", [])
    for k in DEFAULTS:
        t["cases"].setdefault(k, [])
    return t


def current(state):
    """הספים הנוכחיים {"nearby_dbz": ..., "solo_p": ...}"""
    vals = (((state.get("learn") or {}).get("thr") or {}).get("values") or {})
    out = {}
    for k, d in DEFAULTS.items():
        lo, hi, _step = THR_LEARN[k]["range"]
        v = vals.get(k, d)
        out[k] = min(max(float(v), lo), hi)
    return out


def _signals(res):
    s = res.get("thr_sig") or {}
    return {k: s.get(k) for k in DEFAULTS if s.get(k) is not None}


def step(state, res, radar_time, wet):
    """פעם אחת לכל פריים, אחרי learn.observe (ואחרי הדיווחים שלך). התחלת גשם חדשה נלקחת מ-last_event
    של הלמידה - בין אם המכ"ם זיהה אותה ובין אם דיווחת "גשם". מחזיר רשימת שינויים בספים"""
    t = _thr(state)
    iso = radar_time.isoformat(timespec="seconds")
    if t["sig"] and t["sig"][-1]["t"] == iso:
        return []
    sig = _signals(res)
    t["sig"] = (t["sig"] + [{"t": iso, "wet": bool(wet), **sig}])[-60:]
    new_cases = []
    event = (state.get("learn") or {}).get("last_event")
    if event and event.get("onset") != t.get("last_onset"):
        t["last_onset"] = event.get("onset")
        onset = parse_ts(event.get("onset"))
        if onset:
            before = [x for x in t["sig"] if parse_ts(x["t"])
                      and timedelta(0) <= onset - parse_ts(x["t"]) <= timedelta(minutes=90)]
            win = [x for x in before if not x.get("wet") and not x.get("used")
                   and onset - parse_ts(x["t"]) >= timedelta(minutes=10)]
            for k in DEFAULTS:
                vs = [x[k] for x in win if x.get(k) is not None]
                if vs:
                    new_cases.append((k, {"t": event["onset"], "v": round(max(vs), 2), "y": 1}))
            for x in before:            # מה שקדם לגשם הזה הוא לא התראת שווא
                x["used"] = True
    new_cases += _resolve_negatives(t, radar_time, _rain_reports(state))
    for k, c in new_cases:
        t["cases"][k] = (t["cases"][k] + [c])[-THR_LEARN["max_cases"]:]
    changes = []
    for k in {k for k, _ in new_cases}:
        ch = _refit(state, t, k, iso)
        if ch:
            changes.append(ch)
    return changes


def _rain_reports(state):
    """זמני הדיווחים "גשם" (שלך ושל המשפחה), בלי דיווחים שבוטלו"""
    out = []
    for u in ((state.get("learn") or {}).get("user") or []):
        ut = parse_ts(u.get("t"))
        if u.get("kind") == "rain" and not u.get("undone") and ut:
            out.append(ut)
    return out


def _during_rain(xt, reports):
    """2.12: היה דיווח "גשם" בשעה שלפני האות או ב-90 הדקות שאחריו -> ירד גשם, זו לא התראת שווא.
    ב-07:50 וב-08:50 נספרו "גשם באזור" כהתראות שווא בזמן שירד גשם (דיווחים 07:44, 08:33)"""
    return any(timedelta(minutes=-RAIN_REPORT_BEFORE_MIN) <= r - xt <= timedelta(minutes=90) for r in reports)


def drop_rainy_negatives(state):
    """2.12: תיקון חד-פעמי: מוחק מקרים שליליים של "גשם באזור" שהיו בזמן גשם, ומחזיר את הסף לברירת המחדל
    אם הוא עלה בגללם. מחזיר כמה מקרים נמחקו"""
    t = ((state.get("learn") or {}).get("thr"))
    if not t:
        return 0
    reports = _rain_reports(state)
    cases = t.get("cases", {}).get("nearby_dbz") or []
    keep = [c for c in cases if c.get("y") != 0 or not parse_ts(c.get("t"))
            or not _during_rain(parse_ts(c["t"]), reports)]
    removed = len(cases) - len(keep)
    if removed:
        t["cases"]["nearby_dbz"] = keep
        vals = t.setdefault("values", {})
        if float(vals.get("nearby_dbz", NEARBY_DBZ)) > NEARBY_DBZ:
            vals["nearby_dbz"] = NEARBY_DBZ
    return removed


def _resolve_negatives(t, now, reports=()):
    """אותות שעברו 90 דקות בלי גשם -> מקרה שלילי אחד לשעה לכל סף (האות הגבוה בשעה הזו)"""
    out = []
    keep = []
    ripe = []
    for x in t["sig"]:
        xt = parse_ts(x["t"])
        if xt and now - xt > timedelta(minutes=90) and not x.get("used") and not x.get("wet"):
            x["used"] = True
            if _during_rain(xt, reports):
                continue
            ripe.append(x)
        keep.append(x)
    for k in DEFAULTS:
        vs = [(parse_ts(x["t"]), x[k]) for x in ripe if x.get(k) is not None]
        if not vs:
            continue
        last = parse_ts(t["last_neg"].get(k))
        tmax, vmax = max(vs, key=lambda p: p[1])
        if last and tmax - last < timedelta(minutes=60):
            prev = t["cases"][k][-1] if t["cases"][k] else None
            if prev and prev["y"] == 0 and vmax > prev["v"]:
                prev["v"] = round(vmax, 2)      # אותה שעה: שומרים רק את האות הגבוה
            continue
        t["last_neg"][k] = tmax.isoformat(timespec="seconds")
        out.append((k, {"t": t["last_neg"][k], "v": round(vmax, 2), "y": 0}))
    t["sig"] = keep
    return out


def cost(cases, th):
    """מה הסף הזה היה עולה על המקרים: פספוס = miss_cost, התראת שווא = 1"""
    miss = sum(1 for c in cases if c["y"] == 1 and c["v"] < th)
    fa = sum(1 for c in cases if c["y"] == 0 and c["v"] >= th)
    return THR_LEARN["miss_cost"] * miss + fa


def best(cases, k, cur):
    """הסף שממזער פספוסים*2 + התראות שווא על המקרים. בשוויון - הקרוב לנוכחי"""
    lo, hi, st = THR_LEARN[k]["range"]
    grid, v = [], lo
    while v <= hi + 1e-9:
        grid.append(round(v, 2))
        v += st
    return min(grid, key=lambda th: (cost(cases, th), abs(th - cur)))


def _refit(state, t, k, iso):
    cases = t["cases"][k]
    pos = sum(c["y"] for c in cases)
    neg = len(cases) - pos
    if pos < THR_LEARN["min_pos"] or neg < THR_LEARN["min_neg"]:
        return None
    cur = current(state)[k]
    target = best(cases, k, cur)
    _lo, _hi, st = THR_LEARN[k]["range"]
    if abs(target - cur) < st / 2:
        return None
    new = round(cur + (st if target > cur else -st), 2)
    t["values"][k] = new
    ch = {"t": iso, "k": k, "from": cur, "to": new, "target": target, "pos": pos, "neg": neg}
    t["changes"] = (t["changes"] + [ch])[-20:]
    return ch


def public(state):
    """לדשבורד ולגיבוי: הספים, המקרים והשינויים (בלי האותות הזמניים)"""
    t = ((state.get("learn") or {}).get("thr") or {})
    if not t:
        return None
    return {"values": current(state), "cases": t.get("cases"), "changes": t.get("changes"),
            "last_neg": t.get("last_neg")}


def restore(state, saved):
    if not isinstance(saved, dict):
        return
    t = _thr(state)
    for k in ("cases", "changes", "last_neg"):
        if saved.get(k) is not None:
            t[k] = saved[k]
    if isinstance(saved.get("values"), dict):
        t["values"] = dict(saved["values"])
