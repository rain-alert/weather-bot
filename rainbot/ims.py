"""3.1: מד הגשם של השירות המטאורולוגי (ברירת מחדל: בית דגן, כ-6 ק"מ מהגבעה).

פעיל רק אם הוגדר הסוד IMS_TOKEN (מפתח חינמי שמבקשים מהשירות המטאורולוגי).
בלי מפתח הבוט עובד בדיוק כמו קודם. מד הגשם הוא "אמת קרקע": אם הוא מודד גשם עכשיו,
התראת "כעת" בוודאות גבולית מקבלת אישור.
"""
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

from .config import (GAUGE_MAX_AGE_MIN, GAUGE_STATIONS, IMS_LAST_HOUR, IMS_MAX_AGE_MIN, IMS_STATION, IMS_STATION_NAMES, IMS_TOKEN,
                     IMS_URL)
from .ims_radar import HEADERS

IST = timezone(timedelta(hours=2))      # השעות בקובץ: שעון חורף כל השנה


def parse_latest(data, now, station=IMS_STATION):
    """תשובת /data/latest -> {"ok", "mm", "t", "station"}"""
    rec = data["data"][-1]
    t = datetime.fromisoformat(rec["datetime"])
    rain = next((c for c in rec["channels"] if c.get("name") == "Rain"), None)
    out = {"ok": False, "mm": None, "t": t.isoformat(timespec="minutes"),
           "station": IMS_STATION_NAMES.get(str(station), str(station))}
    if rain is None or not rain.get("valid", True) or rain.get("value") is None:
        out["err"] = "no rain channel"
        return out
    if now - t > timedelta(minutes=IMS_MAX_AGE_MIN):
        out["err"] = "stale"
        return out
    out.update(ok=True, mm=round(float(rain["value"]), 2))
    return out


def fetch_gauge(session, now, token=IMS_TOKEN, station=IMS_STATION):
    if not token:
        return None
    url = IMS_URL.format(station=station)
    try:
        res = session.get(url, headers={"Authorization": f"ApiToken {token}"}, timeout=(5, 8))
        if res.status_code != 200:
            return {"ok": False, "err": f"HTTP {res.status_code}", "mm": None}
        return parse_latest(res.json(), now, station)
    except requests.RequestException as e:
        return {"ok": False, "err": type(e).__name__, "mm": None}   # בלי ההודעה המלאה: אולי כוללת את הכתובת
    except (KeyError, IndexError, TypeError, ValueError) as e:
        return {"ok": False, "err": f"bad response: {type(e).__name__}", "mm": None}


def is_wet(gauge):
    return bool(gauge and gauge.get("ok") and (gauge.get("mm") or 0) > 0)


def parse_last_hour(xml, now):
    """imslasthour.xml -> {תחנה: {"t", "mm" (10 הדקות האחרונות), "mm_h" (כל השעה), "wet" (המדידות עם גשם)}}, רק תחנות קרובות"""
    seen = {}
    for ob in ET.fromstring(xml).iter("Observation"):
        name = GAUGE_STATIONS.get((ob.findtext("stn_name") or "").strip().upper())
        rain = (ob.findtext("Rain") or "").strip()
        if name and rain:
            t = datetime.fromisoformat(ob.findtext("time_obs").strip()).replace(tzinfo=IST)
            seen.setdefault(name, []).append((t, max(0.0, float(rain))))
    out = {}
    for name, obs in seen.items():
        t, mm = max(obs)
        if now - t <= timedelta(minutes=GAUGE_MAX_AGE_MIN):
            out[name] = {"t": t.astimezone(now.tzinfo).isoformat(timespec="minutes"), "mm": round(mm, 1),
                         "mm_h": round(sum(v for x, v in obs if t - x < timedelta(minutes=60)), 1),
                         "wet": {x.strftime("%H:%M"): v for x, v in sorted(obs) if v > 0}}
    return out


def fetch_last_hour(session, now):
    """5.0: מדי הגשם הקרובים בלי מפתח. תקלה = {} (הבוט ממשיך כרגיל)"""
    try:
        res = session.get(IMS_LAST_HOUR, headers=HEADERS, timeout=(3, 8))
        return parse_last_hour(res.content, now) if res.status_code == 200 else {}
    except (requests.RequestException, ET.ParseError, ValueError, TypeError, AttributeError):
        return {}
