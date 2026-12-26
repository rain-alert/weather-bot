"""התחזית הרשמית של השירות המטאורולוגי ליישובים: טמפרטורה, רוח, לחות, סוג מזג האוויר והסיכוי הרשמי לגשם.

קובץ אחד לכל היישובים (כ-1 MB דחוס), וקובץ קטן של האזהרות שבתוקף. מותר להציג עם קרדיט בולט לשירות: https://ims.gov.il/he/termOfuse"""
import datetime as dt
from zoneinfo import ZoneInfo

import requests

from .config import UA

URL = 'https://ims.gov.il/he/ims_full_forecast_data'
WARNINGS = 'https://ims.gov.il/he/warnings'
WARN_TYPES = {'2', '5', '6', '7', '11', '53'}     # רוח חזקה, שיטפונות, שלג, הצפות, סופות רעמים, כמויות גשם משמעותיות
PUBLIC = '18'                                      # אזהרות לציבור הרחב. האחרות לתעופה, לימאות ולכבישים
LEVEL = {'2': 1, '3': 1, '4': 2, '5': 2, '6': 3, '7': 3}                      # צהובה, כתומה, אדומה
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


def when(text):
    return int(dt.datetime.strptime(text, '%Y-%m-%d %H:%M:%S').replace(tzinfo=TZ).timestamp())


def values(x):
    return x.values() if isinstance(x, dict) else x or []       # רשימה ריקה כשאין כלום


def parse_warnings(d):
    """האזהרות שקשורות לגשם ולסערה: [{level 1-3, from, to, text, regions}], לפי שעת ההתחלה"""
    out = {}
    for regions in values(d['data']['full_warnings_data']):
        for one in values(regions):
            for w in values(one):
                if str(w['warning_type_id']) in WARN_TYPES and PUBLIC in map(str, w.get('groups') or []) and str(w['severity_id']) in LEVEL:
                    text = ' '.join((w.get('full_he') or '').split()).removeprefix('עדכון:').strip()
                    if text:
                        out[str(w['wid'])] = {'level': LEVEL[str(w['severity_id'])], 'from': when(w['valid_from']), 'to': when(w['valid_to']), 'text': text,
                                              'regions': sorted(int(r) for r in values(w.get('regions')))}
    return sorted(out.values(), key=lambda w: (w['from'], -w['level'], w['text']))


def get(url, read, log):
    """None כשהשירות לא עונה (לפעמים הוא חוסם את הכתובות של GitHub). אז נשארים עם מה שנקרא קודם"""
    for attempt in range(2):
        try:
            r = requests.get(url, headers=UA, timeout=(8, 40))
            r.raise_for_status()
            return read(r.json())
        except Exception as e:   # noqa: BLE001 - רשת או מבנה שהשתנה: התחזית עצמה לא תלויה בזה
            log(f'השירות המטאורולוגי: {type(e).__name__} {str(e)[:100]}')
    return None


def fetch(log=print):
    return get(URL, parse, log)


def fetch_warnings(log=print):
    return get(WARNINGS, parse_warnings, log)
