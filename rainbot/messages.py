"""נוסחי ההודעות בטלגרם (3.2: נוסח חדש, קצר וברור).

מבנה קבוע לכל התראה:
  שורה 1  כותרת: מה קורה (אימוג'י + משפט קצר)
  שורה 2  מתי: שעה בשעון, ובסוגריים בעוד כמה דקות
  שורה 3  כמה חזק ולאן זה הולך (מתחזק / נחלש)
  שורה 4  מאיפה ובאיזו מהירות
  שורה 5  ודאות, ואישור ממקור נוסף אם יש
  שורה 6  מה כדאי לעשות (רק כשזה רלוונטי)
"""
import math
from datetime import datetime, timedelta

import numpy as np

from .analysis import compass, dbz_to_mmh, intensity_label
from .config import (CHANCE_CAL, CHANCE_FRAMES, CLOSE_RAIN_DBZ, CLOSE_RAIN_KM, DISPLAY_HALF_MAX, DISPLAY_HALF_MIN, DISPLAY_WIDE_HALF, DISPLAY_WIDE_NC_P, IMMINENT_MIN, MAYBE_P, NC_MISS_P,
                     THRESH_DBZ, VERSION)

FOOTER_LINK = "<a href=\"https://www.rainviewer.com\">Weather data by Rain Viewer</a>"
FOOTERS = {"rainviewer": FOOTER_LINK,
           "ims": "<a href=\"https://ims.gov.il/he/RadarSatellite\">מכ\"ם השירות המטאורולוגי</a>"}
_SOURCE = {"name": "rainviewer"}


def set_source(name):
    """3.2: מקור המכ"ם של הריצה הנוכחית (לשורת המקור בהודעות)"""
    _SOURCE["name"] = name if name in FOOTERS else "rainviewer"
TREND_WORD = {"up": "ומתחזק 📈", "down": "ונחלש 📉", "steady": "ויציב"}
CONF_WORD = {3: "ודאות גבוהה 🟢", 2: "ודאות בינונית 🟡"}
CONF_TIME_WORD = {"high": "ביטחון בזמן: גבוה", "medium": "ביטחון בזמן: בינוני", "low": "ביטחון בזמן: נמוך"}
BOOST_WORD = {"forecast": "אושר בתחזית", "ims": "אושר במד הגשם", "near": "הגשם כבר מעל הבית",
              "nowcast": "החיזוי לנקודה בטוח", "nowcast_most": "רוב תרחישי התנועה מגיעים לבית", "radar_ims": "מכ\"ם השירות המטאורולוגי רואה גשם מעל הבית",
              "radar_rainviewer": "RainViewer רואה גשם מעל הבית", "nearby": "גשם באזור"}
TIP = {"early": "💡 יש זמן להתארגן: כביסה, חלונות, מטרייה.",
       "imminent": "☂️ זה הזמן להכניס כביסה ולקחת מטרייה."}


def arrival_text(now, lo, hi):
    """חלון ההגעה בשעון: "בין 21:00 ל-21:20", או "סביב 21:05" כשהטווח צר"""
    a, b = (now + timedelta(minutes=lo)).strftime("%H:%M"), (now + timedelta(minutes=hi)).strftime("%H:%M")
    if abs(hi - lo) < 5:
        return f"סביב {(now + timedelta(minutes=(lo + hi) / 2)).strftime('%H:%M')}"
    return f"בין {a} ל-{b}"


def wide_window(res):
    """3.4: ודאות בינונית (ציון מתחת ל-3, והחיזוי לנקודה לא בטוח) -> טווח רחב יותר בהודעה"""
    nc = res.get("nowcast") or {}
    return (res.get("score") or 0) < 3 and (nc.get("p") or 0.0) < DISPLAY_WIDE_NC_P


def display_eta(eta, eta_mid, age_min, wide=False):
    """2.12: זמן ההגעה כפי שמוצג: (בעוד כמה דקות, תחילת הטווח, סוף הטווח), בדקות מעכשיו.
    החיזוי מחזיק טווח של 80% מהתרחישים (p10-p90), ובבוקר 2.12 הוא הגיע ל-17-61 ו-2-61 דקות: נכון,
    אבל חסר תועלת. מציגים את החציון, וסביבו טווח צר (5-10 דקות לכל צד) שהוא בערך רבע מהטווח המלא.
    לפי הנתונים של 2.12, החציון היה בטווח 10 דקות מהזמן האמיתי בערך בחצי עד שני שליש מהמקרים"""
    lo, hi = eta
    mid = eta_mid if eta_mid is not None else (lo + hi) / 2.0
    mid = max(0, int(round(mid - age_min)))
    h_min, h_max = DISPLAY_WIDE_HALF if wide else (DISPLAY_HALF_MIN, DISPLAY_HALF_MAX)
    half = int(min(h_max, max(h_min, round((hi - lo) / 4.0))))
    return mid, max(0, mid - half), mid + half


def shown_eta(res, age_min):
    """הטווח שמוצג להתראה: הטווח שנלמד (5.1, רק כשהוא פעיל), או הרגיל"""
    if res.get("band") and not res.get("nearby"):
        lo, hi = (max(0, int(round(x - age_min))) for x in res["band"])
        return max(0, int(round(res["eta_mid"] - age_min))), lo, hi
    return display_eta(res["eta"], res.get("eta_mid"), age_min, wide_window(res) or (res.get("conf") or {}).get("level") == "low")


def shown_now(res):
    """5.1: מה שהבוט מציג היום על הפריים, להשוואה עם מה שנלמד: (טווח בדקות מזמן הפריים, סיכוי), כל אחד או None"""
    p = (res.get("nowcast") or {}).get("p")
    timed = res.get("stage") in ("early", "imminent") and res.get("eta") and res.get("boost") != "nearby"
    return shown_eta(dict(res, band=None), 0)[1:] if timed else None, None if p is None else chance(p, CHANCE_FRAMES)


def eta_line(now, mid, lo, hi, prefix="מגיע"):
    """שורת הזמן: ⏱️ מגיע בעוד ~15 דק' (בין 10:20 ל-10:35)"""
    if mid <= 1:
        return f"⏱️ {prefix} <b>ממש עכשיו</b>"
    return f"⏱️ {prefix} <b>בעוד ~{mid} דק'</b> ({arrival_text(now, lo, hi)})"


CLOSE_RAIN_MIN_ETA = 12    # עד 12 דקות "בעוד ~10 דק'" כבר אומר את זה (2.12)


def close_rain(res):
    """2.12: גשם ממש קרוב (עד 4 ק"מ). ב-07:40 נכתב "מגיע בעוד 15-52 דק'" כשגשם כבר היה 3 ק"מ מהבית
    (החיזוי עקב אחרי אזור גשם רחוק יותר), וב-07:44 התחיל לרדת.
    3.5: סף קבוע של 20 dBZ (היה הסף הנלמד של "גשם באזור", 23-25). ב-4.12 03:57 (גל 25) נשלח "תא גשם
    בעוד ~19 דק'" כשהמכ"ם הראה 27 dBZ עד 4 ק"מ, ובגל 26 גשם של 20-24 dBZ עמד 3-4 ק"מ מהבית"""
    v = (res.get("diag") or {}).get("max_dbz_4km")
    return v is not None and v >= CLOSE_RAIN_DBZ and res.get("close_ok", True)     # 5.0: שני פריימים ברצף


def chance(p, table=CHANCE_CAL):
    """הסיכוי כפי שהוא באמת, ולא חלק התרחישים. 5.5: נמדד מול מדי הגשם ב-35 תחנות. כשכל 40 התרחישים מגיעים לבית
    ירד גשם ב-90% מהפעמים, וכשרק מעטים מגיעים, עדיין בכמעט חצי מהן"""
    return float(np.interp(p, *zip(*table)))


def _maybe(res):
    """5.0: סיכוי מכויל מתחת ל-MAYBE_P: הכותרת אומרת "ייתכן" """
    p = (res.get("nowcast") or {}).get("p")
    if p is not None and res.get("chance60") is not None:
        return res["chance60"] < MAYBE_P
    return p is not None and chance(p) < MAYBE_P


def expected_dbz(res):
    """5.0: העוצמה שצפויה מעל הבית (החיזוי לנקודה), ולא שיא המערכת כולה. "גשם עז מאוד, ייתכנו ברקים וברד" נכתב
    לפי מרכז הקו גם כשרק הקצה שלו היה בדרך לכאן"""
    peak = res.get("peak_dbz") or THRESH_DBZ
    nc = (res.get("nowcast") or {}).get("peak_dbz")
    return peak if res.get("stage") == "now" or not nc else max(THRESH_DBZ, min(peak, nc))


def unclear_line(now, rng, title=True):
    """3.5: זמן ההגעה קופץ בין פריימים: טווח בשעון במקום מספר אחד"""
    lo, hi = rng
    lo = max(lo, now)
    if hi - lo < timedelta(minutes=5):
        hi = lo + timedelta(minutes=5)
    head = "<b>זמן ההגעה לא ברור</b>: כנראה" if title else "כנראה"
    return f"⏱️ {head} בין {lo.strftime('%H:%M')} ל-{hi.strftime('%H:%M')} (החיזוי קופץ בין פריימים)"


def _hhmm(iso):
    try:
        return datetime.fromisoformat(iso).strftime("%H:%M")
    except (TypeError, ValueError):
        return None


def _footer(radar_time, age_min=None):
    """4.0: גם גיל הנתון (זמן המדידה של המכ"ם, לא זמן ההורדה)"""
    age = f" (לפני {int(round(age_min))} דק')" if age_min is not None and age_min >= 1 else ""
    return f"<i>🛰️ מכ\"ם {radar_time.strftime('%H:%M')}{age} · {FOOTERS[_SOURCE['name']]}</i>"


def intensity_line(dbz, trend=None):
    t = f" {TREND_WORD[trend]}" if trend in TREND_WORD else ""
    return f"💧 {intensity_label(dbz)}{t} (~{dbz_to_mmh(dbz):.0f} מ\"מ/שעה)" if dbz_to_mmh(dbz) >= 1.5 \
        else f"💧 {intensity_label(dbz)}{t}"


def direction_line(m, dist_km, cell=False):
    frm = compass((math.degrees(math.atan2(m["vx"], m["vy"])) + 180) % 360)
    what = "התא" if cell else "הגשם"
    return f"🧭 {what} מגיע מ{frm}, ~{m['speed']:.0f} קמ\"ש · {dist_km:.0f} ק\"מ מכאן"


def confidence_line(score, boost=None, agree=None, note=None):
    parts = [CONF_WORD.get(score, "ודאות נמוכה 🔴")]
    if boost in BOOST_WORD:
        parts.append(BOOST_WORD[boost])
    elif agree is True:
        parts.append("התחזית מסכימה")
    if note:
        parts.append(note)
    return "🎯 " + " · ".join(parts)


def gauge_line(gauge):
    if gauge and gauge.get("ok") and (gauge.get("mm") or 0) > 0:
        return f"🌧️ מד הגשם ב{gauge['station']} מודד גשם: {gauge['mm']:.1f} מ\"מ ב-10 הדקות האחרונות"
    return None


def nowcast_line(nc, learned=None):
    """3.2: שורת החיזוי לנקודה: הסיכוי שיירד גשם אצלך, וכמה זמן הוא צפוי להימשך. learned (5.1): הסיכוי לשעה הקרובה
    שנלמד מכל האירועים, רק כשהוא פעיל"""
    if not nc:
        return None
    p = int(round((chance(nc["p"]) if learned is None else learned) * 20) * 5)
    if nc["p"] < NC_MISS_P and learned is None:
        return f"📍 ייתכן שהגשם יחלוף לידך (סיכוי {p}% שיגיע ממש אלייך)"
    line = f"📍 סיכוי {p}% שיירד ממש אצלך" + ("" if learned is None else " בשעה הקרובה")
    if nc.get("dur") and nc["dur"] >= 5:
        dur = nc["dur"]
        how_long = "יותר משעה" if dur >= 60 else f"כ-{max(5, int(round(dur / 5) * 5))} דק'"
        line += f" · צפוי להימשך {how_long}"
    return line


def _on_the_way(is_cell, maybe):
    if maybe:
        return "🌦️ <b>ייתכן שתא גשם יגיע לגבעת שמואל</b>" if is_cell else "🌦️ <b>ייתכן גשם בגבעת שמואל</b>"
    return "🌦️ <b>תא גשם מתקרב לגבעת שמואל</b>" if is_cell else "🌧️ <b>גשם בדרך לגבעת שמואל</b>"


def build_message(res, radar_time, now, gauge=None, why=None):
    """התראת גשם (מוקדמת / מיידית / כעת, ממערכת או מתא). why="intensify" = הגשם הפך לחזק"""
    src = res.get("src") or "system"
    cell = res.get("cell") or {}
    is_cell = src == "cell"
    popup = is_cell and cell.get("popup")
    stage = res["stage"]
    m = res.get("motion_used")
    dbz, maybe = expected_dbz(res), stage != "now" and _maybe(res)
    age_min = max(0.0, (now - radar_time).total_seconds() / 60.0)

    shown = None
    if stage != "now" and res.get("eta"):
        shown = shown_eta(res, age_min)
    # 3.5: גם בהתראה מיידית (גל 25: "תא גשם בעוד ~19 דק'" עם 27 dBZ עד 4 ק"מ), לא רק כשזה רחוק מ-20 דק'
    close = stage != "now" and not popup and close_rain(res) and shown and shown[0] > CLOSE_RAIN_MIN_ETA
    unclear = res.get("unclear") if (stage != "now" and shown and not popup and not res.get("nearby")) else None

    if why == "heavy_soon":
        # 3.6.1: גשם חזק בדרך באמצע גשם רציף (6.12 20:20, 20:51)
        # 4.2 (C): ניסוח זהיר. מאז 7.11 רק 2 מתוך 21 הודעות כאלה הגיעו ל-40+ dBZ מעל הבית (בחיים 0 מתוך 4)
        head = "⛈️ <b>ייתכן גשם חזק יותר בקרוב בגבעת שמואל</b>"
    elif why == "intensify":
        head = "⛈️ <b>הגשם מתחזק: גשם חזק עכשיו בגבעת שמואל</b>"
    elif why == "heavier_soon" and stage != "now":
        # 3.5: אחרי "יורד גשם", כשעוד מטפטף: לא "גל חדש" אלא "גשם חזק יותר בדרך" (גלים 23, 24, 27 ב-4.12)
        head = "🌧️ <b>עכשיו מטפטף, וגשם חזק יותר בדרך</b>"
    elif popup:
        head = ("☔ <b>תא גשם נוצר עכשיו מעל גבעת שמואל</b>" if stage == "now"
                else "⚡ <b>תא גשם נוצר ממש ליד גבעת שמואל</b>")
    elif stage == "now":
        head = "☔ <b>יורד גשם בגבעת שמואל</b>" if not is_cell else "☔ <b>תא גשם מעל גבעת שמואל</b>"
    elif res.get("nearby") and res.get("nearby_eta") is not None and m:
        # 3.4: הגשם זז בכיוון ברור (04:18 ב-3.12 נכתב "לא זז בכיוון ברור" כשהגשם נע ב-43 קמ"ש אלינו)
        frm = compass((math.degrees(math.atan2(m["vx"], m["vy"])) + 180) % 360)
        head = f"🌦️ <b>גשם מתקרב מ{frm}, {res['front_km']:.0f} ק\"מ מגבעת שמואל</b>"
    elif res.get("nearby"):
        head = f"🌦️ <b>גשם באזור, {res['front_km']:.0f} ק\"מ מגבעת שמואל</b>"
    elif unclear:
        head = _on_the_way(is_cell, maybe)
    elif stage == "imminent" and shown and shown[0] > 1:
        # 2.12: הכותרת מאותו מספר כמו שורת הזמן (ב-08:37: "בעוד כמה דקות" עם טווח של 10-77 דק')
        what = ("ייתכן תא גשם" if maybe else "תא גשם מגיע") if is_cell else "ייתכן גשם" if maybe else "גשם"
        head = f"⚠️ <b>{what} בעוד דקות ספורות (~{shown[0]} דק')</b>"
    elif stage == "imminent":
        head = "⚠️ <b>גשם בעוד כמה דקות</b>" if not is_cell else "⚠️ <b>תא גשם מגיע בעוד כמה דקות</b>"
    else:
        head = _on_the_way(is_cell, maybe)
    lines = [head, ""]

    if popup and stage != "now":
        lines.append(f"⏱️ <b>עלול להתחיל בכל רגע</b> · התא נמצא {res['front_km']:.0f} ק\"מ מכאן")
    elif res.get("nearby") and res.get("nearby_eta") is not None and m:
        n_eta = max(0, int(round(res["nearby_eta"] - age_min)))
        lines.append("⏱️ <b>עלול להגיע בכל רגע</b>" if n_eta <= 1 else
                     f"⏱️ אם ימשיך כך, מגיע <b>בעוד ~{n_eta} דק'</b> (הערכה גסה, לפי מרחק ומהירות)")
    elif res.get("nearby"):
        lines.append("⏱️ <b>עלול להגיע בכל רגע</b> · הגשם לא זז בכיוון ברור, אז אין זמן הגעה מדויק")
    elif close:
        lines.append(f"⏱️ <b>עלול להתחיל בכל רגע</b> · יש גשם במרחק של עד {CLOSE_RAIN_KM:.0f} ק\"מ מכאן")
        lines.append(unclear_line(now, unclear) if unclear else eta_line(now, *shown, prefix="הגשם העיקרי"))
    elif unclear:
        lines.append(unclear_line(now, unclear))
    elif why == "heavy_soon" and (stage == "now" or not shown):
        lines.append("⏱️ <b>עלול להגיע בכל רגע</b> · גשם חזק נמצא עד 10 ק\"מ מכאן ונע לכיוון שלנו")
    elif shown and why == "heavy_soon":
        lines.append(eta_line(now, *shown, prefix="הגשם החזק מגיע"))
    elif shown and why == "heavier_soon":
        lines.append(eta_line(now, *shown, prefix="הגשם החזק יותר מגיע"))
    elif shown:
        lines.append(eta_line(now, *shown))
    if shown and not popup and not res.get("nearby") and not unclear and (res.get("conf") or {}).get("level") \
            and lines[-1].startswith("⏱️") and shown[0] > 1:
        lines[-1] += f" · {CONF_TIME_WORD[res['conf']['level']]}"     # 4.0: ביטחון בזמן ההגעה
    lines.append(intensity_line(dbz, res.get("trend")))
    if stage != "now" and not popup and m:
        lines.append(direction_line(m, res["front_km"], is_cell))
    if stage != "now" and not is_cell:
        ncl = nowcast_line(res.get("nowcast"), res.get("chance60"))
        if ncl:
            lines.append(ncl)
    g = gauge_line(gauge)
    if g:
        lines.append(g)
    note = None
    if popup:
        note = f"תא חדש, נצפה ב-{cell.get('n', 2)} פריימים"
    elif is_cell:
        note = "תא מקומי, הגשם יכול להיות קצר"
    agree = res.get("forecast_agree") if stage != "now" else None
    boost = res.get("boost")
    if boost == "nowcast" and ((res.get("nowcast") or {}).get("p") or 0.0) < DISPLAY_WIDE_NC_P:
        boost = "nowcast_most"       # 5.5: "בטוח" נכתב רק מ-80%
    lines.append(confidence_line(min(res["score"], 2) if maybe else res["score"], boost, agree, note))
    tip = TIP.get(stage) if why not in ("intensify", "heavy_soon") else None
    if tip:
        lines.append(tip)
    if why == "heavy_soon":
        core = max(res.get("peak_dbz") or dbz, (res.get('diag') or {}).get('max_dbz_10km') or 0)
        lines.append(f"🔎 ליבה של {core:.0f} dBZ עד 10 ק\"מ מכאן. לרוב היא נחלשת עד שמגיעה, אז זו אפשרות ולא ודאות.")
    if why == "intensify":
        lines.append("⚡ ייתכנו הצפות מקומיות. כדאי להישאר בפנים עד שיחלש.")
    lines += ["", _footer(radar_time, age_min)]
    return "\n".join(lines)


def _small_footer(radar_time):
    return f"<i>🛰️ מכ\"ם {radar_time.strftime('%H:%M')}</i>"


def delayed_message(now, radar_time, km, until):
    """5.0: במקום ביטול, כשיש עוד גשם קרוב"""
    return ("⏳ <b>עדכון: הגשם מתעכב, ואולי יחלוף לידך</b>\n"
            f"עדיין יש גשם במרחק {km:.0f} ק\"מ מכאן, אבל כרגע הוא לא מתקדם ישר אלינו.\n"
            f"אם לא יתחיל עד {until.strftime('%H:%M')}, כנראה שהוא עבר לידנו.\n\n" + _small_footer(radar_time))


def stalled_message(now, radar_time, km, arr):
    """5.0: הודעה אחת על קו גשם שעומד קרוב, במקום שרשרת של "מאוחר ב-X דק'" """
    return (f"⏸️ <b>עדכון: הגשם נתקע במרחק {km:.0f} ק\"מ מכאן</b>\n"
            f"הוא נע לאט מאוד, ולכן אין שעה מדויקת. הערכה גסה: סביב {arr.strftime('%H:%M')}.\n"
            "תגיע הודעה כשהוא יתקרב עד 4 ק\"מ, או כשיתחיל לרדת.\n\n" + _small_footer(radar_time))


def live_cancel_message(radar_time, now):
    """3.2: הגשם כבר לא בדרך (שינה כיוון או התפוגג). 3.5: הודעה חדשה בתשובה להתראה, לא עריכה"""
    return ("❎ <b>עדכון: הגשם כבר לא צפוי להגיע לגבעת שמואל</b>\n"
            "המערכת שינתה כיוון או התפוגגה. אם היא תחזור, תגיע הודעה.\n\n" + _small_footer(radar_time))


UPDATE_HEAD = {"update": "עדכון: הגשם צפוי", "urgent": "עדכון: הגשם מקדים, צפוי",
               "urgent_late": "עדכון: הגשם מתעכב, צפוי",
               "back": "עדכון: הגשם שוב בדרך, צפוי", "settled": "עדכון: זמן ההגעה התבהר, הגשם צפוי",
               "kind_changed": "עדכון: הגשם בדרך אלינו, צפוי"}


def update_message(why, now, radar_time, arr, old_arr=None):
    """3.5: הודעת עדכון חדשה (בתשובה להתראה המקורית). arr / old_arr = זמן הגעה בשעון.
    🔄 עדכון: הגשם צפוי בעוד ~25 דק' (שעת הגעה משוערת: 07:30)
    ⏪ מוקדם ב-15 דק' ממה שנאמר קודם (07:45)"""
    mins = max(0, int(round((arr - now).total_seconds() / 60.0)))
    head = UPDATE_HEAD.get(why, UPDATE_HEAD["update"])
    if mins <= 1:
        lines = ["🔄 <b>עדכון: הגשם מגיע ממש עכשיו</b>"]
    else:
        lines = [f"🔄 <b>{head} בעוד ~{mins} דק'</b> (שעת הגעה משוערת: {arr.strftime('%H:%M')})"]
    if old_arr is not None and why in ("update", "urgent", "urgent_late", "settled"):
        d = int(round((arr - old_arr).total_seconds() / 60.0))
        if d < 0:
            lines.append(f"⏪ מוקדם ב-{-d} דק' ממה שנאמר קודם ({old_arr.strftime('%H:%M')})")
        elif d > 0:
            lines.append(f"⏩ מאוחר ב-{d} דק' ממה שנאמר קודם ({old_arr.strftime('%H:%M')})")
    if mins <= IMMINENT_MIN:
        lines.append(TIP["imminent"])
    lines += ["", _small_footer(radar_time)]
    return "\n".join(lines)


def update_unclear_message(now, radar_time, rng):
    """3.5: החיזוי קופץ (גל 26): הודעה אחת עם טווח, ושקט עד שזה מתבהר או שהגשם מתקרב"""
    return "\n".join(["🔄 <b>עדכון: זמן ההגעה לא ברור</b>", unclear_line(now, rng, title=False),
                      "הגשם נע לאט או משנה כיוון. תגיע הודעה כשזה יתבהר, או כשהגשם יתקרב.",
                      "", _small_footer(radar_time)])


def update_close_message(now, radar_time):
    """3.5: יש גשם של 20+ dBZ עד 4 ק"מ מהבית, וההודעה האחרונה אמרה שזה עוד רחוק"""
    return "\n".join([f"⚠️ <b>עדכון: יש גשם במרחק של עד {CLOSE_RAIN_KM:.0f} ק\"מ, עלול להתחיל בכל רגע</b>",
                      TIP["imminent"], "", _small_footer(radar_time)])


def watch_message(res, radar_time, now):
    """3.2: "מעקב" - מערכת גשם בים, כשעה לפני שהיא אמורה להגיע"""
    w = res["watch"]
    age_min = max(0.0, (now - radar_time).total_seconds() / 60.0)
    lo, hi = (max(0, int(round(x - age_min))) for x in w["eta"])
    mid = max(0, int(round((w.get("eta_mid") if w.get("eta_mid") is not None else (lo + hi) / 2) - age_min)))
    lines = ["🔭 <b>זיהוי מוקדם: מערכת גשם בדרך לגבעת שמואל</b>", "",
             f"⏱️ אם תמשיך כך, תגיע <b>בעוד כ-{mid} דק'</b> (בערך {arrival_text(now, lo, hi)})",
             intensity_line(w["peak_dbz"], w.get("trend"))]
    if res.get("motion"):
        lines.append(direction_line(res["motion"], w["front_km"]))
    ncl = nowcast_line(res.get("nowcast"), res.get("chance60"))
    if ncl:
        lines.append(ncl)
    lines += ["📡 תחזית המודלים מסכימה שיירד גשם באותו זמן",
              "ℹ️ זה רק זיהוי ראשון, הזמן עוד לא מדויק. כשהגשם יתקרב תגיע התראה עם זמן מדויק.", "",
              _footer(radar_time)]
    return "\n".join(lines)


def radar_down_message(since, err):
    t = since.strftime("%H:%M") if since else "?"
    return ("🚫 <b>הבוט לא רואה מכ\"ם כרגע</b>\n\n"
            f"מאז {t} אין נתוני מכ\"ם תקינים ({err}).\n"
            "⚠️ עד שהמכ\"ם יחזור <b>לא יישלחו התראות גשם</b>, גם אם יורד גשם.\n"
            "💡 בינתיים כדאי להציץ בשמיים או באתר השירות המטאורולוגי.\n"
            "תגיע הודעה כשהמכ\"ם יחזור.")


def radar_up_message(radar_time):
    return (f"✅ <b>המכ\"ם חזר</b>\n\nהבוט שוב רואה מכ\"ם (פריים {radar_time.strftime('%H:%M')}) "
            "וחוזר לשמור על גבעת שמואל.")


def primary_down_message(since):
    """5.0: המכ"ם הראשי לא עונה שעה, והבוט ממשיך על הגיבוי"""
    return ("📡 <b>המכ\"ם הישראלי לא עונה כבר שעה</b>\n\n"
            f"מאז {since.strftime('%H:%M')} הבוט עובד עם מכ\"ם הגיבוי (RainViewer). ההתראות ממשיכות, אבל הן פחות "
            "מדויקות: הגיבוי מציג לפעמים גשם קרוב רחוק מדי.\nתגיע הודעה כשהמכ\"ם הישראלי יחזור.")


def primary_up_message():
    return "✅ <b>המכ\"ם הישראלי חזר</b>\n\nההתראות שוב מבוססות עליו."


def run_gap_message(prev, now):
    """5.0: הבוט לא רץ, ולכן ייתכן שפוספסה התראה"""
    mins = int(round((now - prev).total_seconds() / 60))
    return ("⏸️ <b>הבוט חזר לעבוד אחרי הפסקה</b>\n\n"
            f"הוא לא רץ בין {prev.strftime('%H:%M')} ל-{now.strftime('%H:%M')} ({mins} דק'). "
            "אם התחיל גשם בזמן הזה, לא הגיעה עליו התראה.")


def headsup_message(fsum):
    start = _hhmm(fsum.get("next_rain"))
    lines = ["🌦️ <b>צפוי גשם בשעות הקרובות</b>", ""]
    if start:
        lines.append(f"⏱️ לפי התחזית, החל מסביבות <b>{start}</b>")
    lines += [f"📊 סיכוי {fsum['prob']}% · כ-{fsum['mm_3h']:.1f} מ\"מ ב-3 השעות הקרובות",
              "ℹ️ זו תחזית, לא מכ\"ם. כשהגשם יתקרב תגיע התראה עם זמן מדויק.", "",
              "<i>📡 תחזית: Open-Meteo</i>"]
    return "\n".join(lines)


def rain_end_message(fsum):
    lines = ["🌤️ <b>הגשם בגבעת שמואל נגמר</b>", "",
             "✅ אין גשם בטווח 10 ק\"מ, ואין גשם שמתקרב."]
    if fsum and fsum.get("ok") and (fsum.get("prob") or 0) >= 50:
        lines.append(f"📡 שימו לב: התחזית צופה עוד גשם בשעות הקרובות ({fsum['prob']}%).")
    lines.append("אם יגיע גל נוסף, תגיע התראה חדשה.")
    return "\n".join(lines)


LEARNED = {"chance": "הסיכוי לגשם", "eta": "זמן ההגעה", "band": "טווח הזמן", "thr": "הסף ל״גשם באזור״"}


def learned_message(what, kind):
    """5.1: משהו שנלמד נכנס לפעולה, או הוחזר לאחור כי התחיל לטעות יותר"""
    if what == "on":
        return (f"🧠 <b>למדתי משהו חדש: {LEARNED[kind]}</b>\n\nזה היה מדויק יותר בגלים האחרונים, ומעכשיו אני משתמש בזה.\n"
                "אם זה יתחיל לטעות, אחזור לבד לערך הקודם ואודיע.")
    return (f"↩️ <b>חזרתי לערך הקודם: {LEARNED[kind]}</b>\n\nמה שלמדתי טעה יותר בגלים האחרונים, אז הפסקתי להשתמש בו.")


def test_message():
    return f"✅ <b>בדיקת חיבור</b>\n\nבוט הגשם {VERSION} מחובר לטלגרם ושומר על גבעת שמואל."
