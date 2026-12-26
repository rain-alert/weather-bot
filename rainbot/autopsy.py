"""5.1: תחקיר אוטומטי. למה האירוע הזה הלך טוב או רע, ומה כתוב על זה ב"הגשם נגמר" ובאתר.

הסיבות נקבעות רק ממה שהבוט ראה ואמר לפני האירוע:
  good     ההתראה יצאה והשעה טעתה בעד 10 דקות        untimed  ההתראה יצאה בלי שעה ("גשם באזור")
  slowed   הגשם האט בדרך                                stalled  בשעה שנאמרה הגשם כבר היה קרוב, אבל לא הגיע
  faster   הגשם הגיע מוקדם מהנאמר                       popup    פספוס: אף חיזוי לא ראה אותו חצי שעה עד שעה לפני
  unsent   פספוס: החיזוי ראה, ולא נשלחה הודעה            no_data  חסרו תמונות מכ"ם
  passed   שווא: הגשם עבר ליד הבית                      faded    שווא: הגשם נחלש לפני שהגיע
"""
from collections import Counter
from datetime import timedelta

from .config import BAD_ERR_MIN

CLOSE_KM = 10.0
SEEN_P = 0.30
WORDS = {
    "good": "ההתראה והשעה היו נכונות", "untimed": "ההתראה יצאה בזמן, בלי שעה מדויקת",
    "slowed": "הגשם האט בדרך והגיע אחרי השעה שנאמרה", "stalled": "הגשם כבר היה קרוב, אבל התעכב עד שהגיע",
    "faster": "הגשם הגיע מוקדם מהשעה שנאמרה", "popup": "הגשם נוצר קרוב, והחיזוי לא ראה אותו מראש",
    "unsent": "החיזוי ראה את הגשם, אבל לא נשלחה התראה", "no_data": "חסרו תמונות מכ\"ם לפני הגשם",
    "passed": "הגשם עבר ליד הגבעה ולא ירד כאן", "faded": "הגשם נחלש לפני שהגיע"}
OK = ("good", "untimed")


def frames(rows):
    """שורה אחת לכל תמונת מכ"ם, הראשונה שניתחה אותה"""
    out = {}
    for r in rows:
        out.setdefault(r["radar"], r)
    return list(out.values())


def wave_cause(before, card):
    """before: השורות מ-90 הדקות שלפני הגשם, עם "_t" (זמן התמונה). card: הכרטיס של המדד הרשמי"""
    t, fr = card["_t"], frames(before)
    if len(fr) < 4:
        return "no_data"
    mins = lambda r: (t - r["_t"]).total_seconds() / 60
    if card["lead"] is None:
        mid = [r for r in fr if 25 <= mins(r) <= 65]
        if not mid:
            return "no_data"
        return "unsent" if max((r.get("nc") or {}).get("p") or 0.0 for r in mid) >= SEEN_P else "popup"
    err = card.get("err1")
    if err is None:
        return "untimed"
    if abs(err) <= BAD_ERR_MIN:
        return "good"
    if err < 0:
        return "faster"
    then = min(fr, key=lambda r: abs(mins(r) - err))        # מה המכ"ם הראה בשעה שבה הגשם היה אמור להגיע
    near = then.get("nearest15_km")
    return "stalled" if near is not None and near <= CLOSE_KM else "slowed"


def false_cause(after):
    """after: השורות מההתראה ועד שהיא נחשבה שווא"""
    near = [r["nearest15_km"] for r in frames(after) if r.get("nearest15_km") is not None]
    return "passed" if near and min(near) <= CLOSE_KM / 2 else "faded"


def _detail(e):
    if e["c"] in ("slowed", "stalled", "faster") and e.get("err1"):
        return f"{WORDS[e['c']]} ({abs(e['err1'])} דק')"
    return WORDS[e["c"]]


def lesson_lines(events, fresh, limit=3):
    """שורות ל"הגשם נגמר". events: כל האירועים (לספירה של 30 יום), fresh: אלה שעוד לא דווחו"""
    bad = [e for e in fresh if e["c"] not in OK]
    if not fresh:
        return []
    if not bad:
        return ["🧠 <b>הלקח:</b> ההתראה והשעה היו נכונות, אין מה לתקן."]
    out = ["🧠 <b>הלקח:</b>"]
    for e in bad[-limit:]:
        since = (e["_t"] - timedelta(days=30)).isoformat()
        n = Counter(x["c"] for x in events if since <= x["t"] <= e["t"])[e["c"]]
        times = f". הפעם ה-{n} ב-30 יום" if n > 1 else ""
        out.append(f"• {e['t'][11:16]}: {_detail(e)}{times}")
    return out
