"""התראות גשם לטלפונים שנרשמו באתר הציבורי (5.8): הלשונית "הגדרות", docs/push.js ו-docs/sw.js.

מה נשלח: פחות ממה שיוצא בטלגרם, ואף פעם לא משהו שטלגרם לא אמר. גשם בדרך, עדכון רק כשהשעה זזה הרבה, ביטול, ו"יורד גשם"
רק כשלא הייתה התראה לפניו. ההחלטה (decide) נשענת על אותו מצב שהאתר מציג (view.build), ולכן מי שלוחץ על ההתראה רואה אותו דבר.
המודול רק קורא את המצב של הבוט: הוא לא משנה אותו, ולא משפיע על ההתראות בטלגרם.

הרשומים: push/{id} במסד הפרטי, id = SHA-256 של הכתובת. הדפדפן רק כותב אליו, ואף אחד מבחוץ לא יכול לקרוא
(private/firestore.rules). כל שדה שם הגיע מזר, ולכן שולחים רק לשרתי ההתראות המוכרים (HOSTS). הכתובות לא מודפסות אף פעם:
הלוג של GitHub פתוח לכולם. המפתח שחותם על ההתראות: config/push, נוצר פעם אחת ב-scripts/private_setup.py.

ההצפנה לפי RFC 8291 והחתימה לפי RFC 8292, עם הספרייה cryptography שכבר מותקנת בשביל google-auth."""
import base64
import json
import math
import os
import re
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

from . import config, private_store
from .storage import parse_ts

SITE = "https://rain-alert.github.io/weather-bot/"
HOSTS = re.compile(r"https://(fcm\.googleapis\.com|([a-z0-9-]+\.)*push\.apple\.com|updates\.push\.services\.mozilla\.com"
                   r"|([a-z0-9-]+\.)*notify\.windows\.com)/[A-Za-z0-9_.~:/?=&%+-]{10,1000}")
GONE = (404, 410)              # הטלפון ביטל את הרישום, או שהאתר הוסר ממסך הבית
MAX_SUBS = 5000
WORKERS = 24
TIMEOUT = (4, 8)
FLUSH_S = 45

SHIFT_MIN, SHIFT_REL = 15, .4  # עדכון רק כשהשעה זזה לפחות 15 דקות, ולפחות 40% מהזמן שנשאר
OPEN_MAX_MIN = 90              # כמה זמן אחרי השעה שנאמרה ההתראה עוד נחשבת פתוחה
NIGHT = (23 * 60, 7 * 60)      # כתוב גם באתר (docs/push.js)
SHABBAT_BEFORE_MIN = 40        # השתקה מ-40 דקות לפני השקיעה: המנהג המוקדם באזור
SHABBAT_END_ALT = -8.5         # צאת שבת: השמש 8.5 מעלות מתחת לאופק


# ------------------------------------------------------------------ מה לשלוח

def _minutes(a, b):
    return (a - b).total_seconds() / 60.0


def _due(eta, now):
    """השעה שנאמרה. "גשם באזור" ו"עלול להתחיל בכל רגע" = עכשיו"""
    if not eta:
        return None
    if eta.get("nearby") or eta.get("close"):
        return now
    return parse_ts(eta.get("mid"))


def _coming(kind, eta, due, chance, now, late=False):
    left, at = max(0, round(_minutes(due, now))), due.astimezone(config.TZ).strftime("%H:%M")
    if eta.get("nearby") or eta.get("close"):
        return "גשם קרוב לגבעת שמואל", "עלול להתחיל בכל רגע"
    when = "בעוד דקות ספורות" if left <= 5 else f"בעוד כ-{left} דקות"
    unsure = " (השעה עוד לא בטוחה)" if eta.get("conf") == "low" else ""
    if kind == "update":
        return ("הגשם מתעכב" if late else "הגשם מקדים"), f"עכשיו צפוי {when}, בסביבות {at}{unsure}"
    return f"{'ייתכן ' if chance is not None and chance < .75 else ''}גשם {when}", f"בגבעת שמואל, בסביבות {at}{unsure}"


def decide(memo, view, chance, last_now, now):
    """view = status["now"]. מחזיר (memo חדש, הודעה או None). memo:
    open {"due", "t"} = התראה שנשלחה והגשם עוד לא הגיע. closed = מתי נסגרה האחרונה. wave = הגשם שכבר דווח"""
    memo, st = dict(memo), view.get("state")
    opened, closed = memo.get("open"), parse_ts(memo.get("closed"))
    if opened and _minutes(now, parse_ts(opened["due"])) > OPEN_MAX_MIN:
        opened = memo["open"] = None
    iso = now.isoformat(timespec="seconds")

    def out(kind, title, body, ttl):
        return memo, {"kind": kind, "title": title, "body": body, "ttl": int(ttl), "opened": (opened or {}).get("t")}

    if st == "now":
        since = view.get("since")
        if since is None or memo.get("wave") == since:
            return memo, None                     # פריים בודד שעוד לא נקבע כגשם, או גשם שכבר דווח
        said, start = parse_ts(last_now), parse_ts(since)
        if not opened and (said is None or _minutes(start, said) > 10):
            return memo, None                     # בטלגרם עוד לא נאמר "יורד גשם"
        memo.update(open=None, closed=iso, wave=since)
        return (memo, None) if opened else out("now", "יורד גשם בגבעת שמואל", f"התחיל בסביבות {start.astimezone(config.TZ):%H:%M}", 900)

    if st in ("early", "imminent", "stalled"):
        said = [t for t in (parse_ts(view.get("told_at")), parse_ts(view.get("upd"))) if t]
        eta, due = view.get("eta"), _due(view.get("eta"), now)
        if not said or due is None or (not opened and closed and max(said) <= closed):
            return memo, None                     # לא נאמר בטלגרם, או שזו ההתראה שכבר נסגרה
        ttl = min(3600, max(600, _minutes(due, now) * 60))
        if not opened:
            memo["open"] = {"due": due.isoformat(timespec="seconds"), "t": iso}
            return out("soon", *_coming("soon", eta, due, chance, now), ttl)
        old = parse_ts(opened["due"])
        shift = _minutes(due, old)
        if abs(shift) < max(SHIFT_MIN, SHIFT_REL * max(0.0, _minutes(old, now))):
            return memo, None
        memo["open"] = {**opened, "due": due.isoformat(timespec="seconds")}
        return out("update", *_coming("update", eta, due, chance, now, shift > 0), ttl)

    if opened and (st == "delayed" or view.get("cancelled_at")):
        memo.update(open=None, closed=iso)
        return out("cancel", *(("הגשם מתעכב", "ייתכן שיחלוף ליד גבעת שמואל") if st == "delayed"
                               else ("הגשם כבר לא צפוי", "ההתראה לגבעת שמואל בוטלה")), 3600)
    return memo, None


# ------------------------------------------------------------------ למי לא לשלוח עכשיו

def sun_altitude(t):
    """גובה השמש מעל האופק בגבעת שמואל, במעלות (דיוק של מאיות המעלה)"""
    d = (t - datetime(2000, 1, 1, 12, tzinfo=timezone.utc)).total_seconds() / 86400.0
    g, q = math.radians(357.529 + .98560028 * d), 280.459 + .98564736 * d
    lon, tilt = math.radians(q + 1.915 * math.sin(g) + .02 * math.sin(2 * g)), math.radians(23.439)
    ra, dec = math.atan2(math.cos(tilt) * math.sin(lon), math.cos(lon)), math.asin(math.sin(tilt) * math.sin(lon))
    hour = math.radians((18.697374558 + 24.06570982441908 * d) * 15 + config.TARGET_LON) - ra
    lat = math.radians(config.TARGET_LAT)
    return math.degrees(math.asin(math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(hour)))


def is_shabbat(t):
    t = t.astimezone(config.TZ)
    if t.weekday() == 4:
        return t.hour >= 12 and sun_altitude(t + timedelta(minutes=SHABBAT_BEFORE_MIN)) < -.833
    return t.weekday() == 5 and (t.hour < 12 or sun_altitude(t) > SHABBAT_END_ALT)


def _within(minute, day, start, end, days):
    """days: הימים שבהם ההשתקה מתחילה (0 = ראשון). השתקה שעוברת את חצות נמשכת ליום הבא. start == end: יממה"""
    if start < end:
        return day in days and start <= minute < end
    return (day in days and minute >= start) or ((day - 1) % 7 in days and minute < end)


def muted(sub, t):
    t = t.astimezone(config.TZ)
    minute, day = t.hour * 60 + t.minute, (t.weekday() + 1) % 7
    if sub.get("night") is True and _within(minute, day, *NIGHT, range(7)):
        return True
    if sub.get("shabbat") is True and is_shabbat(t):
        return True
    days, a, b = str(sub.get("days") or ""), sub.get("from"), sub.get("to")
    return isinstance(a, int) and isinstance(b, int) and _within(minute, day, a, b, {int(x) for x in days if x in "0123456"})


def wants(sub, msg, now):
    """ביטול נשלח רק למי שקיבל את ההתראה. עדכון עומד בפני עצמו, ולכן הוא נשלח גם למי שההתראה עצמה הושתקה אצלו"""
    if muted(sub, now):
        return False
    opened = parse_ts(msg.get("opened"))
    return not (msg["kind"] == "cancel" and opened and muted(sub, opened))


# ------------------------------------------------------------------ הצפנה וחתימה

def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _raw(public):
    from cryptography.hazmat.primitives import serialization as s
    return public.public_bytes(s.Encoding.X962, s.PublicFormat.UncompressedPoint)


def new_key():
    """מפתח חתימה חדש. נוצר פעם אחת: החלפה שלו מבטלת את כל הרישומים"""
    from cryptography.hazmat.primitives.asymmetric import ec
    k = ec.generate_private_key(ec.SECP256R1())
    return {"private": b64(k.private_numbers().private_value.to_bytes(32, "big")), "public": b64(_raw(k.public_key()))}


def encrypt(data, p256dh, auth, salt=None, private=None):
    """גוף הבקשה (aes128gcm). salt ו-private ניתנים מבחוץ רק בבדיקה מול הדוגמה שבתקן"""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    def hkdf(salt, key, info, n):
        return HKDF(hashes.SHA256(), n, salt, info).derive(key)
    theirs, auth, salt = unb64(p256dh), unb64(auth), salt or os.urandom(16)
    mine = private or ec.generate_private_key(ec.SECP256R1())
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    pub = _raw(mine.public_key())
    key = hkdf(auth, shared, b"WebPush: info\0" + theirs + pub, 32)
    box = AESGCM(hkdf(salt, key, b"Content-Encoding: aes128gcm\0", 16))
    return salt + struct.pack(">IB", 4096, len(pub)) + pub + box.encrypt(hkdf(salt, key, b"Content-Encoding: nonce\0", 12), data + b"\2", None)


def sign(key, origin, now=None):
    """הכותרת Authorization (VAPID). תקפה ל-12 שעות, לשרת אחד"""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    head, body = ({"typ": "JWT", "alg": "ES256"}, {"aud": origin, "exp": int(now or time.time()) + 12 * 3600, "sub": SITE})
    text = ".".join(b64(json.dumps(x, separators=(",", ":")).encode()) for x in (head, body))
    k = ec.derive_private_key(int.from_bytes(unb64(key["private"]), "big"), ec.SECP256R1())
    r, s = utils.decode_dss_signature(k.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={text}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={key['public']}"


def payload(msg):
    """המבנה של Declarative Web Push: אייפון מציג אותו גם בלי ה-service worker. בשאר הדפדפנים docs/sw.js קורא את אותם שדות"""
    return json.dumps({"web_push": 8030, "notification": {
        "title": msg["title"], "body": msg["body"], "navigate": SITE + "#now", "lang": "he", "dir": "rtl",
        "tag": "hello" if msg["kind"] == "hello" else "rain"}}, ensure_ascii=False).encode()


HELLO = {"kind": "hello", "title": "ההתראות פועלות", "body": "נודיע כשגשם מתקרב לגבעת שמואל", "ttl": 86400}


# ------------------------------------------------------------------ שליחה

class Push:
    """memo = קובץ קטן ליד המצב של הבוט: מה כבר נאמר, והמפתח הציבורי. בלי סודות ובלי כתובות"""

    def __init__(self, store, path=None, http=None):
        self.store, self.path, self.http = store, path, http or requests.Session()
        self.http.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=WORKERS))
        self.key, self.heads, self.lock, self.jobs = None, {}, threading.Lock(), []
        self.memo = {}
        try:
            with open(path, encoding="utf-8") as f:
                self.memo = dict(json.load(f))
        except (OSError, ValueError, TypeError):
            pass

    def save(self):
        if self.path:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.memo, f)
            os.replace(self.path + ".tmp", self.path)

    def load_key(self):
        with self.lock:
            if self.key is None:
                self.key = self.store.get("config/push")
                if self.key and self.memo.get("pub") != self.key["public"]:
                    self.memo["pub"] = self.key["public"]
                    self.save()
            return self.key

    def _run(self, job, *args):
        def work():
            try:
                job(*args)
            except Exception as e:   # noqa: BLE001 - רק סוג השגיאה: הטקסט שלה יכול להכיל כתובת של טלפון
                print(f"התראות לטלפונים: {job.__name__} נכשל ({type(e).__name__})")
        t = threading.Thread(target=work, daemon=True, name="push")
        t.start()
        self.jobs.append(t)

    def warm(self):
        self._run(self.hello)

    def step(self, status, last_now, now):
        """אחרי כל ניתוח. מה שהוחלט נשמר לפני השליחה, כדי שריצה שנפלה באמצע לא תשלח פעמיים"""
        memo, msg = decide(self.memo, status.get("now") or {}, status.get("chance"), last_now, now)
        if memo != self.memo:
            with self.lock:
                self.memo = {**memo, **({"pub": self.memo["pub"]} if self.memo.get("pub") else {})}
                self.save()
        if msg:
            self._run(self.broadcast, msg, now)
        return msg

    def flush(self, timeout=FLUSH_S):
        end = time.monotonic() + timeout
        for t in self.jobs:
            t.join(max(0.0, end - time.monotonic()))
        self.jobs = [t for t in self.jobs if t.is_alive()]

    # --- הרשומים ---

    def subscribers(self):
        for attempt in range(3):
            try:
                return self.store.all("push", MAX_SUBS)
            except requests.RequestException:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)

    def broadcast(self, msg, now):
        if not self.load_key():
            return
        subs = [(i, s) for i, s in self.subscribers() if wants(s, msg, now)]
        with ThreadPoolExecutor(WORKERS) as ex:
            codes = list(ex.map(lambda x: self.send(x[1], msg), subs))
        self.drop([i for (i, _), c in zip(subs, codes) if c in GONE or c == "bad"])
        lost = {c for c in codes if c not in GONE and c != "bad" and not (isinstance(c, int) and c < 300)}
        if lost:
            print(f"התראות לטלפונים: חלק לא נשלחו ({', '.join(sorted(map(str, lost)))})")

    def hello(self):
        """מי שנרשם עכשיו מקבל הודעת אישור, וכך גם הוא וגם אנחנו יודעים שהדרך עד הטלפון עובדת"""
        if not self.load_key():
            return
        for i, s in self.store.find("push", "new", True):
            code = self.send(s, HELLO)
            if code in GONE or code == "bad":
                self.drop([i])
            elif isinstance(code, int) and code < 500 and code != 429:
                try:
                    self.store.commit([{**self.store.write(f"push/{i}", {"new": False}, merge=True), "currentDocument": {"exists": True}}])
                except RuntimeError:
                    pass                          # ביטל את הרישום בינתיים
            if not (isinstance(code, int) and code < 300):      # רק הקוד: היומן ציבורי
                print(f"התראות לטלפונים: הודעת אישור לא נשלחה ({code})")

    def drop(self, ids):
        for k in range(0, len(ids), 400):
            self.store.commit([self.store.drop(f"push/{i}") for i in ids[k:k + 400]])

    def send(self, sub, msg):
        """קוד התשובה של שרת ההתראות, "bad" כשהרישום עצמו לא תקין, או "net" """
        url = sub.get("endpoint")
        if not isinstance(url, str) or not HOSTS.fullmatch(url):
            return "bad"
        try:
            body = encrypt(payload(msg), sub["p256dh"], sub["auth"])
        except Exception:   # noqa: BLE001 - מפתחות זבל שמישהו כתב למסד
            return "bad"
        origin = "/".join(url.split("/")[:3])
        with self.lock:
            if origin not in self.heads:
                self.heads[origin] = sign(self.key, origin)
        head = {"Authorization": self.heads[origin], "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                "TTL": str(msg["ttl"]), "Urgency": "high", "Topic": "hello" if msg["kind"] == "hello" else "rain"}
        code = "net"
        for attempt in range(2):
            try:
                code = self.http.post(url, data=body, headers=head, timeout=TIMEOUT, allow_redirects=False).status_code
                if code != 429 and code < 500:
                    break
            except requests.RequestException:
                code = "net"
            if not attempt:
                time.sleep(2)
        return code


ACTIVE = None


def start():
    """בלי FIREBASE_KEY, או כש-PUSH_ENABLED כבוי: לא קורה כלום, ואין התראות בהגדרות"""
    global ACTIVE
    store = private_store.from_env() if config.PUSH_ENABLED else None
    ACTIVE = Push(store, os.path.join(config.STATE_DIR, "push.json")) if store else None
    if ACTIVE:
        ACTIVE.warm()


def safe(name, *args):
    """כל קריאה מהבוט עוברת כאן: תקלה בהתראות לטלפונים לא נוגעת בטלגרם"""
    if ACTIVE is None:
        return None
    try:
        return getattr(ACTIVE, name)(*args)
    except Exception as e:   # noqa: BLE001
        print(f"התראות לטלפונים: {name} נכשל ({type(e).__name__})")
        return None


def public_key():
    """public.json: בלעדיו אין התראות בהגדרות"""
    return ACTIVE.memo.get("pub") if ACTIVE else None
