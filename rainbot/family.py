"""30.11: דיווחי משפחה - כפתור "יורד גשם עכשיו" בדף docs/report.html, מנותק מהבוט בטלגרם. 5.7: גם מהאתר הציבורי.

הדף שולח כל לחיצה לטופס Google (קוד אישי + השעה בטלפון). הבוט קורא בכל ריצה את גיליון התשובות
כ-CSV (FAMILY_CSV_URL) ומעביר ללמידה רק לחיצות עם קוד שמופיע ב-FAMILY_CODES. שני הסודות ב-GitHub;
בלעדיהם הכל כבוי. שמות וקודים של המשפחה לא נכתבים בשום מקום ציבורי (הריפו, הלוג והאתר).

כללים:
- לחיצה אחת לכל קוד כל FAMILY_RATE_MIN דקות. השאר נזרקות.
- כל הדיווחים (שלך ושל המשפחה) עד USER_CONTINUE_MIN דקות זה מזה הם גשם אחד. הדיווח הראשון קובע את
  שעת ההתחלה, והשאר רק מאשרים. אחרי זה, לחיצה היא גשם חדש רק אם היה יבש מעל הבית 30+ דקות במכ"ם,
  או שעברו 90 דקות מהדיווח האחרון.
- לחיצה בודדת כשהמכ"ם לא ראה גשם עד FAMILY_NEAR_KM ק"מ ממתינה עד שעוד מישהו מאשר (עד 20 דקות).
- רק "גשם". "יבש" (התראת שווא) נשאר רק בטלגרם, כי המשפחה לא מקבלת התראות.
- 5.7: לחיצה באתר הציבורי (PUBLIC_REPORT_CODE) נספרת לפי אותם כללים, פעם ב-PUBLIC_RATE_MIN דקות לכל מכשיר. היא מסומנת pub,
  כדי שיהיה אפשר לראות את הלחיצות האלה בנפרד, ולבטל אותן אם יתברר שהן מזיקות.

הטופס פתוח לכל מי שמכיר את הכתובת שלו, ולכן: שורה שלא נראית כמו לחיצה נזרקת, נקראות רק השורות האחרונות, ותקלה בקריאה
לא משנה כלום במצב ולא עוצרת את ההתראות.
"""
import csv
import io
import re
from datetime import datetime, timedelta
from urllib.parse import parse_qs, quote, urlsplit

import requests

from . import config, learn
from .config import TZ, USER_CONTINUE_MIN, USER_SAME_EVENT_MIN
from .learn_state import guarded, newest
from .storage import parse_ts

MAX_AGE_MIN = 120
NEWEST_ROWS = 300
SEEN_KEEP = 400         # יותר מ-NEWEST_ROWS: לחיצה שנקראה לא נקראת שוב
CELL_MAX = 40           # "קוד.מכשיר" או שעה. תא ארוך יותר לא הגיע מהדף שלנו
CLIENT_TIME = re.compile(r"[tT]?([0-9]{12,14})")        # הדף שולח "t1764531600000"
DRY_GAP_MIN = 30        # כמו LEARN_DRY_MIN: יבש מעל הבית כך הרבה זמן = הלחיצה הבאה היא גשם חדש
CLOCK_TOLERANCE_MIN = 10
TS_FORMATS = ("%d/%m/%Y %H:%M:%S", "%d.%m.%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M:%S")


def parse_codes(raw):
    """קודים מהסוד, בכל צורה: "אמא:k3x9,אבא:p2m7", "k3x9 אמא" בשורה לכל אחד, או רק "k3x9,p2m7".
    קוד = מילה באותיות לטיניות וספרות (4+ תווים, עם ספרה). השמות רק בשבילך, לא נשמרים"""
    out = set()
    for part in re.split(r"[,\n;]+", raw or ""):
        words = [w.lower() for w in re.split(r"[\s:=\-]+", part) if re.fullmatch(r"[A-Za-z0-9]{4,}", w)]
        with_digit = [w for w in words if any(c.isdigit() for c in w)]
        out.update(with_digit or words[:1])
    return out


def _sheet_time(text, now):
    text = (text or "").strip()
    for fmt in TS_FORMATS:
        try:
            t = datetime.strptime(text, fmt).replace(tzinfo=TZ)
        except ValueError:
            continue
        if t - now <= timedelta(hours=1):       # 12/01 אמריקאי שנקרא כ-12 בינואר: נמשיך לפורמט הבא
            return t
    return None


def _sheet_candidates(text):
    """כל הקריאות האפשריות של חותמת הזמן (12/1 יכול להיות 12 בינואר או 1 בדצמבר)"""
    out = []
    for fmt in TS_FORMATS:
        try:
            out.append(datetime.strptime((text or "").strip(), fmt).replace(tzinfo=TZ))
        except ValueError:
            pass
    return out


def parse_rows(text, codes, now):
    """CSV של גיליון התשובות -> [(key, מדווח, t)]. עמודה 1: חותמת הזמן של Google, ואז קוד ושעה בטלפון
    (מילישניות), בכל סדר. הקוד הוא "קוד" או "קוד.מכשיר" (הדף מוסיף מזהה אקראי לכל טלפון), והמדווח
    הוא כל המחרוזת. שורה בלי קוד מוכר נזרקת"""
    out = []
    for r in csv.reader(io.StringIO(text or "")):       # גם הכותרת, כשיש: אין בה קוד מוכר
        if not r:
            continue
        sheet_t = _sheet_time(r[0], now)
        code, client_t = None, None
        for cell in r[1:]:
            c = cell.strip()
            if len(c) > CELL_MAX:
                continue
            ms = CLIENT_TIME.fullmatch(c)
            if ms:
                client_t = datetime.fromtimestamp(int(ms[1]) / 1000, TZ)
            elif c.lower().split(".")[0] in codes:
                code = c.lower()    # 30.11: קישור אחד לכולם = "קוד.מכשיר". כל מכשיר נספר כאדם נפרד
        if code is None:
            continue
        tol = timedelta(minutes=CLOCK_TOLERANCE_MIN)
        if client_t and (sheet_t is None or any(abs(client_t - c) <= tol for c in _sheet_candidates(r[0]))):
            t = client_t        # השעה בטלפון מדויקת יותר מהגיליון (שמעוגל לשנייה ותלוי בהגדרות אזור)
        else:
            t = sheet_t
        if t is None:
            continue
        out.append((f"{r[0].strip()}|{code}", code, t))
    return out


def _reports(lr):
    return [(parse_ts(u.get("t")), u) for u in lr.get("user", []) if u.get("kind") == "rain" and not u.get("undone")
            and parse_ts(u.get("t"))]


def _new_rain_ok(state, lr, t):
    """אין דיווח "גשם" עד USER_CONTINUE_MIN דקות לפני/אחרי, ו(עברו 90 דקות או שהיה יבש 30+ דקות)"""
    near = [ut for ut, _ in _reports(lr) if abs((t - ut).total_seconds()) <= USER_CONTINUE_MIN * 60]
    if near:
        return False, min(near)
    before = [ut for ut, _ in _reports(lr) if ut < t]
    last = max(before) if before else None
    if last is None or t - last > timedelta(minutes=USER_SAME_EVENT_MIN):
        return True, None
    dry_since = parse_ts(lr.get("dry_since"))
    dry_ok = lr.get("wet") is False and dry_since and dry_since > last and t - dry_since >= timedelta(minutes=DRY_GAP_MIN)
    return bool(dry_ok), (None if dry_ok else last)


def _radar_quiet(state, t):
    """המכ"ם לא ראה גשם עד FAMILY_NEAR_KM ק"מ בפריים האחרון (רבע שעה אחורה לכל היותר)"""
    ln = state.get("last_near") or {}
    lt = parse_ts(ln.get("t"))
    if lt is None or abs((t - lt).total_seconds()) > 20 * 60:
        return False        # אין מידע עדכני: לא עוצרים את הדיווח
    # 3.4: לפי המכ"ם הגולמי (גם גשם חלש, 15+ dBZ), לא לפי השדה המסונן. ב-15:35 (3.12) לחיצה נשארה
    # "ממתינה" כי הגשם המסונן הקרוב היה 16.6 ק"מ, בזמן שגשם חלש היה 1.4 ק"מ מהבית, ונמחקה ב-15:55
    km = ln.get("raw_km", ln.get("km"))
    return km is None or km > config.FAMILY_NEAR_KM


def _confirm(lr, t, first, pub=False):
    lr["user"] = newest(lr["user"] + [{"t": t.isoformat(timespec="seconds"), "kind": "rain", "src": "family", **_mark(pub),
                                       "evaluated": True, "same_as": first.isoformat(timespec="seconds")}])


def _is_public(code):
    return bool(config.PUBLIC_REPORT_CODE) and code.split(".")[0] == config.PUBLIC_REPORT_CODE.lower()


def _mark(pub):
    return {"pub": True} if pub else {}


def _who(code):
    """מי לחץ: המכשיר. אותו טלפון בכפתור של המשפחה ובאתר הציבורי הוא אדם אחד, ולא יכול לאשר את עצמו"""
    return code.partition(".")[2] or code


def report(state, code, t, alert_times=()):
    """לחיצה אחת. מחזיר: onset / radar_already / confirm / pending / rate"""
    fam = state.setdefault("family", {})
    lr = learn._learn(state)
    pub, who = _is_public(code), _who(code)
    last = parse_ts((fam.get("last") or {}).get(who))
    if last and timedelta(0) <= t - last < timedelta(minutes=config.PUBLIC_RATE_MIN if pub else config.FAMILY_RATE_MIN):
        return "rate"
    fam.setdefault("last", {})[who] = t.isoformat(timespec="seconds")
    fam["count"] = fam.get("count", 0) + 1
    fam["last_t"] = max(fam.get("last_t") or "", t.isoformat(timespec="seconds"))

    pend = fam.get("pending")
    pt = parse_ts(pend.get("t")) if pend else None
    if pend and _who(pend.get("code") or "") != who and abs((t - pt).total_seconds()) <= USER_CONTINUE_MIN * 60:
        # שני אנשים: הלחיצה הראשונה היא ההתחלה
        (first, a), (second, b) = sorted([(pt, _is_public(pend.get("code") or "")), (t, pub)], key=lambda x: x[0])
        fam.pop("pending")
        what = _submit(state, lr, first, alert_times, a)
        _confirm(lr, second, first, b)
        return what
    ok, first = _new_rain_ok(state, lr, t)
    if not ok:
        if first is not None:
            _confirm(lr, t, first, pub)
        return "confirm"
    if not lr.get("wet") and _radar_quiet(state, t):
        fam["pending"] = {"t": t.isoformat(timespec="seconds"), "code": code}
        return "pending"
    return _submit(state, lr, t, alert_times, pub)


def _submit(state, lr, t, alert_times, pub=False):
    what = learn.user_report(state, "rain", t, alert_times)
    for u in reversed(lr["user"]):
        if u.get("t") == t.isoformat(timespec="seconds") and u.get("kind") == "rain":
            u.update(src="family", **_mark(pub))
            break
    for ev in reversed(lr.get("events", [])):
        if ev.get("by") == "user" and ev.get("onset") == t.isoformat(timespec="minutes"):
            ev["by"] = "family"
            break
    return what


def expire(state, now):
    fam = state.get("family") or {}
    pt = parse_ts((fam.get("pending") or {}).get("t"))
    if pt and now - pt > timedelta(minutes=USER_CONTINUE_MIN):
        fam.pop("pending")
        return True
    return False


def newest_url(url):
    """5.7: רק השורות האחרונות בגיליון. הוא גדל בכל לחיצה, וכל אחד יכול לשלוח לטופס. עמודה A = חותמת הזמן של Google"""
    parts = urlsplit(url)
    if not parts.path.endswith("/gviz/tq") or "tq" in parse_qs(parts.query):
        return url
    return f"{url}{'&' if parts.query else '?'}tq={quote(f'select * order by A desc limit {NEWEST_ROWS}')}"


def fetch_csv(url):
    """הגיליון כ-CSV, או None. אם Google לא מקבל את הבקשה המקוצרת, קוראים את כולו כמו עד 5.6"""
    for u in dict.fromkeys((newest_url(url), url)):
        try:
            r = requests.get(u, timeout=(5, 15))
        except requests.RequestException as e:
            print(f"דיווחי משפחה: {type(e).__name__}")
            return None
        r.encoding = "utf-8"
        if r.status_code == 200 and not r.text.startswith("{"):       # שגיאה בבקשה מוחזרת כ-JSON
            return r.text
        print(f"דיווחי משפחה: {r.status_code}")
    return None


def poll(state, now, alert_times=(), fetch=None):
    """קורא לחיצות חדשות מהגיליון ומעביר ללמידה. מחזיר רשימת תוצאות (בלי קודים), או [] אם כבוי"""
    codes = parse_codes(config.FAMILY_CODES) | parse_codes(config.PUBLIC_REPORT_CODE)
    if not (config.FAMILY_CSV_URL and codes):
        return []
    text = (fetch or fetch_csv)(config.FAMILY_CSV_URL)
    if text is None:
        return []
    return guarded(state, "דיווחי משפחה", _read, state, text, codes, now, alert_times) or []


def _read(state, text, codes, now, alert_times):
    fam = state.setdefault("family", {})
    seen, done = set(fam.get("seen", [])), []
    # 5.7: שורה ישנה לא נרשמת ב-seen. כשהיו בגיליון יותר מ-400 שורות, הישנות דחקו ממנו את החדשות, ולחיצה נקראה שוב בכל ריצה
    rows = [x for x in parse_rows(text, codes, now) if timedelta(minutes=-5) <= now - x[2] <= timedelta(minutes=MAX_AGE_MIN)]
    for key, code, t in sorted(rows, key=lambda x: x[2]):
        if key not in seen:
            seen.add(key)
            fam["seen"] = (fam.get("seen", []) + [key])[-SEEN_KEEP:]
            done.append(report(state, code, t, alert_times))
    # רק מה שצריך לכלל "פעם בכמה דקות". באתר הציבורי כל טלפון הוא שורה חדשה
    fam["last"] = {k: v for k, v in (fam.get("last") or {}).items() if now - parse_ts(v) <= timedelta(minutes=MAX_AGE_MIN)}
    if expire(state, now):
        done.append("pending_expired")
    return done


def button():
    """הקוד הגלוי שהאתר הציבורי שולח, או None: כבוי, או שאין לבוט מאיפה לקרוא. בלעדיו האתר לא מראה את הכפתור"""
    return config.PUBLIC_REPORT_CODE or None if config.FAMILY_CSV_URL else None


def public(state):
    fam = state.get("family") or {}
    if not fam.get("count"):
        return None
    return {"reports": fam["count"], "last": fam.get("last_t")}
