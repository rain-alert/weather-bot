"""התחזית הרשמית של השירות המטאורולוגי ליישובים: טמפרטורה, רוח, לחות, סוג מזג האוויר והסיכוי הרשמי לגשם.

קובץ אחד לכל היישובים (כ-1 MB דחוס). מותר להציג עם קרדיט בולט לשירות: https://ims.gov.il/he/termOfuse"""
import datetime as dt
from zoneinfo import ZoneInfo

import requests

from .config import UA

URL = 'https://ims.gov.il/he/ims_full_forecast_data'
TZ = ZoneInfo('Asia/Jerusalem')
HOURLY = {'t': 'precise_temperature', 'feel': 'heat_stress', 'rh': 'relative_humidity', 'gust': 'gust_speed', 'wind': 'wind_speed',
          'code': 'weather_code', 'pop': 'rain_chance', 'mm': 'rain'}


def number(v, digits=0):
    try:
        x = round(float(v), digits)
        return int(x) if x == int(x) else x
    except (TypeError, ValueError):
        return None


def place(days):
    """יישוב אחד: {"d": [[תאריך, מינימום, מקסימום, קוד, UV]], "h0": שעה ראשונה, ושורה לכל נתון שעתי}"""
    out, hours = {'d': []}, {}
    for date, x in sorted(days.items()):
        d = x.get('daily') or {}
        out['d'].append([date, number(d.get('minimum_temperature')), number(d.get('maximum_temperature')),
                         number(d.get('weather_code')), number(d.get('maximum_uvi'))])
        for h in (x.get('hourly') or {}).values():
            t = dt.datetime.strptime(h['forecast_time'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=TZ)
            hours[int(t.timestamp() // 3600)] = h
    if not hours:
        return None
    out['h0'] = h0 = min(hours)
    for k, name in HOURLY.items():
        out[k] = [number((hours.get(h) or {}).get(name), 1 if k in ('t', 'mm') else 0) for h in range(h0, max(hours) + 1)]
    return out


def parse(d):
    """כל הקובץ -> {"places": {מזהה: יישוב}, "text": {תאריך: התחזית הארצית במילים}}"""
    info, text = d['data']['info'], {}
    for days in info.values():
        for date, x in days.items():
            c = x.get('country') or {}
            if c.get('description') and date not in text:
                text[date] = [c['description'].strip(), c.get('created')]
    places = {lid: p for lid, p in ((lid, place(days)) for lid, days in info.items()) if p}
    if len(places) < 50:
        raise ValueError(f'רק {len(places)} יישובים בקובץ')
    return {'places': places, 'text': text}


def fetch(log=print):
    """None כשהשירות לא עונה (לפעמים הוא חוסם את הכתובות של GitHub). אז נשארים עם מה שנקרא קודם"""
    for attempt in range(2):
        try:
            r = requests.get(URL, headers=UA, timeout=(8, 40))
            r.raise_for_status()
            return parse(r.json())
        except Exception as e:   # noqa: BLE001 - רשת או מבנה שהשתנה: התחזית עצמה לא תלויה בזה
            log(f'השירות המטאורולוגי: {type(e).__name__} {str(e)[:100]}')
    return None
