"""3.5: יציבות החיזוי בין פריימים.

1. סינון מהירות חריגה: ב-4.12 (גל 24) פריים אחד נתן 65 קמ"ש כשהפריימים סביבו היו 30-40, וזמן ההגעה
   התקצר בהתאם. מהירות שגבוהה פי 1.5+ מהחציון של הפריימים הקודמים לא נלקחת כמו שהיא: זמן ההגעה
   מחושב לפי המהירות הרגילה (הזמן ארוך פי היחס), והפריים מסומן כלא ודאי (לא נכנס ללמידת רוחב הטווח).
   אם המהירות החדשה נשארת 3 פריימים, היא כבר החציון ומתקבלת.
2. "זמן הגעה לא ברור": ב-4.12 בין 05:48 ל-07:37 החזית עמדה 5-8 ק"מ מהבית וזמן ההגעה קפץ
   44/49/10/49/22/47/14/49/80/53 דק'. כש-3 החיזויים האחרונים רחוקים זה מזה ביותר מ-20 דקות, ההודעה
   אומרת "לא ברור, כנראה בין X ל-Y" ולא נותנת מספר אחד שישתנה בפריים הבא.

state["stab"] = {"speeds": [[radar_iso, speed]], "arr": [[radar_iso, arrival_iso]], "unclear": bool, "seen": iso}
"""
import statistics
from datetime import timedelta

from .config import (IMMINENT_MIN, SPEED_OUTLIER_MIN_KMH, SPEED_OUTLIER_RATIO, UNCLEAR_CLEAR_MIN, UNCLEAR_FRAMES,
                     UNCLEAR_SPREAD_MIN)
from .storage import parse_ts

APPROACH = ("early", "imminent")
HIST_MIN = 30        # היסטוריה של חצי שעה בזמני הפריימים


def arrival(res, radar_time):
    """זמן ההגעה (החציון) בשעון, לפי זמן הפריים. None כשאין זמן הגעה"""
    if res.get("stage") not in APPROACH or not res.get("eta") or res.get("nearby"):
        return None
    mid = res.get("eta_mid")
    if mid is None:
        mid = sum(res["eta"]) / 2.0
    return radar_time + timedelta(minutes=float(mid))


def _recent(rows, radar_time):
    out = []
    for iso, v in rows:
        t = parse_ts(iso)
        if t is not None and timedelta(0) <= radar_time - t <= timedelta(minutes=HIST_MIN):
            out.append([iso, v])
    return out


def _apply_factor(res, f, speed, med):
    if res.get("eta") and res.get("stage") in APPROACH and not res.get("nearby"):
        res["eta_outlier"] = res["eta"]
        res["eta"] = tuple(int(round(x * f)) for x in res["eta"])
        if res.get("eta_mid") is not None:
            res["eta_mid"] = int(round(res["eta_mid"] * f))
            res["stage"] = "imminent" if res["eta_mid"] <= IMMINENT_MIN else "early"
    res["speed_outlier"] = [round(speed), round(med)]


def _speed_filter(st, res, radar_time, iso):
    """מחזיר [פקטור, מהירות, חציון] כשהמהירות חריגה, אחרת None"""
    m = res.get("motion")
    if not m or (res.get("src") or "system") != "system":
        return None
    speed = float(m.get("speed") or 0.0)
    prev = [float(v) for t, v in _recent(st["speeds"], radar_time) if t != iso][-3:]
    st["speeds"] = (_recent(st["speeds"], radar_time) + [[iso, round(speed, 1)]])[-6:]
    if len(prev) < 2 or speed <= 0:
        return None
    med = statistics.median(prev)
    if med <= 0 or speed < med * SPEED_OUTLIER_RATIO or speed - med < SPEED_OUTLIER_MIN_KMH:
        return None
    return [round(speed / med, 3), speed, med]


def _jumping(last):
    """הלוך ושוב: הכיוון מתהפך (מקדים ואז מתעכב, או להפך), ולא חוזר לאותו מקום. שינוי עקבי לכיוון אחד
    (הגשם מאט) הוא עדכון רגיל, וקפיצה של פריים אחד שחוזרת למקום היא רעש של פריים אחד"""
    a, b, c = ((x - last[0]).total_seconds() / 60.0 for x in last)
    d1, d2 = b - a, c - b
    return d1 * d2 < 0 and min(abs(d1), abs(d2)) >= 8 and abs(c - a) > 8


def track(state, res, radar_time):
    """פעם אחת לכל פריים, אחרי הכיול: מסנן מהירות חריגה ומסמן res["unclear"] = (מוקדם, מאוחר) בשעון"""
    st = state.setdefault("stab", {"speeds": [], "arr": []})
    st.setdefault("speeds", [])
    st.setdefault("arr", [])
    iso = radar_time.isoformat(timespec="seconds")
    if st.get("seen") != iso:
        st["seen"] = iso
        st["outlier"] = _speed_filter(st, res, radar_time, iso)
    if st.get("outlier") and res.get("motion") and (res.get("src") or "system") == "system":
        _apply_factor(res, *st["outlier"])      # גם בריצה כפולה על אותו פריים: אותה החלטה
    arr = arrival(res, radar_time)
    rows = [x for x in _recent(st["arr"], radar_time) if x[0] != iso]
    if arr is not None:
        rows.append([iso, arr.isoformat(timespec="seconds")])
    st["arr"] = rows[-6:]
    last = [parse_ts(v) for _, v in st["arr"][-UNCLEAR_FRAMES:]]
    if arr is None or len(last) < UNCLEAR_FRAMES:
        if arr is None and not st["arr"]:
            st["unclear"] = False
        return None
    spread = (max(last) - min(last)).total_seconds() / 60.0
    if spread > UNCLEAR_SPREAD_MIN and _jumping(last):
        st["unclear"] = True
    elif spread <= UNCLEAR_CLEAR_MIN:
        st["unclear"] = False
    if st.get("unclear"):
        res["unclear"] = (min(last), max(last))
        return res["unclear"]
    return None
