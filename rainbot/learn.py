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

המצב נשמר ב-state.json, ומגובה במסד הפרטי (storage.backup), כך שאם ה-cache של GitHub נמחק, הלמידה משוחזרת משם
(restore).
"""
import statistics
from datetime import timedelta

import numpy as np

from . import verify
from .cards import _card_onset, _close_wave, card_lines, mark_reported, summary_lines, wave_note  # noqa: F401
from .config import (CELL_EDGE_ETA, ETA_SEED_BUCKETS, IMMINENT_MIN, LIGHT_USER_KEEP, LEARN_BUCKET_PRIOR_N, LEARN_BUCKETS, LEARN_DRY_MIN,
                     LEARN_FALSE_AFTER_MIN, LEARN_MATCH_MIN, LEARN_MAX_SAMPLES, LEARN_MIN_SAMPLES, LEARN_PRIOR_N,
                     LEARN_ROT_PRIOR_N, LEARN_ROT_RANGE, LEARN_SCALE_RANGE, LEARN_SEED, LEARN_SPREAD_RANGE,
                     LEARN_WINDOW_MIN, NC_HIT_KM, NC_MIN_P, ONSET_CONFIRM_MIN, ONSET_KM, SPREAD_DAYS,
                     SPREAD_MAX_LEAD_MIN, THRESH_DBZ, USER_CONTINUE_MIN, VERIFY_WEIGHT)
from .learn_state import _learn, _recent_user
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


def _errors(samples):
    """כמה טעו החיזויים של אירוע אחד"""
    errs = [s["err"] for s in samples if 10 <= s["pred"] <= 60]
    return {"n": len(samples), "err_med": round(statistics.median(errs), 1) if errs else None,
            "abs_err_med": round(statistics.median([abs(e) for e in errs]), 1) if errs else None,
            "inside": round(float(np.mean([s["inside"] for s in samples])), 2) if samples else None}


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
                        "lo": x["lo"], "hi": x["hi"],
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
    ev = {"onset": onset.isoformat(timespec="minutes"), **_errors(samples),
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


# ------------------------------------------------------------------ למידה מכל פריים (verify.py)

def verify_step(state, raw, radar_time, motion):
    """אימות התנועה של לפני 30 דקות מול הפריים הנוכחי. מחזיר את הדגימה (או None)"""
    lr = _learn(state)
    sample = verify.step(lr, raw, radar_time, motion)
    if sample:
        _refit(lr, update_spread=False)
    return sample


# ------------------------------------------------------------------ גיבוי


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


def light(state):
    """5.0: מה שהאתר מציג מהלמידה: הדיווחים, הכיול שמוחל בפועל, והספים"""
    lr = state.get("learn")
    if not lr:
        return None
    from . import thresholds
    lead = {name: lo for lo, _hi, name in LEARN_BUCKETS}
    ps = params(state)
    applied = {"system": {b: round(blend_scale(state, m), 2) for b, m in lead.items()},
               "cell": {b: round(scale_for(ps["cell"], m), 2) for b, m in lead.items()}}
    return {"user": _shown(lr.get("user") or []), "applied": applied, "thr": thresholds.current(state)}


def _shown(user):
    """הדיווחים לתצוגה. לחיצות מהאתר הציבורי (5.7) על אותו גשם הן שורה אחת: n = כמה, last = מתי האחרונה"""
    out, web = [], None
    for u in user:
        if u.get("undone"):
            continue
        if u.get("pub") and web and parse_ts(u["t"]) - parse_ts(web["last"]) <= timedelta(minutes=USER_CONTINUE_MIN):
            web.update(n=web["n"] + 1, last=u["t"])
            continue
        out.append({k: u[k] for k in ("t", "kind", "src", "radar_lag", "pub") if u.get(k) is not None})
        if u.get("pub"):
            web = out[-1]
            web.update(n=1, last=u["t"])
    return out[-LIGHT_USER_KEEP:]


def missing(state):
    """אין מה שנלמד: ה-cache של GitHub נמחק"""
    return not (state.get("learn") or {}).get("params")


def restore(state, pub):
    """אם הלמידה חסרה במצב, משחזרים אותה מהגיבוי (storage.backup)"""
    saved = pub.get("learning") if isinstance(pub, dict) else None
    if not missing(state) or not isinstance(saved, dict) or not saved.get("params"):
        return False
    if isinstance(pub.get("season"), dict) and pub["season"].get("messages") is not None:
        state.setdefault("season", pub["season"])
    if isinstance(pub.get("mem"), dict):
        state.setdefault("mem", pub["mem"])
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


from .reports import undo_report, user_report  # noqa: E402,F401 - בסוף: reports משתמש בפונקציות שלמעלה
