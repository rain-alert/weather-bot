"""4.0: ביטחון בזמן ההגעה - גבוה / בינוני / נמוך, לכל חיזוי.

"ודאות" שבהודעה (הציון 0-3) אומרת אם יירד גשם. הביטחון כאן אומר כמה אפשר לסמוך על הזמן. הוא נבנה מגורמים
שאפשר לבדוק, וכל גורם שחסר מוריד דרגה:
  age        הפריים ישן מ-14 דקות (מכ"ם השירות מגיע באיחור של 7-10 דקות; יותר מזה = עיכוב חריג)
  backup     הניתוח נעשה על RainViewer (גיבוי)
  motion     תנועה לא עקבית או באיכות נמוכה (במערכות), או מסלול תא של פחות מ-3 פריימים
  disagree   הדיסקה לאורך התנועה והחיזוי לנקודה רחוקים זה מזה (יותר מ-max(10, 35%) דקות)
  nowcast    החיזוי לנקודה נותן פחות מ-50% שהגשם יגיע ממש אלינו (במערכות)
  far        הגשם רחוק מ-45 דקות
  jumpy      זמן ההגעה קפץ בין פריימים, או מהירות חריגה
0 גורמים = גבוה, 1 = בינוני, 2+ = נמוך. בביטחון נמוך הטווח שבהודעה רחב יותר.
הבדיקה שהדרגות כנות: בבדיקה לאחור, הטעות החציונית בדרגה "גבוה" צריכה להיות קטנה מזו של "בינוני" ו"נמוך".
"""
from .config import CONF_AGE_MIN, EARLY_MIN

LEVELS = ("high", "medium", "low")
WORD = {"high": "ביטחון גבוה בזמן", "medium": "ביטחון בינוני בזמן", "low": "ביטחון נמוך בזמן"}


def assess(res, age_min=0.0, src_name="ims"):
    """מחזיר {"level", "why": [גורמים]} או None כשאין זמן הגעה"""
    if res.get("stage") not in ("early", "imminent") or not res.get("eta") or res.get("nearby"):
        return None
    why = []
    if (age_min or 0) > CONF_AGE_MIN:
        why.append("age")
    if src_name and src_name != "ims":
        why.append("backup")
    if res.get("src") == "cell":
        c = res.get("cell") or {}
        if (c.get("n") or 0) < 3 and not c.get("popup"):
            why.append("motion")
    else:
        m = res.get("motion") or {}
        if not (m.get("consistent") and (m.get("quality") or 0) >= 0.4):
            why.append("motion")
        nc = res.get("nowcast") or {}
        de = res.get("eta_disc") or res.get("eta_raw") or res.get("eta")
        if nc.get("eta_mid") is not None and de:
            d_mid = (de[0] + de[1]) / 2.0
            gap = abs(d_mid - float(nc["eta_mid"]))
            if gap > max(10.0, 0.35 * max(d_mid, nc["eta_mid"])):
                why.append("disagree")
        if nc and (nc.get("p") or 0) < 0.5:
            why.append("nowcast")
    left = res.get("eta_now")
    if left is None and res.get("eta_mid") is not None:
        left = res["eta_mid"] - (age_min or 0)
    if left is not None and left > EARLY_MIN:
        why.append("far")
    if res.get("unclear") or res.get("speed_outlier"):
        why.append("jumpy")
    level = LEVELS[min(len(why), 2)]
    return {"level": level, "why": why}
