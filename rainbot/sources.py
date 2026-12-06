"""4.0: שכבת המקורות - לכל מקור תפקיד מוגדר, ואמינות לפי גיל, זמינות וביצועי עבר.

תפקידים:
  ims        מכ"ם השירות המטאורולוגי. המקור הראשי לכל ההחלטות (תנועה, זמן הגעה, "יורד גשם").
  rainviewer גיבוי בלבד. משמש רק כשמכ"ם השירות לא זמין או ישן מ-IMS_BACKUP_AGE_MIN דקות. כשמכ"ם השירות
             עדכני, RainViewer לא יכול לקבוע "יורד גשם" ולא להחזיק את הבוט במצב "יורד גשם".
             בלוגים 2-6.12: כל "יורד גשם" שנקבע לפי RainViewer כשמכ"ם השירות היה עדכני היה שגוי
             (3.12 20:20, 3.12 21:42, 4.12 04:10, 6.12 00:10), וב-6.12 20:35-20:45 הוא החזיק "יורד גשם"
             כשהגשם היה 5-8 ק"מ מכאן (בבית 0 dBZ), ולכן "גשם חזק בעוד דקות" לפני 20:51 לא נשלח.
  forecast   תחזית המודלים (Open-Meteo): דעה שנייה בלבד, אף פעם לא מתריעה לבד.
  gauge      מד הגשם בבית דגן (רק עם IMS_TOKEN).
  users      הדיווחים שלך ושל המשפחה: האמת שהלמידה נשענת עליה.

גיל הנתון: זמן המדידה הוא זמן הפריים (forecast_time בקובץ של השירות), לא זמן ההורדה. מכ"ם השירות מתפרסם
~7 דקות אחרי זמן המדידה (חציון 7.2, 90% עד 10.5 דקות, בלוגים 1-6.12), ובזמן הניתוח הנתון בן ~10 דקות בממוצע.
מכאן שכל זמן הגעה מחושב מזמן הפריים, וההחלטות (מוקדמת / מיידית) נעשות לפי הזמן שנשאר מעכשיו (timing.py).

state["sources"] = {name: {"n", "ok", "lag", "last_ok", "agree"}} - זמינות (ממוצע נע), גיל ממוצע בזמן הקבלה,
ובשביל RainViewer: כמה פעמים הוא הסכים עם מכ"ם השירות על "גשם מעל הבית" כששניהם עדכניים.
"""
from .config import IMS_BACKUP_AGE_MIN, SOURCE_EMA

ROLES = {"ims": "primary", "rainviewer": "backup", "forecast": "advisory", "gauge": "advisory", "users": "truth"}


def fresh(d, max_age=IMS_BACKUP_AGE_MIN):
    """תוצאה תקינה של מקור (מ-_quick_diag) שגילה עד max_age דקות"""
    return bool(d and not d.get("err") and d.get("age") is not None and d["age"] <= max_age)


def ims_fresh(cmp):
    return fresh((cmp or {}).get("ims"))


def backup_allowed(cmp):
    """RainViewer מותר כמקור לגשם מעל הבית רק כשמכ"ם השירות לא זמין / ישן"""
    return not ims_fresh(cmp)


def choose(got_ok, cmp, primary="ims"):
    """איזה מכ"ם ינותח: הראשי כל עוד הוא תקין ולא ישן מ-IMS_BACKUP_AGE_MIN; אחרת הגיבוי.
    got_ok: שמות המקורות שהורדו בהצלחה. מחזיר שם או None"""
    if primary in got_ok and fresh((cmp or {}).get(primary)):
        return primary
    others = [k for k in got_ok if k != primary]
    if others:
        best = min(others, key=lambda k: (cmp.get(k) or {}).get("age", 1e9))
        # הגיבוי רק אם הוא באמת עדכני יותר
        if primary not in got_ok or (cmp[best].get("age", 1e9) < (cmp.get(primary) or {}).get("age", 1e9)):
            return best
    return primary if primary in got_ok else None


def track(state, cmp, used):
    """מעדכן את סטטיסטיקת המקורות (פעם בריצה)"""
    if not cmp:
        return None
    st = state.setdefault("sources", {})
    a = SOURCE_EMA
    for name, d in cmp.items():
        s = st.setdefault(name, {"n": 0, "ok": 1.0, "lag": None, "agree": None})
        ok = bool(d and not d.get("err"))
        s["n"] = s.get("n", 0) + 1
        s["ok"] = round((1 - a) * s.get("ok", 1.0) + a * (1.0 if ok else 0.0), 4)
        if ok and d.get("age") is not None:
            s["lag"] = round(d["age"] if s.get("lag") is None else (1 - a) * s["lag"] + a * d["age"], 2)
            s["last_ok"] = d.get("ft")
        s["role"] = ROLES.get(name)
    i, r = cmp.get("ims"), cmp.get("rainviewer")
    if fresh(i) and fresh(r):
        s = st["rainviewer"]
        same = 1.0 if bool(i.get("at")) == bool(r.get("at")) else 0.0
        s["agree"] = round(same if s.get("agree") is None else (1 - a) * s["agree"] + a * same, 4)
    st["used"] = used
    return st


def public(state):
    """לדשבורד: תפקיד, זמינות, גיל ממוצע, והסכמה"""
    out = {}
    for name, s in (state.get("sources") or {}).items():
        if not isinstance(s, dict):
            continue
        out[name] = {"role": s.get("role"), "ok": s.get("ok"), "lag": s.get("lag"), "agree": s.get("agree")}
    return out
