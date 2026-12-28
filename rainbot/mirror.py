"""מראה לאתר הפרטי (5.2): כל הודעה שטלגרם אישר נרשמת מיד במסד הפרטי, עם התשובה המקורית של טלגרם, התמונה והזמנים.

הכתיבה נעשית בחוט נפרד, אחרי שההודעה כבר נשלחה, והיא מוגבלת בזמן. כל כשל נבלע: ההתראות לא מחכות למראה אף פעם.
מה שלא נכתב (רשת, תקלה אצל Google) נשלח שוב בריצה הבאה, בלי כפילויות: מספר ההודעה בטלגרם הוא שם המסמך.

המסמכים: messages/{id} הודעה, photos/{id} התמונה שלה, state/{שם} המצב הנוכחי והגיבוי של הלמידה, rows/{שעה} שורה לכל
ניתוח, frames/{משבצת} נתוני המכ"ם של התראות מהשבועיים האחרונים. reports/{id} הוא היחיד שהאתר כותב והבוט קורא (site_reports.py)"""
import gzip
import html
import json
import os
import queue
import re
import threading
from datetime import datetime, timezone

from . import config, private_store

MAX_PHOTO = 900_000
FLUSH_S = 8
REPORTS_S = 3       # כמה מחכים לדיווחים מהאתר, אחרי שהדיווחים מטלגרם ומהמשפחה כבר נקראו
BATCH = 40          # כמה הודעות ישנות משלימים בריצה אחת
ROWS_BACK = 400
GIVE_UP = 3         # אחרי כמה כשלים ברצף מפסיקים לנסות בריצה הזו (חוץ מהודעות חדשות)
KEEP_DONE = 600     # יותר מאורך יומן ההודעות של הבוט (storage.TG_KEEP)
FRAME_SLOTS = 14 * 288      # שבועיים, משבצת לכל 5 דקות

# סוג ההודעה לתצוגה ולסינון, לפי שורת הכותרת שלה. הסדר קובע
TYPES = [
    ("cancel", ("❎", "כבר לא צפוי")),
    ("end", ("נגמר",)),
    ("strong", ("⛈️",)),
    ("update", ("🔄", "עדכון:")),
    ("now", ("יורד גשם", "מטפטף", "תא גשם מעל", "נוצר עכשיו מעל")),
    ("early", ("צפוי גשם בשעות", "במעקב", "זיהוי מוקדם", "גשם באזור")),
    ("soon", ("גשם בדרך", "גשם בעוד", "תא גשם מגיע", "גשם מתקרב", "ייתכן גשם", "תא גשם יגיע", "נוצר ממש ליד")),
]


def type_of(text, kind="alert"):
    if kind == "reply":
        return "reply"
    head = (text or "").strip().split("\n")[0]
    for name, marks in TYPES:
        if any(m in head for m in marks):
            return name
    return "system"


def plain(text):
    return html.unescape(re.sub(r"<[^>]+>", "", text or ""))


def shrink(png):
    """תמונה גדולה מהמותר במסמך -> JPEG"""
    from io import BytesIO

    from PIL import Image
    im = Image.open(BytesIO(png)).convert("RGB")
    for q in (88, 75, 60):
        out = BytesIO()
        im.save(out, "JPEG", quality=q)
        if out.tell() <= MAX_PHOTO:
            break
    return out.getvalue()


class Mirror:
    """memo = קובץ קטן ליד המצב של הבוט: מה כבר נכתב. המצב של הבוט עצמו לא משתנה בגלל המראה"""

    def __init__(self, store, memo=None):
        self.store, self.q, self.worker, self.context = store, queue.Queue(), None, {}
        self.fails = 0
        self.path, self.memo = memo, {"done": [], "rows": ""}
        try:
            with open(memo, encoding="utf-8") as f:
                self.memo.update(json.load(f))
        except (OSError, ValueError, TypeError):
            pass

    def remember(self, doc=None, rows=None):
        if doc and doc not in self.memo["done"]:
            self.memo["done"] = (self.memo["done"] + [doc])[-KEEP_DONE:]
        if rows:
            self.memo["rows"] = max(rows, self.memo["rows"])
        if self.path:
            with open(self.path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(self.memo, f)
            os.replace(self.path + ".tmp", self.path)

    # --- תור הכתיבה ---

    def put(self, writes, done=None, label=""):
        if self.worker is None or not self.worker.is_alive():
            self.worker = threading.Thread(target=self._work, daemon=True, name="mirror")
            self.worker.start()
        self.q.put((writes, done, label))

    def _work(self):
        while True:
            writes, done, label = self.q.get()
            try:
                if self.fails >= GIVE_UP and label != "הודעה":
                    continue                 # המסד לא עונה: השאר יושלם בריצה הבאה
                if writes:
                    self._commit(writes)
                else:
                    self.store.token()       # חימום: הכניסה מוכנה עוד לפני שיש מה לכתוב
                self.fails = 0
                if done:
                    done()
            except Exception as e:   # noqa: BLE001 - המראה לעולם לא מפילה את הבוט
                self.fails += 1
                if self.fails <= GIVE_UP:
                    print(f"האתר הפרטי: {label} לא נכתב ({type(e).__name__} {str(e)[:100]})")
            finally:
                self.q.task_done()

    def _commit(self, writes):
        """כתיבה, וניסיון שני על תקלת רשת. מסמך שכבר קיים = כבר נכתב קודם"""
        for attempt in range(2):
            try:
                return self.store.commit(writes)
            except RuntimeError as e:
                if "Firestore 409" in str(e):
                    return None
                raise
            except OSError:            # requests.RequestException יורש מ-OSError
                if attempt:
                    raise

    def flush(self, timeout=FLUSH_S):
        """מחכה לתור, לכל היותר timeout שניות. מה שלא הספיק יישלח בריצה הבאה"""
        end = threading.Event()
        threading.Thread(target=lambda: (self.q.join(), end.set()), daemon=True).start()
        return end.wait(timeout)

    # --- הודעות ---

    @staticmethod
    def doc_id(e):
        return str(e["id"]) if e.get("id") else "t" + re.sub(r"\D", "", e["t"][:19])

    def message(self, e, result=None):
        """המסמך של הודעה. מוצג מה שטלגרם אישר: כשהטקסט שלו שונה ממה ששלחנו, הטקסט שלו קובע"""
        result = result or {}
        text, said = e.get("text") or "", result.get("text") or result.get("caption")
        if said is not None and plain(text).strip() != said.strip():
            text = html.escape(said)
        at = datetime.fromtimestamp(result["date"], timezone.utc) if result.get("date") \
            else datetime.fromisoformat(e["t"])
        doc = {"at": at, "id": e.get("id"), "kind": e.get("kind", "alert"), "type": type_of(text, e.get("kind")),
               "text": text, "photo": bool(e.get("photo")), "reply_to": e.get("reply_to"),
               # "log" = הודעה מלפני 5.2, שנשמרה ביומן הבוט בלי המספר שלה בטלגרם
               "confirmed": "yes" if e.get("id") else "no" if e.get("unsure") else "log",
               **{k: v for k, v in self.context.items() if v is not None}}
        return {**self.store.stamped(f"messages/{self.doc_id(e)}", doc, "stored"),
                "currentDocument": {"exists": False}}

    def push(self, e, result=None, png=None):
        """הודעה שנשלחה עכשיו: קודם הטקסט, ומיד אחריו התמונה"""
        doc = self.doc_id(e)
        self.put([self.message(e, result)], lambda: self.remember(doc), "הודעה")
        if png:
            self.photo(doc, png)

    def photo(self, doc_id, data, mime="image/png"):
        if len(data) > MAX_PHOTO:
            data, mime = shrink(data), "image/jpeg"
        self.put([self.store.write(f"photos/{doc_id}", {"data": data, "mime": mime})], None, "תמונה")

    def catch_up(self, log):
        """הודעות מהיומן של הבוט שעוד לא נרשמו. גם ההודעות מלפני שהיה אתר פרטי נכנסות מכאן"""
        done = set(self.memo["done"])
        todo = [e for e in log if self.doc_id(e) not in done][-BATCH:]
        self.context = {}
        for e in todo:
            self.put([self.message(e)], lambda d=self.doc_id(e): self.remember(d), "השלמת הודעה")
        return len(todo)

    # --- הדיווחים מהאתר ---

    def reports(self):
        """מתחיל לקרוא ברקע את הדיווחים שעוד לא טופלו. מחזיר פונקציה שמחכה להם, לכל היותר REPORTS_S שניות. מה שלא
        הספיק להגיע נקרא בריצה הבאה"""
        got = []

        def read():
            try:
                got.append(self.store.find("reports", "done", False))
            except Exception as e:   # noqa: BLE001
                print(f"האתר הפרטי: הדיווחים לא נקראו ({type(e).__name__} {str(e)[:100]})")
        t = threading.Thread(target=read, daemon=True, name="reports")
        t.start()

        def wait(timeout=REPORTS_S):
            t.join(timeout)
            return got[0] if got else []
        return wait

    def answer(self, answers):
        """מה הבוט עשה עם כל דיווח. הדף הפתוח מציג את זה מיד"""
        self.put([self.store.stamped(f"reports/{key}", {"done": True, "result": what}, "handled", merge=True)
                  for key, what in answers.items()], None, "תשובה לדיווח")

    # --- מצב ושורות ---

    def restore(self):
        """הגיבוי האחרון, או None. נקרא רק אחרי שה-cache של GitHub נמחק"""
        doc = self.store.get("state/backup")
        return json.loads(gzip.decompress(doc["gz"])) if doc else None

    def frames(self, name, t, path):
        """נתוני המכ"ם של התראה או של חשד לפספוס, להרצה חוזרת. כל משבצת של 5 דקות נדרסת אחרי שבועיים"""
        slot = int(t.timestamp() // 300) % FRAME_SLOTS
        with open(path, "rb") as f:
            self.put([self.store.write(f"frames/{slot:04d}", {"name": name, "at": t, "data": f.read()})], None, "נתוני מכ\"ם")

    def state(self, docs, saved, now):
        """מה שהאתר האישי מציג עכשיו, ובאותה כתיבה הגיבוי של כל מה שנלמד. הגיבוי דחוס: עם הזמן הוא גדול ממסמך אחד"""
        writes = []
        for name, data in docs.items():
            text = json.dumps(data, ensure_ascii=False)
            if len(text.encode()) < private_store.MAX_DOC:
                writes.append(self.store.write(f"state/{name}", {"json": text, "at": now}))
        if saved:
            writes.append(self.store.write("state/backup", {"gz": gzip.compress(json.dumps(saved, ensure_ascii=False).encode()), "at": now}))
        self.put(writes, None, "המצב")

    def rows(self, path):
        """השורות מיומן הריצות שעוד לא נכתבו, מסמך לכל שעה. שורה זהה לא נכתבת פעמיים"""
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()[-ROWS_BACK:]
        except OSError:
            return
        since, hours = self.memo["rows"], {}
        for line in lines:
            t = (re.search(r'"t": ?"([^"]+)"', line) or [None, ""])[1]
            if t > since:
                hours.setdefault(t[:13], []).append((t, line))
        for hour, items in sorted(hours.items()):
            at = datetime.fromisoformat(hour + ":00:00").replace(tzinfo=config.TZ)
            self.put([self.store.write(f"rows/{hour}", {"at": at}, merge=True),
                      self.store.append(f"rows/{hour}", "rows", [line for _, line in items])],
                     lambda t=items[-1][0]: self.remember(rows=t), "שורות")


# --- מה שהבוט קורא לו. בלי הסוד FIREBASE_KEY הכול כבוי ---

_mirror = None


def start(env=os.environ):
    """בתחילת הריצה: מתחבר ברקע, כדי שהודעה תיכתב בלי לחכות לכניסה"""
    global _mirror
    store = private_store.from_env(env)
    _mirror = Mirror(store, os.path.join(config.STATE_DIR, "mirror.json")) if store else None
    safe("put", None, None, "הכניסה")
    return _mirror


def safe(name, *a, **kw):
    """קריאה למראה שלא יכולה להפיל את הבוט. כשהאתר הפרטי כבוי לא קורה כלום"""
    if _mirror is None:
        return None
    try:
        return getattr(_mirror, name)(*a, **kw)
    except Exception as e:   # noqa: BLE001
        print(f"האתר הפרטי: {name}: {type(e).__name__} {str(e)[:120]}")
        return None


def context(**kw):
    """הזמנים והשלב של הניתוח הנוכחי. נרשמים על כל הודעה שיוצאת ממנו"""
    if _mirror is not None:
        _mirror.context = kw
