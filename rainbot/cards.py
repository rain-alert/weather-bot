"""כרטיס ציון לכל גל גשם (3.5 ל1), והסיכום שלהם בהודעת "הגשם נגמר" (5.0: הופרד מ-learn.py)"""
import statistics
from datetime import timedelta

from . import season
from .config import LEARN_CARDS_MAX, LEARN_WINDOW_MIN
from .learn_state import _learn
from .storage import parse_ts


def wave_note(state, what, now, arr=None):
    """3.5 ל1: כל הודעה על גשם שמתקרב נרשמת בגל הנוכחי: התראה (alert), עדכון, או "כבר לא צפוי" (cancel).
    בהתחלת הגשם (או כשעבר זמן בלי גשם) הגל נסגר לכרטיס ציון"""
    lr = _learn(state)
    w = lr.get("wave")
    t = now.isoformat(timespec="seconds")
    a = arr.isoformat(timespec="seconds") if arr is not None else None
    if what == "alert" and (not w or (parse_ts(w.get("start")) and
                                      now - parse_ts(w["start"]) > timedelta(minutes=LEARN_WINDOW_MIN))):
        lr["wave"] = {"start": t, "first": a, "last": a, "msgs": 1, "upd": 0, "cancel": False}
        return lr["wave"]
    if not w:
        return None
    w["msgs"] = w.get("msgs", 0) + 1
    if what != "alert":
        w["upd"] = w.get("upd", 0) + 1
    if what == "cancel":
        w["cancel"] = True
    else:
        w["cancel"] = False
        if a:
            w["last"] = a
            w["first"] = w.get("first") or a
    return w


def _mins(a, b):
    return round((a - b).total_seconds() / 60.0)


def _card(lr, card):
    lr["cards"] = (lr.get("cards", []) + [card])[-LEARN_CARDS_MAX:]
    return card


def _card_onset(lr, onset, lead_alert):
    """גשם התחיל: כרטיס "פגיעה" לגל הפתוח (כמה זמן מראש, כמה טעו ההודעה הראשונה והעדכון האחרון, כמה
    הודעות), או "פספוס" כשלא הייתה התראה מראש"""
    w = lr.get("wave")
    ws = parse_ts((w or {}).get("start"))
    on = onset.isoformat(timespec="minutes")
    if w and ws and timedelta(0) <= onset - ws <= timedelta(minutes=LEARN_WINDOW_MIN):
        first, last = parse_ts(w.get("first")), parse_ts(w.get("last"))
        lr.pop("wave", None)
        return _card(lr, {"onset": on, "res": "hit", "lead": _mins(onset, ws),
                          "first_err": _mins(onset, first) if first else None,
                          "last_err": _mins(onset, last) if last else None,
                          "msgs": w.get("msgs", 1), "upd": w.get("upd", 0), "cancel": bool(w.get("cancel"))})
    if lead_alert is None:
        return _card(lr, {"onset": on, "res": "miss", "msgs": 0})
    return _card(lr, {"onset": on, "res": "hit", "lead": lead_alert})     # התראה בלי מעקב (למשל "כעת" קודם)


def _close_wave(lr, now):
    """גל שעבר את חלון הבדיקה בלי גשם: "שווא". אם הבוט כבר אמר "כבר לא צפוי" זה נרשם (cancel)"""
    w = lr.get("wave")
    ws = parse_ts((w or {}).get("start"))
    if not w or ws is None or now - ws <= timedelta(minutes=LEARN_WINDOW_MIN):
        return None
    lr.pop("wave", None)
    return _card(lr, {"start": w["start"][:16], "res": "false", "msgs": w.get("msgs", 1),
                      "upd": w.get("upd", 0), "cancel": bool(w.get("cancel"))})


def card_lines(lr, since=""):
    """שורות לסיכום "הגשם נגמר": כרטיס לכל גל מאז הסיכום הקודם"""
    out = []
    for c in lr.get("cards", []):
        key = c.get("onset") or c.get("start") or ""
        if key <= since:
            continue
        hhmm = key[11:16]
        if c["res"] == "hit":
            parts = [f"התראה {c['lead']} דק' לפני"]
            if c.get("first_err") is not None:
                parts.append(f"ההודעה הראשונה {_err_word(c['first_err'])}")
            if c.get("upd") and c.get("last_err") is not None:
                parts.append(f"העדכון האחרון {_err_word(c['last_err'])}")
            if c.get("msgs"):
                parts.append(f"{c['msgs']} הודעות" if c["msgs"] != 1 else "הודעה אחת")
            out.append(f"• גל {hhmm}: " + " · ".join(parts))
        elif c["res"] == "miss":
            out.append(f"• גל {hhmm}: בלי התראה מראש (פספוס)")
        else:
            tail = ", והבוט ביטל אותה" if c.get("cancel") else ""
            out.append(f"• התראה {hhmm}: לא ירד גשם (שווא{tail})")
    return out


def _err_word(e):
    if abs(e) <= 3:
        return "מדויקת"
    return f"טעתה ב-{abs(e)} דק' ({'הגשם הגיע מאוחר יותר' if e > 0 else 'הגשם הגיע מוקדם יותר'})"


def _alert_sample(lr, ev):
    """הדגימה של ההתראה (מוקדמת/מיידית) שנשלחה לפני הגשם הזה, אם יש"""
    on = parse_ts(ev.get("onset"))
    best = None
    for x in lr.get("samples", []):
        made = parse_ts(x.get("m"))
        if (on and made and x.get("alert") in ("early", "imminent")
                and abs((made + timedelta(minutes=x["obs"]) - on).total_seconds()) < 90):
            best = best or x
    return best


def summary_lines(state):
    """שורות לסיכום אחרי אירוע (בהודעת "הגשם נגמר"). 30.11: כל הגלים מאז הסיכום הקודם, לא רק האחרון,
    ושורה על ההתראה שנשלחה בפועל (ולא רק על החיזויים הפנימיים)"""
    lr = state.get("learn") or {}
    ev = lr.get("last_event")
    if not ev or lr.get("reported") == ev["onset"]:
        return []
    rep = lr.get("reported") or ""
    evs = [e for e in lr.get("events", []) if e.get("onset", "") > rep] or [ev]
    lines = ["", "📊 <b>מה למדנו מהאירוע</b>"]
    cards = card_lines(lr, rep[:16])
    lines += cards           # 3.5 ל1: כרטיס ציון לכל גל (במקום שורת "ההתראה יצאה X דק' לפני")
    for e in (evs if not cards else []):
        at = e["onset"][11:16] if len(evs) > 1 else ""
        pre = f"גשם {at}: " if at else ""
        if e.get("alert_lead") is not None:
            line = f"• {pre}ההתראה יצאה {e['alert_lead']} דק' לפני שהגשם התחיל אצלך"
            a = _alert_sample(lr, e)
            if a:
                line += (", והגשם הגיע בתוך הטווח שנמסר" if a.get("inside") else
                         f" (נחזה בעוד {a['pred']} דק', הגיע אחרי {a['obs']:.0f})")
            lines.append(line)
        else:
            lines.append(f"• {pre}הגשם התחיל בלי התראה מוקדמת (נרשם כפספוס)")
    samples = [e for e in evs if e.get("abs_err_med") is not None]
    if samples:
        e = samples[-1] if len(samples) == 1 else None
        if e:
            side = "מוקדם" if e["err_med"] < 0 else "מאוחר"
            lines.append(f"• כל החיזויים של הבוט (גם כאלה שלא נשלחו): טעות חציונית {e['abs_err_med']:.0f} דק'"
                         + (f", הגשם הגיע {side} מהם" if abs(e["err_med"]) >= 2 else "")
                         + (f", {int(round(e['inside'] * 100))}% בטווח" if e.get("inside") is not None else ""))
        else:
            ins = [e["inside"] for e in samples if e.get("inside") is not None]
            lines.append(f"• כל החיזויים של הבוט (גם כאלה שלא נשלחו): טעות חציונית "
                         f"{statistics.median([e['abs_err_med'] for e in samples]):.0f} דק'"
                         + (f", {int(round(statistics.mean(ins) * 100))}% בטווח" if ins else ""))
    s0, s1 = evs[0]["scale"][0], evs[-1]["scale"][1]
    if abs(s1 - s0) >= 0.01:
        lines.append(f"• כיול זמני ההגעה עודכן: {s0:.2f} ← {s1:.2f}")
    names = {"nearby_dbz": ("סף \"גשם באזור\"", " dBZ"), "solo_p": ("סף החיזוי לנקודה", "")}
    for ch in ((lr.get("thr") or {}).get("changes") or []):
        if ch.get("t", "") >= evs[0]["onset"] and ch["k"] in names:
            name, unit = names[ch["k"]]
            fmt = (lambda v: f"{v:.0f}{unit}") if ch["k"] == "nearby_dbz" else (lambda v: f"{round(v * 100)}%")
            lines.append(f"• {name} עודכן: {fmt(ch['from'])} ← {fmt(ch['to'])}")
    n = season.totals(state)         # המדד הרשמי, אותם מספרים כמו באתר האישי. הספירה של הלמידה מחמירה מדי
    if n and (n["false"] or n["missed"]):
        lines.append(f"• התראות שווא העונה: {n['false']} · פספוסים: {n['missed']}")
    return lines


def mark_reported(state):
    lr = state.get("learn") or {}
    if lr.get("last_event"):
        lr["reported"] = lr["last_event"]["onset"]
