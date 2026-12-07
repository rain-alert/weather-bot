"""טלגרם. תוצאות שליחה: "ok" נשלח, "maybe" כנראה נשלח (ReadTimeout: טלגרם קיבל את הבקשה אבל
התשובה לא חזרה בזמן), "fail" לא נשלח. על "maybe" לא שולחים שוב"""
import html
import re
import time
from datetime import datetime

import requests

from . import config

MAX_RETRY_AFTER_S = 15

# 3.2: ההודעה האחרונה שנשלחה בהצלחה {"id", "kind": "photo" / "text"}, כדי לעדכן אותה אחר כך (הודעה חיה)
LAST = {}

# 4.1: ההודעות שנשלחו בפועל לצ'אט (ok / maybe), כדי שהאתר יציג בדיוק את מה שכתוב בטלגרם.
# storage.merge_tg_log מעביר אותן ל-state["tg_log"] ול-messages.json. לא משפיע על השליחה עצמה
LOG = []
LOG_MAX = 300


def log_sent(text, kind="alert", photo=False):
    """kind: alert (הודעה רגילה), update (עדכון בתשובה להתראה), reply (תשובה לדיווח שלך)"""
    try:
        LOG.append({"t": datetime.now(config.TZ).isoformat(timespec="seconds"), "kind": kind,
                    "text": str(text or ""), **({"photo": True} if photo else {})})
        del LOG[:-LOG_MAX]
    except Exception:   # noqa: BLE001 - רישום לאתר לעולם לא מפיל התראה
        pass


def drain():
    out = list(LOG)
    LOG.clear()
    return out


def _remember(method, res):
    try:
        LAST.clear()
        LAST.update(id=int(res.json()["result"]["message_id"]), kind="photo" if method == "sendPhoto" else "text")
    except (ValueError, KeyError, TypeError, AttributeError):
        pass


def _post_telegram(method, label, **kw):
    """מחזיר ok / maybe / fail, או bad_html כשטלגרם לא הצליח לפענח את התגיות (3.2).
    3.2: על 429 (יותר מדי הודעות) מחכים את הזמן שטלגרם מבקש, עד 15 שניות, ומנסים פעם אחת נוספת"""
    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}"
    for attempt in range(2):
        try:
            res = requests.post(url, **kw)
        except requests.exceptions.ReadTimeout:
            print(f"ב{label}: ReadTimeout - ההודעה כנראה נשלחה, לא שולחים שוב")
            return "maybe"
        except requests.RequestException as e:
            print(f"שגיאה ב{label}: {type(e).__name__}")   # ההודעה המלאה כוללת את הטוקן
            return "fail"
        if res.status_code == 200:
            if method in ("sendMessage", "sendPhoto"):
                _remember(method, res)
            return "ok"
        text = getattr(res, "text", "") or ""
        if res.status_code == 400 and "message is not modified" in text:
            return "ok"      # עריכה בלי שינוי: לא תקלה
        print(f"שגיאה ב{label}: {res.status_code} {text[:200]}")
        if res.status_code == 429 and attempt == 0:
            wait = _retry_after(res)
            if wait is not None and wait <= MAX_RETRY_AFTER_S:
                time.sleep(wait)
                continue
        if res.status_code == 400 and "parse entities" in text:
            return "bad_html"
        return "fail"
    return "fail"


def _retry_after(res):
    try:
        return float(res.json()["parameters"]["retry_after"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def plain_text(message):
    """HTML של טלגרם -> טקסט רגיל (גיבוי כשהתגיות שבורות)"""
    return html.unescape(re.sub(r"<[^>]+>", "", message))


def _reply(reply_to):
    """3.5: הודעת עדכון בתשובה להתראה המקורית. אם ההתראה נמחקה, ההודעה נשלחת בכל זאת"""
    return {"reply_parameters": {"message_id": int(reply_to), "allow_sending_without_reply": True}} \
        if reply_to else {}


def send_telegram(message, reply_to=None):
    payload = {"chat_id": config.TELEGRAM_CHAT_ID, "text": message, "parse_mode": "HTML",
               "disable_web_page_preview": True, **_reply(reply_to)}
    r = _post_telegram("sendMessage", "שליחה לטלגרם", json=payload, timeout=(5, 20))
    if r == "bad_html":   # 3.2: לא מוותרים על ההתראה בגלל תגית שבורה
        payload = {"chat_id": config.TELEGRAM_CHAT_ID, "text": plain_text(message),
                   "disable_web_page_preview": True, **_reply(reply_to)}
        r = _post_telegram("sendMessage", "שליחה לטלגרם (טקסט)", json=payload, timeout=(5, 20))
    if r in ("ok", "maybe"):
        log_sent(message, "update" if reply_to else "alert")
    return "fail" if r == "bad_html" else r


def send_update(reply_to, message):
    """3.5: עדכון להתראה חיה = הודעה חדשה (עם צלצול) בתשובה להתראה. לא נוגע ב-LAST (ההתראה המקורית)"""
    saved = dict(LAST)
    r = send_telegram(message, reply_to)
    LAST.clear()
    LAST.update(saved)
    return r


def send_telegram_photo(png_bytes, caption=""):
    """שולח תמונה עם כיתוב. מחזיר "fail" גם אם הכיתוב ארוך מדי, ואז שולחים הודעת טקסט רגילה"""
    if len(caption) > 1000:
        return "fail"
    data = {"chat_id": config.TELEGRAM_CHAT_ID}
    if caption:
        data.update(caption=caption, parse_mode="HTML")
    r = _post_telegram("sendPhoto", "שליחת תמונה לטלגרם", data=data,
                       files={"photo": ("radar.png", png_bytes, "image/png")}, timeout=20)
    if r in ("ok", "maybe"):
        log_sent(caption, "alert", photo=True)
    return "fail" if r == "bad_html" else r


def deliver(png_bytes, msg):
    """תמונה עם כיתוב, ואם נכשלה בוודאות - טקסט. מחזיר ok / maybe / fail"""
    LAST.clear()     # "maybe" לא מחזיר מזהה: לא לעדכן בטעות הודעה ישנה
    r = send_telegram_photo(png_bytes, msg)
    return r if r != "fail" else send_telegram(msg)



def edit_message(message_id, kind, message):
    """3.2: עריכת הודעה קיימת (בלי צלצול). kind="photo" עורך את הכיתוב. מחזיר ok / maybe / fail.
    3.5: הבוט כבר לא עורך התראות (עדכונים נשלחים כהודעות חדשות). נשאר לשימוש ידני בלבד"""
    base = {"chat_id": config.TELEGRAM_CHAT_ID, "message_id": message_id, "parse_mode": "HTML"}
    if kind == "photo":
        if len(message) > 1000:
            return "fail"
        r = _post_telegram("editMessageCaption", "עדכון הודעה", json={**base, "caption": message}, timeout=(5, 20))
    else:
        r = _post_telegram("editMessageText", "עדכון הודעה",
                           json={**base, "text": message, "disable_web_page_preview": True}, timeout=(5, 20))
    return "fail" if r == "bad_html" else r
