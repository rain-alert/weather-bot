"""3.2: מערכת הלמידה - הבוט משווה כל חיזוי למה שקרה בפועל, ומכייל את עצמו לסבב הבא.

איך זה עובד:
  1. בכל פריים חדש עם חיזוי לגבעה (זמן התחלה), החיזוי נרשם כ"ממתין" (state["learn"]["pending"]).
  2. "אמת": גשם (20+ dBZ) במרחק 2.5 ק"מ מהגבעה בפריים המכ"ם, אחרי 30+ דקות יבשות = התחלת גשם.
     זמן ההתחלה = אמצע הדרך בין הפריים היבש האחרון לפריים הרטוב הראשון.
  3. בהתחלת גשם: כל חיזוי ממתין מ-2.5 השעות האחרונות נבדק: כמה דקות טעה, והאם נפל בטווח שנמסר.
     התראה שלא הגיע אחריה גשם = התראת שווא. גשם שהגיע בלי התראה שעה לפני = פספוס.
  4. מהדגימות מחושבים שני פרמטרים (בנפרד למערכות ולתאים):
       eta_scale  - תיקון לזמני ההגעה (למשל 1.1 = הגשם מגיע בממוצע 10% מאוחר מהחיזוי).
       spread     - רוחב הטווח: גדל אם הגשם נופל מחוץ לטווח יותר מדי, ומצטמצם אם הטווח רחב מדי.
     הלמידה זהירה: חציון (לא ממוצע) כדי שאירוע חריג לא ישבש, "כיווץ" לכיוון 1 כשיש מעט דגימות,
     וגבולות קשיחים (0.7-1.4 ו-0.7-2.0).
  5. אחרי כל אירוע: סיכום בהודעת "הגשם נגמר" (מה נחזה, מה קרה, מה השתנה).

המצב נשמר ב-state.json, ומגובה גם ב-status.json (ענף status), כך שאם ה-cache של GitHub נמחק,
הלמידה משוחזרת משם (restore_from_status).
"""
import json
import statistics
from datetime import timedelta

import numpy as np

from .config import (CELL_EDGE_ETA, ETA_EDGE_GAP, ETA_EDGE_GUARD, ETA_EDGE_MIN_SPEED, ETA_SEED_BUCKETS, IMMINENT_MIN, LEARN_BUCKET_PRIOR_N, LEARN_BUCKETS, LEARN_CARDS_MAX, ONSET_KM, ONSET_CONFIRM_MIN, LEARN_DRY_MIN, LEARN_SEED, LEARN_FALSE_AFTER_MIN, LEARN_MATCH_MIN, LEARN_MAX_SAMPLES, LEARN_MIN_SAMPLES,
                     LEARN_PRIOR_N, LEARN_SCALE_RANGE, LEARN_SPREAD_RANGE, LEARN_WINDOW_MIN, NC_HIT_KM, NC_MIN_P,
                     SPREAD_DAYS, SPREAD_MAX_LEAD_MIN, THRESH_DBZ)
from . import verify
from .config import (LEARN_ROT_PRIOR_N, LEARN_ROT_RANGE, NOW_CLEAR_FRAMES_MIN, USER_CONTINUE_MIN, USER_MATCH_MIN,
                     USER_SAME_EVENT_MIN, VERIFY_WEIGHT)
from .radar import XX, YY
from .storage import parse_ts

POINT = (XX ** 2 + YY ** 2) <= NC_HIT_KM ** 2
ONSET = (XX ** 2 + YY ** 2) <= ONSET_KM ** 2
SPREAD_VOTE_GAP_MIN = 45     # ל4: שני גלים שונים = התחלות גשם בהפרש של 45+ דקות


def params(state):
    """הפרמטרים הנוכחיים {"system": {"eta_scale", "spread"}, "cell": {...}}"""
    lp = (state.get("learn") or {}).get("params") or {}
    out = {}
    for src in ("system", "cell"):
        p = lp.get(src) or {}
        seed = LEARN_SEED.get(src, {})
        out[src] = {"eta_scale": float(p.get("eta_scale", seed.get("eta_scale", 1.0))),
                    "spread": float(p.get("spread", seed.get("spread", 1.0))), "n": int(p.get("n", 0)),
                    "rot": float(p.get("rot", 0.0)), "nv": int(p.get("nv", 0)),
                    "b": {k: float(v) for k, v in (p.get("b") or {}).items()},
                    "bb": {k: float(v) for k, v in (p.get("bb") or {}).items()}}
    return out


def bucket(lead):
    """ל3: הקבוצה של חיזוי לפי כמה דקות קדימה (s עד 20, m עד 45, l מעל)"""
    for lo, hi, key in LEARN_BUCKETS:
        if lo <= lead < hi:
            return key
    return LEARN_BUCKETS[-1][2]


def scale_for(p, lead):
    """הכיול לחיזוי של lead דקות: של הקבוצה אם נלמד, אחרת הכללי"""
    if lead is None:
        return p["eta_scale"]
    return p.get("b", {}).get(bucket(lead), p["eta_scale"])


def _learn(state):
    lr = state.setdefault("learn", {})
    for k, v in (("pending", []), ("samples", []), ("events", []), ("params", {}),
                 ("false_alarms", 0), ("misses", 0), ("verify", []), ("frames", []), ("user", [])):
        lr.setdefault(k, v)
    return lr


def point_wet(raw):
    return bool((raw[POINT] >= THRESH_DBZ).any())


def onset_wet(raw):
    """3.5 ל2: התחלת גשם לפי המכ"ם = 20+ dBZ עד 4 ק"מ. עד 3.4 זה היה 2.5 ק"מ, וב-4.12 שלוש התחלות
    (00:55, 04:00, 07:30) לא נרשמו: הגשם עבר 3-4 ק"מ מהבית, ואצלך ירד"""
    return bool((raw[ONSET] >= THRESH_DBZ).any())


# ------------------------------------------------------------------ החלת הכיול

def blend_scale(state, lead):
    """3.5.1: הכיול של הממוצע לפי מרחק החיזוי. מתחיל מ-1 (בארכיון הממוצע בלי כיול היה הכי מדויק מול גשם
    מעל הבית), ומשתנה רק מדיווחי "גשם" על חיזויים של השיטה החדשה"""
    lp = ((state.get("learn") or {}).get("params") or {}).get("system") or {}
    k = bucket(lead if lead is not None else 30)
    return float((lp.get("bb") or {}).get(k, ETA_SEED_BUCKETS[k]))


def apply(res, state):
    """מתקן את זמני ההגעה בתוצאה לפי מה שנלמד. הערכים המקוריים נשמרים ב-eta_raw.
    3.5.1: במערכות - הממוצע של שתי השיטות כפול הכיול לפי מרחק. בתאים - הקצה הקרוב של הגשם"""
    p = params(state)
    src = res.get("src") or "system"
    lead = res.get("eta_mid")
    if lead is None and res.get("eta"):
        lead = sum(res["eta"]) / 2.0
    approach = res.get("eta") and res["stage"] in ("early", "imminent") and not (res.get("cell") or {}).get("popup") \
        and not res.get("nearby")
    new_mid = None
    if approach and src == "system" and res.get("eta_blend") is not None and lead is not None:
        scale = blend_scale(state, res["eta_blend"])
        new_mid = res["eta_blend"] * scale
        res["eta_method"] = "blend"
        new_mid = _edge_guard(res, new_mid)
    elif approach and src == "cell" and CELL_EDGE_ETA and res.get("eta_edge") is not None:
        scale = 1.0
        new_mid = float(res["eta_edge"])
        res["eta_method"] = "edge"
    else:
        scale = scale_for(p.get(src, p["system"]), lead)       # 3.5 ל3: לפי כמה רחוק החיזוי
    res["learn_scale"] = round(scale, 3)
    if new_mid is not None and lead:
        f = max(0.0, new_mid) / lead if lead > 0 else 1.0
        res["eta_raw"] = res["eta"]
        res["eta_mid_raw"] = res["eta_mid"] if res.get("eta_mid") is not None else lead
        res["eta"] = tuple(int(round(x * f)) for x in res["eta"])
        res["eta_mid"] = int(round(new_mid))
        if res["stage"] in ("early", "imminent"):
            res["stage"] = "imminent" if res["eta_mid"] <= IMMINENT_MIN else "early"
    elif abs(scale - 1.0) >= 1e-3 and res.get("eta") and res["stage"] != "now" \
            and not (res.get("cell") or {}).get("popup"):
        res["eta_raw"] = res["eta"]
        res["eta"] = tuple(int(round(x * scale)) for x in res["eta"])
        if res.get("eta_mid") is not None:
            res["eta_mid_raw"] = res["eta_mid"]
            res["eta_mid"] = int(round(res["eta_mid"] * scale))
            if src == "system" and res["stage"] in ("early", "imminent"):
                res["stage"] = "imminent" if res["eta_mid"] <= IMMINENT_MIN else "early"
    w = res.get("watch")
    if w and w.get("eta"):
        w["eta"] = tuple(int(round(x * p["system"]["eta_scale"])) for x in w["eta"])
        if w.get("eta_mid") is not None:
            w["eta_mid"] = int(round(w["eta_mid"] * p["system"]["eta_scale"]))
    return res


def _edge_guard(res, mid):
    """3.6.1 (ניסוי, כבוי כברירת מחדל): זמן ההגעה לא רחוק בהרבה מהזמן שהגשם הקרוב במעלה הזרם צריך כדי להגיע"""
    if ETA_EDGE_GUARD not in ("cap", "avg"):
        return mid
    up = (res.get("diag") or {}).get("upwind20_km")
    m = res.get("motion") or {}
    spd = m.get("speed") or 0.0
    if up is None or spd < ETA_EDGE_MIN_SPEED or not m.get("consistent", True):
        return mid
    edge = up / spd * 60.0
    res["eta_guard"] = round(edge, 1)
    if mid <= edge + ETA_EDGE_GAP:
        return mid
    return edge + ETA_EDGE_GAP if ETA_EDGE_GUARD == "cap" else (mid + edge) / 2.0


# ------------------------------------------------------------------ רישום חיזויים

def _prediction(res):
    """החיזוי לגבעה מהתוצאה: (src, דקות חציון, (lo, hi), סיכוי) או None"""
    nc = res.get("nowcast")
    if res["stage"] in ("early", "imminent") and res.get("eta") and res.get("eta_mid") is not None:
        p = nc["p"] if (nc and res.get("src") == "system") else 1.0
        return res.get("src") or "system", res["eta_mid"], tuple(res["eta"]), p, res.get("eta_mid_raw")
    if nc and nc["p"] >= NC_MIN_P and nc.get("eta_mid") is not None:
        return "system", nc["eta_mid"], tuple(nc["eta"]), nc["p"], None
    return None


def record(state, res, radar_time, alerted):
    """רושם חיזוי ממתין (פעם אחת לכל פריים)"""
    lr = _learn(state)
    pr = _prediction(res)
    iso = radar_time.isoformat(timespec="seconds")
    if pr is None or any(x["m"] == iso for x in lr["pending"]):
        return None
    src, mid, (lo, hi), p, raw_mid = pr
    entry = {"m": iso, "src": src, "lead": mid, "raw": raw_mid if raw_mid is not None else mid,
             "lo": lo, "hi": hi, "p": round(float(p), 2), "alert": res["stage"] if alerted else None}
    if res.get("unclear") or res.get("speed_outlier"):
        entry["unc"] = True       # 3.5 ל5: פריים לא ודאי לא משנה את רוחב הטווח
    if res.get("eta_method"):
        entry["meth"] = res["eta_method"]      # 3.5.1: השיטה שקבעה את החיזוי
    if res.get("eta_method") == "blend" and res.get("eta_blend") is not None:
        entry["braw"] = round(float(res["eta_blend"]), 1)     # 3.5.1: הממוצע לפני הכיול - הבסיס של bb
    lr["pending"] = (lr["pending"] + [entry])[-60:]
    return entry


# ------------------------------------------------------------------ אמת: מתי התחיל גשם

def observe(state, raw, radar_time, alert_times=()):
    """מעדכן לפי פריים חדש. מחזיר את אירוע הלמידה אם זוהתה עכשיו התחלת גשם, אחרת None.
    alert_times: זמני ההתראות (מוקדמת/מיידית/כעת) שנשלחו, לבדיקת פספוסים"""
    lr = _learn(state)
    iso = radar_time.isoformat(timespec="seconds")
    if lr.get("last_frame") == iso:
        return None
    wet = onset_wet(raw)
    house = point_wet(raw)
    prev_t = parse_ts(lr.get("last_frame"))
    lr["last_frame"] = iso
    event = None
    tent = lr.get("tent")
    if tent:
        # 3.6: התחלה זמנית (4 ק"מ): גשם מעל הבית קובע את הזמן; אחרי 20 דקות בלי - נשארת לפי 4 ק"מ
        tt = parse_ts(tent.get("t"))
        if tt is None:
            lr.pop("tent", None)
        elif house:
            onset = max(tt, radar_time - (radar_time - prev_t) / 2 if prev_t else radar_time)
            lr.pop("tent", None)
            event = _evaluate(lr, onset, alert_times, now_alert_times(state))
            event["by"] = "radar"
            event["tent"] = tent["t"][11:16]
        elif radar_time - tt >= timedelta(minutes=ONSET_CONFIRM_MIN) and tent.get("no4"):
            lr.pop("tent", None)      # 3.6: אחרי "יבש" שלך רק גשם מעל הבית (או "גשם" שלך) נרשם כהתחלה
        elif radar_time - tt >= timedelta(minutes=ONSET_CONFIRM_MIN):
            lr.pop("tent", None)
            event = _evaluate(lr, tt, alert_times, now_alert_times(state))
            event["by"] = "radar4"
    if wet:
        dry_since = parse_ts(lr.get("dry_since"))
        if lr.get("wet") is False and dry_since and radar_time - dry_since >= timedelta(minutes=LEARN_DRY_MIN):
            onset = radar_time - (radar_time - prev_t) / 2 if prev_t else radar_time
            u = _recent_user(lr, "rain", onset)
            if u is not None and u.get("evaluated"):
                pass                    # כבר נבדק לפי הדיווח שלך: לא סופרים פעמיים
            elif u is None and not house:
                # 3.6: גשם עד 4 ק"מ אבל לא מעל הבית: מחכים עד 20 דקות לגשם מעל הבית או לדיווח שלך
                lr["tent"] = {"t": onset.isoformat(timespec="seconds"), "dry_since": lr.get("dry_since")}
                blk = parse_ts(lr.get("tent_block"))
                if blk is not None and radar_time <= blk:
                    lr["tent"]["no4"] = True
            else:
                if u is not None:       # הדיווח שלך מדויק יותר מהמכ"ם: הוא קובע את זמן ההתחלה
                    onset = parse_ts(u["t"])
                    u["evaluated"] = True
                event = _evaluate(lr, onset, alert_times, now_alert_times(state))
                event["by"] = "user" if u is not None else "radar"
        lr["wet"] = True
        lr.pop("dry_since", None)
    else:
        if lr.get("wet") is not False or not lr.get("dry_since"):
            lr["dry_since"] = iso
        lr["wet"] = False
    _expire(lr, radar_time)
    _close_wave(lr, radar_time)
    return event


def _expire(lr, now):
    """חיזויים שעבר זמנם בלי גשם: התראה כזו = התראת שווא"""
    keep = []
    for x in lr["pending"]:
        made = parse_ts(x["m"])
        if made is None:
            continue
        if now - made > timedelta(minutes=x["hi"] + LEARN_FALSE_AFTER_MIN):
            if x.get("alert"):
                lr["false_alarms"] += 1
                lr["fa_recent"] = (lr.get("fa_recent", []) + [x["m"]])[-20:]
            continue
        keep.append(x)
    lr["pending"] = keep


def now_alert_times(state):
    """1.12: זמני ההתראות "יורד גשם עכשיו". הן לא התראה מראש, ולא נספרות כ"התראה X דקות לפני"
    (ב-00:03 נשלחה "יורד גשם" ו-4 דקות אחר כך נרשם "התראה 4 דק' לפני")"""
    return {x.get("t") for x in (state or {}).get("alerts", []) if x.get("stage") == "now"}


def _alerts_for(lr, onset, alert_times, skip=()):
    """ההתראות ששייכות לגשם שהתחיל ב-onset: עד 90 דקות לפני. 30.11: התראה מהגשם הקודם (19:22, לפני
    הגשם של 19:34) נספרה כ"41 דקות לפני" הגשם של 20:03. התראה עד USER_CONTINUE_MIN דקות אחרי תחילת
    הגשם הקודם שייכת לגשם הקודם"""
    prev = [parse_ts(e.get("onset")) for e in lr.get("events", [])]
    prev = [p for p in prev if p and p < onset - timedelta(minutes=1)]
    floor = max(prev) + timedelta(minutes=USER_CONTINUE_MIN) if prev else None
    return [t for t in alert_times if t and timedelta(0) <= onset - t <= timedelta(minutes=90)
            and (floor is None or t > floor) and t.isoformat(timespec="seconds") not in skip]


def _evaluate(lr, onset, alert_times, skip=(), rep=False):
    samples = []
    matched = []
    for x in lr["pending"]:
        made = parse_ts(x["m"])
        if made is None or not (timedelta(minutes=5) <= onset - made <= timedelta(minutes=LEARN_WINDOW_MIN)):
            continue
        pred = made + timedelta(minutes=x["lead"])
        if abs((onset - pred).total_seconds()) > LEARN_MATCH_MIN * 60:
            continue        # כנראה חיזוי של מערכת אחרת
        obs = (onset - made).total_seconds() / 60.0
        samples.append({"m": x["m"], "src": x["src"], "obs": round(obs, 1), "pred": x["lead"], "raw": x["raw"],
                        "err": round(obs - x["lead"], 1), "inside": x["lo"] - 3 <= obs <= x["hi"] + 3,
                        "alert": x.get("alert"), **({"unc": True} if x.get("unc") else {}),
                        **({"meth": x["meth"]} if x.get("meth") else {}),
                        **({"braw": x["braw"]} if x.get("braw") is not None else {}),
                        **({"rep": True} if rep else {})})
        matched.append(x)
    lr["pending"] = [x for x in lr["pending"] if parse_ts(x["m"]) and parse_ts(x["m"]) > onset]
    lr["samples"] = (lr["samples"] + samples)[-LEARN_MAX_SAMPLES:]
    alerted = _alerts_for(lr, onset, alert_times, skip)
    lead_alert = round((onset - min(alerted)).total_seconds() / 60.0) if alerted else None
    if lead_alert is None:
        lr["misses"] += 1
    before = params({"learn": lr})
    _refit(lr, onset=onset)
    after = params({"learn": lr})
    errs = [s["err"] for s in samples if 10 <= s["pred"] <= 60]
    ev = {"onset": onset.isoformat(timespec="minutes"), "n": len(samples),
          "err_med": round(statistics.median(errs), 1) if errs else None,
          "abs_err_med": round(statistics.median([abs(e) for e in errs]), 1) if errs else None,
          "inside": round(float(np.mean([s["inside"] for s in samples])), 2) if samples else None,
          "alert_lead": lead_alert,
          "scale": [round(before["system"]["eta_scale"], 3), round(after["system"]["eta_scale"], 3)],
          "spread": [round(before["system"]["spread"], 3), round(after["system"]["spread"], 3)]}
    lr["events"] = (lr["events"] + [ev])[-30:]
    lr["last_event"] = ev
    _card_onset(lr, onset, lead_alert)
    return ev


def _recent_samples(ss):
    """דגימות לחישוב רוחב הטווח: חיזוי עד SPREAD_MAX_LEAD_MIN קדימה, מ-SPREAD_DAYS הימים האחרונים"""
    times = [parse_ts(s.get("m")) for s in ss]
    newest = max((t for t in times if t), default=None)
    if newest is None:
        return []
    return [s for s, t in zip(ss, times) if t and newest - t <= timedelta(days=SPREAD_DAYS)
            and s["raw"] <= SPREAD_MAX_LEAD_MIN and not s.get("unc")][-40:]


def repair_2dec(state):
    """2.12: תיקון חד-פעמי (ובטוח להרצה חוזרת) של מה שנלמד באירוע 1-2.12:
    - רוחב הטווח הגיע ל-2.0 (המקסימום) -> חוזר לנקודת ההתחלה 1.3 (המקסימום החדש 1.6)
    - "גשם באזור" ב-07:50 וב-08:50 נספרו כהתראות שווא, אבל ירד אז גשם (דיווחת ב-07:44, המשפחה ב-08:33).
      בגללם הסף עלה מ-25 ל-28, והגשם של 14:57 עבר בלי התראה. המקרים נמחקים והסף חוזר ל-25"""
    lr = state.get("learn")
    if not lr:
        return None
    fixed = []
    sysp = (lr.get("params") or {}).get("system")
    if sysp and float(sysp.get("spread", 0)) > LEARN_SPREAD_RANGE[1] + 1e-6:
        sysp["spread"] = LEARN_SEED["system"]["spread"]
        fixed.append(f"רוחב הטווח -> {sysp['spread']}")
    from . import thresholds
    removed = thresholds.drop_rainy_negatives(state)
    if removed:
        fixed.append(f"{removed} מקרי 'גשם באזור' בזמן גשם")
    return ", ".join(fixed) or None


def _refit(lr, update_spread=True, onset=None):
    """מחשב מחדש את הפרמטרים מהדגימות (חציון משוקלל, כיווץ לכיוון נקודת ההתחלה, גבולות).
    זמני הגעה: דגימות "הגשם התחיל אצלך" (משקל 1) + דגימות אימות מכל פריים (משקל 0.25, רק למערכות).
    כיוון: רק מדגימות האימות. רוחב הטווח: רק כשהגשם התחיל אצלך (update_spread).
    3.5 ל3: גם כיול לכל קבוצת זמן (עד 20 / 20-45 / 45+ דק'), מכווץ לכיוון הכיול הכללי.
    3.5 ל4: רוחב הטווח משתנה רק כששני גלים שונים מראים את אותו כיוון (גל אחד הרחיב 1.3 -> 1.5 ב-3.12)"""
    for src in ("system", "cell"):
        ss = [s for s in lr["samples"] if s["src"] == src and s["raw"] and s["raw"] >= 10][-60:]
        vs = [v for v in lr.get("verify", []) if v.get("f")][-120:] if src == "system" else []
        seed = LEARN_SEED.get(src, {})
        prior = float(seed.get("eta_scale", 1.0))
        cur = (lr["params"].get(src) or {})
        spread = float(cur.get("spread", seed.get("spread", 1.0)))
        scale = float(cur.get("eta_scale", prior))
        rot = float(cur.get("rot", 0.0))
        vals = [s["obs"] / s["raw"] for s in ss] + [1.0 / v["f"] for v in vs]
        wts = [1.0] * len(ss) + [VERIFY_WEIGHT] * len(vs)
        n_eff = sum(wts)
        if n_eff >= LEARN_MIN_SAMPLES:
            ratio = verify.weighted_median(vals, wts)
            w = n_eff / (n_eff + LEARN_PRIOR_N)
            scale = float(np.clip(prior + (ratio - prior) * w, *LEARN_SCALE_RANGE))
        buckets = {}
        for lo, hi, key in LEARN_BUCKETS:
            bs = [s["obs"] / s["raw"] for s in ss if lo <= s["raw"] < hi]
            if len(bs) >= LEARN_MIN_SAMPLES:
                r = float(statistics.median(bs))
                w = len(bs) / (len(bs) + LEARN_BUCKET_PRIOR_N)
                buckets[key] = round(float(np.clip(scale + (r - scale) * w, *LEARN_SCALE_RANGE)), 4)
        if len(vs) >= LEARN_MIN_SAMPLES:
            a = verify.weighted_median([v["a"] for v in vs], [v["q"] for v in vs])
            rot = float(np.clip(a * len(vs) / (len(vs) + LEARN_ROT_PRIOR_N), *LEARN_ROT_RANGE))
        # 2.12: הרוחב נקבע רק מדגימות עדכניות (3 ימים) של חיזוי עד שעה קדימה. החטאות ישנות של מערכת
        # רחוקה (טעות של +50 דקות מ-1.12 בלילה) נשארו ב-40 האחרונות והרחיבו את הטווח עד המקסימום
        recent = _recent_samples(ss)
        if update_spread and len(recent) >= LEARN_MIN_SAMPLES:
            cov = float(np.mean([s["inside"] for s in recent]))
            d = 1 if cov < 0.7 else (-1 if cov > 0.92 else 0)
            spread = _spread_vote(lr, src, d, spread, onset)
        out = {"eta_scale": round(scale, 4), "spread": round(spread, 4), "n": len(ss),
               "rot": round(rot, 1), "nv": len(vs)}
        if buckets:
            out["b"] = buckets
        if src == "system":
            # 3.5.1: כיול הממוצע לפי מרחק. רק מדגימות של השיטה החדשה שנבדקו מול דיווח "גשם" (מה שקרה
            # בבית). מול גשם במכ"ם עד 4 ק"מ הכיול יוצא קטן מ-1 כי הטבעת נרטבת לפני הבית - בארכיון זה
            # קירב את הטבעת והרחיק את הבית (מול גשם מעל הבית: 7.0 בלי כיול, 8.7 עם הכיול של הטבעת)
            bb = {}
            for lo, hi, key in LEARN_BUCKETS:
                r = [s["obs"] / s["braw"] for s in ss if s.get("meth") == "blend" and s.get("rep")
                     and (s.get("braw") or 0) > 0 and lo <= s["braw"] < hi]
                if len(r) >= LEARN_MIN_SAMPLES:
                    w = len(r) / (len(r) + LEARN_BUCKET_PRIOR_N)
                    seed_k = ETA_SEED_BUCKETS[key]
                    bb[key] = round(float(np.clip(seed_k + (statistics.median(r) - seed_k) * w,
                                                  *LEARN_SCALE_RANGE)), 4)
            if bb:
                out["bb"] = bb
        lr["params"][src] = out


def _spread_vote(lr, src, d, spread, onset):
    """ל4: גל אחד "מצביע" (להרחיב / לצמצם). השינוי נעשה רק כשגם גל אחר (45+ דקות אחריו) מצביע כך"""
    votes = lr.setdefault("spread_vote", {})
    if d == 0:
        votes.pop(src, None)
        return spread
    v = votes.get(src)
    vt = parse_ts((v or {}).get("onset"))
    if onset is None:
        # בלי זמן התחלה (חישוב מחדש): כמו פעם, בלי הצבעה
        return spread
    if v and v.get("d") == d and vt is not None and onset - vt >= timedelta(minutes=SPREAD_VOTE_GAP_MIN):
        votes.pop(src, None)
        return float(np.clip(spread * (1.15 if d > 0 else 0.95), *LEARN_SPREAD_RANGE))
    if not v or v.get("d") != d:
        votes[src] = {"d": d, "onset": onset.isoformat(timespec="minutes")}
    return spread


# ------------------------------------------------------------------ ל1: כרטיס ציון לכל גל

def wave_note(state, what, now, arr=None):
    """3.5 ל1: כל הודעה על גשם שמתקרב נרשמת בגל הנוכחי: התראה (alert), עדכון, או "כבר לא צפוי" (cancel).
    בהתחלת הגשם (או כשעבר זמן בלי גשם) הגל נסגר לכרטיס ציון"""
    lr = _learn(state)
    w = lr.get("wave")
    t = now.isoformat(timespec="seconds")
    a = arr.isoformat(timespec="seconds") if arr is not None else None
    if what == "alert" and (not w or (parse_ts(w.get("start")) and
                                      now - parse_ts(w["start"]) > timedelta(minutes=LEARN_WINDOW_MIN))):
        lr["wave"] = {"start": t, "first": a, "last": a, "msgs": 1, "upd": 0, "cancel": False}
        return lr["wave"]
    if not w:
        return None
    w["msgs"] = w.get("msgs", 0) + 1
    if what != "alert":
        w["upd"] = w.get("upd", 0) + 1
    if what == "cancel":
        w["cancel"] = True
    else:
        w["cancel"] = False
        if a:
            w["last"] = a
            w["first"] = w.get("first") or a
    return w


def _mins(a, b):
    return round((a - b).total_seconds() / 60.0)


def _card(lr, card):
    lr["cards"] = (lr.get("cards", []) + [card])[-LEARN_CARDS_MAX:]
    return card


def _card_onset(lr, onset, lead_alert):
    """גשם התחיל: כרטיס "פגיעה" לגל הפתוח (כמה זמן מראש, כמה טעו ההודעה הראשונה והעדכון האחרון, כמה
    הודעות), או "פספוס" כשלא הייתה התראה מראש"""
    w = lr.get("wave")
    ws = parse_ts((w or {}).get("start"))
    on = onset.isoformat(timespec="minutes")
    if w and ws and timedelta(0) <= onset - ws <= timedelta(minutes=LEARN_WINDOW_MIN):
        first, last = parse_ts(w.get("first")), parse_ts(w.get("last"))
        lr.pop("wave", None)
        return _card(lr, {"onset": on, "res": "hit", "lead": _mins(onset, ws),
                          "first_err": _mins(onset, first) if first else None,
                          "last_err": _mins(onset, last) if last else None,
                          "msgs": w.get("msgs", 1), "upd": w.get("upd", 0), "cancel": bool(w.get("cancel"))})
    if lead_alert is None:
        return _card(lr, {"onset": on, "res": "miss", "msgs": 0})
    return _card(lr, {"onset": on, "res": "hit", "lead": lead_alert})     # התראה בלי מעקב (למשל "כעת" קודם)


def _close_wave(lr, now):
    """גל שעבר את חלון הבדיקה בלי גשם: "שווא". אם הבוט כבר אמר "כבר לא צפוי" זה נרשם (cancel)"""
    w = lr.get("wave")
    ws = parse_ts((w or {}).get("start"))
    if not w or ws is None or now - ws <= timedelta(minutes=LEARN_WINDOW_MIN):
        return None
    lr.pop("wave", None)
    return _card(lr, {"start": w["start"][:16], "res": "false", "msgs": w.get("msgs", 1),
                      "upd": w.get("upd", 0), "cancel": bool(w.get("cancel"))})


def card_lines(lr, since=""):
    """שורות לסיכום "הגשם נגמר": כרטיס לכל גל מאז הסיכום הקודם"""
    out = []
    for c in lr.get("cards", []):
        key = c.get("onset") or c.get("start") or ""
        if key <= since:
            continue
        hhmm = key[11:16]
        if c["res"] == "hit":
            parts = [f"התראה {c['lead']} דק' לפני"]
            if c.get("first_err") is not None:
                parts.append(f"ההודעה הראשונה {_err_word(c['first_err'])}")
            if c.get("upd") and c.get("last_err") is not None:
                parts.append(f"העדכון האחרון {_err_word(c['last_err'])}")
            if c.get("msgs"):
                parts.append(f"{c['msgs']} הודעות" if c["msgs"] != 1 else "הודעה אחת")
            out.append(f"• גל {hhmm}: " + " · ".join(parts))
        elif c["res"] == "miss":
            out.append(f"• גל {hhmm}: בלי התראה מראש (פספוס)")
        else:
            tail = ", והבוט ביטל אותה" if c.get("cancel") else ""
            out.append(f"• התראה {hhmm}: לא ירד גשם (שווא{tail})")
    return out


def _err_word(e):
    if abs(e) <= 3:
        return "מדויקת"
    return f"טעתה ב-{abs(e)} דק' ({'הגשם הגיע מאוחר יותר' if e > 0 else 'הגשם הגיע מוקדם יותר'})"


# ------------------------------------------------------------------ למידה מכל פריים (verify.py)

def verify_step(state, raw, radar_time, motion):
    """אימות התנועה של לפני 30 דקות מול הפריים הנוכחי. מחזיר את הדגימה (או None)"""
    lr = _learn(state)
    sample = verify.step(lr, raw, radar_time, motion)
    if sample:
        _refit(lr, update_spread=False)
    return sample


# ------------------------------------------------------------------ דיווחים שלך מטלגרם

def _recent_user(lr, kind, t, minutes=USER_MATCH_MIN):
    for u in reversed(lr.get("user", [])):
        if u.get("undone"):
            continue
        ut = parse_ts(u.get("t"))
        if u.get("kind") == kind and ut and abs((t - ut).total_seconds()) <= minutes * 60:
            return u
    return None


def _user_rain_before(lr, t, minutes=USER_SAME_EVENT_MIN):
    """הדיווח "גשם" האחרון שלך עד minutes לפני t, אם לא דיווחת "יבש" אחריו. אחרת None"""
    for u in reversed(lr.get("user", [])):
        if u.get("undone"):
            continue
        ut = parse_ts(u.get("t"))
        if not ut or ut > t:
            continue
        if t - ut > timedelta(minutes=minutes):
            return None
        if u.get("kind") == "dry":
            return None
        if u.get("kind") == "rain":
            return u
    return None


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


def _repair_lull(state, lr):
    """30.11: "גשם" ב-20:03 אחרי "גשם" ב-19:34 והפוגה נספר כהמשך. מחשב אותו מחדש כהתחלת גשם חדשה"""
    fixed = []
    alerts = [parse_ts(x.get("t")) for x in state.get("alerts", [])]
    for i, u in enumerate(lr.get("user", [])):
        ut, pt = parse_ts(u.get("t")), parse_ts(u.get("same_as"))
        if u.get("kind") != "rain" or ut is None or pt is None or ut - pt <= timedelta(minutes=USER_CONTINUE_MIN):
            continue
        if any(ut <= (parse_ts(ev.get("onset")) or ut) for ev in lr["events"]):
            continue        # כבר יש אירוע מאוחר יותר - לא מכניסים אירוע באמצע ההיסטוריה
        u.pop("same_as", None)
        ev = _evaluate(lr, ut, [a for a in alerts if a and a <= ut], now_alert_times(state), rep=True)
        ev["by"] = "user"
        fixed.append(f"גשם חדש {u['t'][11:16]}")
    return fixed


def _repair_leads(state, lr):
    """30.11: הגשם של 20:03 קיבל "התראה 41 דקות לפני" מההתראה של הגשם הקודם. מחשב מחדש"""
    fixed = []
    alerts = [parse_ts(x.get("t")) for x in state.get("alerts", [])]
    events = lr.get("events", [])
    for i, ev in enumerate(events):
        on = parse_ts(ev.get("onset"))
        if on is None or ev.get("alert_lead") is None:
            continue
        ok = _alerts_for({"events": events[:i]}, on, alerts, now_alert_times(state))
        lead = round((on - min(ok)).total_seconds() / 60.0) if ok else None
        if lead != ev["alert_lead"]:
            ev["alert_lead"] = lead
            if lead is None:
                lr["misses"] = lr.get("misses", 0) + 1
            if lr.get("last_event") and lr["last_event"].get("onset") == ev["onset"]:
                lr["last_event"]["alert_lead"] = lead
            fixed.append(f"התראה לגשם {ev['onset'][11:16]}")
    return fixed


def _repair_undo(state):
    t = parse_ts(UNDO_2330)
    if undo_report(state, t + timedelta(minutes=1), UNDO_2330) == "undone":
        return ["ביטול 'גשם' 23:53"]
    return []


def repair(state):
    """29.11: מתקן פעם אחת מצב שנשמר לפני התיקון:
    - אירוע כפול: "גשם" שני שלך עד 90 דקות אחרי הקודם, בלי "יבש" ביניהם, נספר כהתחלת גשם חדשה
      (פספוס שני ודגימות שגויות). האירוע הכפול והדגימות שלו נמחקים, והכיול מחושב מחדש.
    - "יבש" שלך באמצע סערה (ירד אצלך בשעה וחצי שלפני) שנספר כהתראת שווא.
    מחזיר תיאור קצר, או None אם לא היה מה לתקן"""
    lr = state.get("learn")
    if not lr or (lr.get("repaired") or 0) >= 5:
        return None
    lr = _learn(state)
    if (lr.get("repaired") or 0) >= 1:
        done = lr["repaired"]
        lr["repaired"] = 5
        fixed = _repair_lull(state, lr) if done < 2 else []
        fixed += _repair_leads(state, lr) if done < 3 else []
        fixed += _repair_undo(state) if done < 4 else []
        fixed += _repair_leads(state, lr)      # 1.12: "יורד גשם" (00:03) לא נספרת כהתראה מראש
        return ", ".join(dict.fromkeys(fixed)) or None
    lr["repaired"] = 5
    fixed, kept = [], []
    for ev in lr["events"]:
        on = parse_ts(ev.get("onset"))
        prev = kept[-1] if kept else None
        pon = parse_ts(prev.get("onset")) if prev else None
        dry_between = any(u.get("kind") == "dry" and parse_ts(u.get("t")) and pon <= parse_ts(u["t"]) <= on
                          for u in lr["user"]) if (on and pon) else True
        if (prev and ev.get("by") == "user" and prev.get("by") == "user" and not dry_between
                and timedelta(0) < on - pon <= timedelta(minutes=USER_SAME_EVENT_MIN)):
            if ev.get("alert_lead") is None and lr["misses"] > 0:
                lr["misses"] -= 1
            lr["samples"] = [x for x in lr["samples"] if not (
                parse_ts(x.get("m")) and abs((parse_ts(x["m"]) + timedelta(minutes=x["obs"]) - on).total_seconds()) < 90)]
            fixed.append(f"אירוע כפול {ev['onset'][11:16]}")
            continue
        kept.append(ev)
    if len(kept) != len(lr["events"]):
        lr["events"] = kept
        lr["last_event"] = dict(kept[-1]) if kept else None
        if lr.get("reported") and kept:
            lr["reported"] = kept[-1]["onset"]
        _refit(lr, update_spread=False)
    alerts = [parse_ts(x.get("t")) for x in state.get("alerts", [])]
    for i, u in enumerate(lr["user"]):
        ut = parse_ts(u.get("t"))
        if (u.get("kind") == "dry" and ut and not u.get("paused") and lr.get("user_false", 0) > 0
                and any(x and timedelta(0) <= ut - x <= timedelta(minutes=60) for x in alerts)
                and _user_rain_before({"user": lr["user"][:i]}, ut) is not None):
            lr["user_false"] -= 1
            u["paused"] = True
            fixed.append(f"'יבש' באמצע סערה {u['t'][11:16]}")
    fixed += _repair_lull(state, lr)
    fixed += _repair_leads(state, lr)
    fixed += _repair_undo(state)
    return ", ".join(fixed) or None


def user_report(state, kind, t, alert_times=()):
    """דיווח שלך: "rain" (התחיל לרדת אצלי) או "dry" (לא יורד אצלי). מחזיר תיאור קצר למה שנעשה.
    rain: אם המכ"ם עוד לא ראה גשם אצלך, זו התחלת הגשם לכל דבר (החיזויים נבדקים מול השעה שלך).
          אם המכ"ם כבר ראה, נרשם ההפרש בין המכ"ם למציאות.
    dry:  נספר כהתראת שווא אם הייתה התראה בשעה האחרונה"""
    lr = _learn(state)
    entry = {"t": t.isoformat(timespec="seconds"), "kind": kind}
    prev_rain = _user_rain_before(lr, t)
    lr["user"] = (lr["user"] + [entry])[-100:]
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


UNDO_MAX_H = 12
UNDO_2330 = "2026-11-30T23:53:50+02:00"    # 30.11: "גשם" על ענן קטן וזניח, ביקשת למחוק


def undo_report(state, t, target=None):
    """30.11: ביטול דיווח שלך ("בטל" בטלגרם). מבטל את הדיווח האחרון (או את target) עד UNDO_MAX_H שעות
    לפני t: הדיווח נשאר ברשימה עם undone, ואם הוא פתח גשם - האירוע, הפספוס, הדגימות שלו ורוחב הטווח
    שהוא שינה חוזרים למה שהיו. מחזיר undone או nothing"""
    lr = _learn(state)
    u = None
    for x in reversed(lr["user"]):
        xt = parse_ts(x.get("t"))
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
    idx = [i for i, e in enumerate(lr["events"]) if e.get("onset") == on and e.get("by") == "user"]
    if not idx:
        return "undone"
    _undo_event(state, lr, ut, idx[-1])
    _promote_after(state, lr, u["t"])
    return "undone"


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
    lr["samples"] = [x for x in lr["samples"] if not (
        parse_ts(x.get("m")) and abs((parse_ts(x["m"]) + timedelta(minutes=x["obs"]) - ut).total_seconds()) < 90)]
    sys_p = lr["params"].setdefault("system", {})
    if ev.get("spread") and abs(float(sys_p.get("spread", 0)) - ev["spread"][1]) < 1e-3:
        sys_p["spread"] = ev["spread"][0]       # רק אם שום אירוע אחר לא שינה אותו מאז
    _refit(lr, update_spread=False)
    lr["last_event"] = dict(lr["events"][-1]) if lr["events"] else None
    if lr.get("reported") == ev["onset"]:
        lr["reported"] = lr["last_event"]["onset"] if lr["last_event"] else None


# ------------------------------------------------------------------ סיכום וגיבוי

def _alert_sample(lr, ev):
    """הדגימה של ההתראה (מוקדמת/מיידית) שנשלחה לפני הגשם הזה, אם יש"""
    on = parse_ts(ev.get("onset"))
    best = None
    for x in lr.get("samples", []):
        made = parse_ts(x.get("m"))
        if (on and made and x.get("alert") in ("early", "imminent")
                and abs((made + timedelta(minutes=x["obs"]) - on).total_seconds()) < 90):
            best = best or x
    return best


def summary_lines(state):
    """שורות לסיכום אחרי אירוע (בהודעת "הגשם נגמר"). 30.11: כל הגלים מאז הסיכום הקודם, לא רק האחרון,
    ושורה על ההתראה שנשלחה בפועל (ולא רק על החיזויים הפנימיים)"""
    lr = state.get("learn") or {}
    ev = lr.get("last_event")
    if not ev or lr.get("reported") == ev["onset"]:
        return []
    rep = lr.get("reported") or ""
    evs = [e for e in lr.get("events", []) if e.get("onset", "") > rep] or [ev]
    lines = ["", "📊 <b>מה למדנו מהאירוע</b>"]
    cards = card_lines(lr, rep[:16])
    lines += cards           # 3.5 ל1: כרטיס ציון לכל גל (במקום שורת "ההתראה יצאה X דק' לפני")
    for e in (evs if not cards else []):
        at = e["onset"][11:16] if len(evs) > 1 else ""
        pre = f"גשם {at}: " if at else ""
        if e.get("alert_lead") is not None:
            line = f"• {pre}ההתראה יצאה {e['alert_lead']} דק' לפני שהגשם התחיל אצלך"
            a = _alert_sample(lr, e)
            if a:
                line += (", והגשם הגיע בתוך הטווח שנמסר" if a.get("inside") else
                         f" (נחזה בעוד {a['pred']} דק', הגיע אחרי {a['obs']:.0f})")
            lines.append(line)
        else:
            lines.append(f"• {pre}הגשם התחיל בלי התראה מוקדמת (נרשם כפספוס)")
    samples = [e for e in evs if e.get("abs_err_med") is not None]
    if samples:
        e = samples[-1] if len(samples) == 1 else None
        if e:
            side = "מוקדם" if e["err_med"] < 0 else "מאוחר"
            lines.append(f"• כל החיזויים של הבוט (גם כאלה שלא נשלחו): טעות חציונית {e['abs_err_med']:.0f} דק'"
                         + (f", הגשם הגיע {side} מהם" if abs(e["err_med"]) >= 2 else "")
                         + (f", {int(round(e['inside'] * 100))}% בטווח" if e.get("inside") is not None else ""))
        else:
            ins = [e["inside"] for e in samples if e.get("inside") is not None]
            lines.append(f"• כל החיזויים של הבוט (גם כאלה שלא נשלחו): טעות חציונית "
                         f"{statistics.median([e['abs_err_med'] for e in samples]):.0f} דק'"
                         + (f", {int(round(statistics.mean(ins) * 100))}% בטווח" if ins else ""))
    s0, s1 = evs[0]["scale"][0], evs[-1]["scale"][1]
    if abs(s1 - s0) >= 0.01:
        lines.append(f"• כיול זמני ההגעה עודכן: {s0:.2f} ← {s1:.2f}")
    names = {"nearby_dbz": ("סף \"גשם באזור\"", " dBZ"), "solo_p": ("סף החיזוי לנקודה", "")}
    for ch in ((lr.get("thr") or {}).get("changes") or []):
        if ch.get("t", "") >= evs[0]["onset"] and ch["k"] in names:
            name, unit = names[ch["k"]]
            fmt = (lambda v: f"{v:.0f}{unit}") if ch["k"] == "nearby_dbz" else (lambda v: f"{round(v * 100)}%")
            lines.append(f"• {name} עודכן: {fmt(ch['from'])} ← {fmt(ch['to'])}")
    if lr.get("false_alarms") or lr.get("misses"):
        lines.append(f"• התראות שווא העונה: {lr.get('false_alarms', 0)} · פספוסים: {lr.get('misses', 0)}")
    return lines


def mark_reported(state):
    lr = state.get("learn") or {}
    if lr.get("last_event"):
        lr["reported"] = lr["last_event"]["onset"]


BACKUP_KEYS = ("params", "samples", "events", "false_alarms", "misses", "verify", "user", "user_false", "cards",
               "spread_vote", "repaired", "reported")


def public(state):
    """הגיבוי של כל מה שנלמד (וגם מה שהדשבורד מציג), בלי החיזויים הממתינים. 5.0: עד 4.2 הגיבוי שפורסם היה בלי
    cards, spread_vote ו-repaired, אז אחרי מחיקת ה-cache הם היו אובדים, ותיקוני נובמבר היו רצים שוב"""
    lr = state.get("learn")
    if not lr:
        return None
    out = {k: lr.get(k) for k in BACKUP_KEYS}
    if lr.get("thr"):
        from . import thresholds
        out["thr"] = thresholds.public(state)
    return out


def restore_from_status(state, path):
    """אם הלמידה חסרה במצב (cache נמחק), משחזרים אותה מ-status.json שפורסם"""
    if (state.get("learn") or {}).get("params"):
        return False
    try:
        with open(path) as f:
            saved = json.load(f).get("learning")
    except (OSError, ValueError, AttributeError):
        return False
    if not isinstance(saved, dict) or not saved.get("params"):
        return False
    lr = _learn(state)
    for k in BACKUP_KEYS:
        if saved.get(k) is not None:
            lr[k] = saved[k]
    lr.setdefault("repaired", 5)       # גיבוי של 4.2 ומטה: הנתונים שפורסמו כבר תוקנו
    if saved.get("thr"):
        from . import thresholds
        thresholds.restore(state, saved["thr"])
        lr["thr"]["last_onset"] = (saved.get("events") or [{}])[-1].get("onset")
    return True
