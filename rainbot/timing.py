"""4.0: זמן אמת. כל החיזוי מחושב מזמן הפריים (זמן המדידה), אבל ההחלטות נעשות לפי הזמן שנשאר מעכשיו.

מכ"ם השירות מגיע באיחור של 7-15 דקות. עד 3.6 השלב (מוקדמת עד 45 דק', מיידית עד 20) נקבע לפי זמן ההגעה
מזמן הפריים. כשהפריים בן 12 דקות, "בעוד 30 דקות מהפריים" הוא בעצם "בעוד 18 דקות מעכשיו", והבוט שלח "מוקדמת"
עם "בעוד ~18 דק'" בגוף ההודעה, או חיכה עוד פריים ל"מיידית". כאן השלב נקבע לפי eta_mid - age.

מה לא משתנה: שיטת החיזוי (דיסקה + חיזוי לנקודה + כיול), "יורד גשם" (רק מה שהמכ"ם רואה מעל הבית),
"גשם באזור", ותאים שנוצרים במקום.
"""
from .config import EARLY_MIN, IMMINENT_MIN, MAX_FRAME_AGE_MIN, WATCH_MIN_SCORE


def eta_now(res, age_min):
    """זמן ההגעה (חציון) בדקות מעכשיו, או None"""
    mid = res.get("eta_mid")
    if mid is None and res.get("eta"):
        mid = sum(res["eta"]) / 2.0
    return None if mid is None else float(mid) - float(age_min or 0.0)


def apply_age(res, age_min):
    """מעדכן את השלב לפי הזמן שנשאר מעכשיו. מחזיר res"""
    age = max(0.0, float(age_min or 0.0))
    res["age_min"] = round(age, 1)
    if age > MAX_FRAME_AGE_MIN:
        return res          # פריים ישן מדי (בבוט החי הוא נפסל קודם; כאן רק הגנה)
    if res.get("nearby") or (res.get("cell") or {}).get("popup") or res.get("cell_not_over"):
        return res
    st = res.get("stage")
    if st in ("early", "imminent"):
        left = eta_now(res, age)
        if left is not None:
            res["eta_now"] = round(left, 1)
            new = "imminent" if left <= IMMINENT_MIN else "early"
            if new != st:
                res["stage_frame"] = st
                res["stage"] = new
        return res
    w = res.get("watch")
    if st is None and w and w.get("eta_mid") is not None and not w.get("from_early"):
        left = float(w["eta_mid"]) - age
        # מערכת שהייתה "45-90 דקות" מזמן הפריים, ומעכשיו היא כבר בתוך 45 דקות: מועמדת למוקדמת רגילה,
        # עם אותם תנאי ודאות כמו כל מוקדמת (הציון של המערכת, בלי הנחות)
        if left <= EARLY_MIN and w.get("score", 0) >= WATCH_MIN_SCORE:
            res.update(stage="imminent" if left <= IMMINENT_MIN else "early", eta=w["eta"], eta_mid=w["eta_mid"],
                       score=w["score"], checks=w.get("checks") or {}, peak_dbz=w.get("peak_dbz"),
                       front_km=w.get("front_km"), cluster_km2=w.get("cluster_km2"), src="system",
                       stage_frame="watch", eta_now=round(left, 1))
            res["watch"] = None
    return res
