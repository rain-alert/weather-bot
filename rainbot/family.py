"""30.11: דיווחי משפחה - כפתור "יורד גשם עכשיו" בדף docs/report.html, מנותק מהבוט בטלגרם.

הדף שולח כל לחיצה לטופס Google (קוד אישי + השעה בטלפון). הבוט קורא בכל ריצה את גיליון התשובות
כ-CSV (FAMILY_CSV_URL) ומעביר ללמידה רק לחיצות עם קוד שמופיע ב-FAMILY_CODES. שני הסודות ב-GitHub;
בלעדיהם הכל כבוי. שמות וקודים לא נכתבים ללוג ולא ל-status.json (הריפו והדשבורד ציבוריים).

כללים:
- לחיצה אחת לכל קוד כל FAMILY_RATE_MIN דקות. השאר נזרקות.
- כל הדיווחים (שלך ושל המשפחה) עד USER_CONTINUE_MIN דקות זה מזה הם גשם אחד. הדיווח הראשון קובע את
  שעת ההתחלה, והשאר רק מאשרים. אחרי זה, לחיצה היא גשם חדש רק אם היה יבש מעל הבית 30+ דקות במכ"ם,
  או שעברו 90 דקות מהדיווח האחרון.
- לחיצה בודדת כשהמכ"ם לא ראה גשם עד FAMILY_NEAR_KM ק"מ ממתינה עד שעוד מישהו מאשר (עד 20 דקות).
- רק "גשם". "יבש" (התראת שווא) נשאר רק בטלגרם, כי המשפחה לא מקבלת התראות.
"""
import csv
import io
import re
from datetime import datetime, timedelta

import requests

from . import config, learn
from .config import TZ, USER_CONTINUE_MIN, USER_SAME_EVENT_MIN
from .storage import parse_ts

MAX_AGE_MIN = 120
SEEN_KEEP = 400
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
    rows = list(csv.reader(io.StringIO(text or "")))
    out = []
    for r in rows[1:]:
        if not r:
            continue
        sheet_t = _sheet_time(r[0], now)
        code, client_t = None, None
        for cell in r[1:]:
            c = cell.strip()
            ms = c[1:] if c[:1] in ("t", "T") else c      # הדף שולח "t1764531600000"
            if ms.isdigit() and len(ms) >= 12:
                client_t = datetime.fromtimestamp(int(ms) / 1000, TZ)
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


def _confirm(lr, t, first):
    lr["user"] = (lr["user"] + [{"t": t.isoformat(timespec="seconds"), "kind": "rain", "src": "family",
                                 "evaluated": True, "same_as": first.isoformat(timespec="seconds")}])[-100:]


def report(state, code, t, alert_times=()):
    """לחיצה אחת. מחזיר: onset / radar_already / confirm / pending / rate / old"""
    fam = state.setdefault("family", {})
    lr = learn._learn(state)
    last = parse_ts((fam.get("last") or {}).get(code))
    if last and timedelta(0) <= t - last < timedelta(minutes=config.FAMILY_RATE_MIN):
        return "rate"
    fam.setdefault("last", {})[code] = t.isoformat(timespec="seconds")
    fam["count"] = fam.get("count", 0) + 1
    fam["last_t"] = max(fam.get("last_t") or "", t.isoformat(timespec="seconds"))

    pend = fam.get("pending")
    pt = parse_ts(pend.get("t")) if pend else None
    if pend and pend.get("code") != code and abs((t - pt).total_seconds()) <= USER_CONTINUE_MIN * 60:
        first, second = min(pt, t), max(pt, t)       # שני אנשים: הלחיצה הראשונה היא ההתחלה
        fam.pop("pending")
        what = _submit(state, lr, first, alert_times)
        _confirm(lr, second, first)
        return what
    ok, first = _new_rain_ok(state, lr, t)
    if not ok:
        if first is not None:
            _confirm(lr, t, first)
        return "confirm"
    if not lr.get("wet") and _radar_quiet(state, t):
        fam["pending"] = {"t": t.isoformat(timespec="seconds"), "code": code}
        return "pending"
    return _submit(state, lr, t, alert_times)


def _submit(state, lr, t, alert_times):
    what = learn.user_report(state, "rain", t, alert_times)
    for u in reversed(lr["user"]):
        if u.get("t") == t.isoformat(timespec="seconds") and u.get("kind") == "rain":
            u["src"] = "family"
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


def fetch_csv(url):
    try:
        r = requests.get(url, timeout=(5, 15))
    except requests.RequestException as e:
        print(f"דיווחי משפחה: {type(e).__name__}")
        return None
    if r.status_code != 200:
        print(f"דיווחי משפחה: {r.status_code}")
        return None
    r.encoding = "utf-8"
    return r.text


def poll(state, now, alert_times=(), fetch=None):
    """קורא לחיצות חדשות מהגיליון ומעביר ללמידה. מחזיר רשימת תוצאות (בלי קודים), או [] אם כבוי"""
    codes = parse_codes(config.FAMILY_CODES)
    if not (config.FAMILY_CSV_URL and codes):
        return []
    text = (fetch or fetch_csv)(config.FAMILY_CSV_URL)
    if text is None:
        return []
    fam = state.setdefault("family", {})
    seen = set(fam.get("seen", []))
    new = []
    for key, code, t in parse_rows(text, codes, now):
        if key in seen:
            continue
        seen.add(key)
        fam["seen"] = (fam.get("seen", []) + [key])[-SEEN_KEEP:]
        if not (timedelta(minutes=-5) <= now - t <= timedelta(minutes=MAX_AGE_MIN)):
            new.append("old")
            continue
        new.append((code, t))
    done = []
    for item in sorted((x for x in new if x != "old"), key=lambda x: x[1]):
        done.append(report(state, item[0], item[1], alert_times))
    done += [x for x in new if x == "old"]
    if expire(state, now):
        done.append("pending_expired")
    return done


def public(state):
    fam = state.get("family") or {}
    if not fam.get("count"):
        return None
    return {"reports": fam["count"], "last": fam.get("last_t")}
