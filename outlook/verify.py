"""מה נאמר ומה באמת ירד: בכל יום, לכל מודל ולתשובה של האתר, מול תחנות המדידה של השירות המטאורולוגי.

    python -m outlook.verify <תיקיית פלט> [--days 95] [--minutes 4]

נבדקת התחזית של הערב שלפני (הריצה של 12Z), של יומיים לפני, וכן הלאה עד 6 ימים. היא נקראת מהריצות המקוריות, ולכן
יום שפוספס נבדק אחר כך בלי לאבד כלום. הפירוט נשמר במסד הפרטי (state/verify), והאתר הציבורי מקבל רק סיכום קצר (proof.json)"""
import argparse
import datetime as dt
import gzip
import json
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests

from .build import TZ, read_json, write_json
from .calib import Calib
from .config import MODELS, UA, load
from .source import UTC, Source, hour_of

GAUGES = 'https://ims.gov.il/he/envista_station_data_time_range/%s/Rain/%s/%s/1/U'
LEADS, WINDOWS, NEAR = (1, 2, 3, 4, 5, 6), ((0, 6), (6, 12), (12, 18), (18, 24)), 3
RAIN = 0.2              # מ"מ בחלון של 6 שעות: ממנו ומעלה "ירד גשם"
SIZES = (2, 10)         # גשם חלש עד 2 מ"מ בחלון, בינוני עד 10, חזק מעל
BINS = (.05, .1, .2, .3, .4, .5, .6, .7, .8, .9, .95)
KEEP = 220              # ימים שנשמרים: עונת גשמים שלמה
LEARNED = '2026-12-26'  # הנוסחה נלמדה מנתונים שעד היום הזה. רק הימים שאחריו הם מבחן אמיתי שלה
HOME, AROUND = 58, ('275', '54', '178')                  # גבעת שמואל, ו-3 התחנות הקרובות לבית
AREAS = {
    'מרכז ומישור החוף': ('275', '54', '178', '107', '46', '124', '74', '121', '259', '208', '75', '82'),
    'צפון': ('43', '44', '106', '343', '73', '62', '353', '16', '13', '8', '380'),
    'ההרים': ('23', '21', '77'),
    'דרום': ('411', '236', '58', '350', '29', '98', '379', '65', '36'),
}
STATIONS = [s for a in AREAS.values() for s in a]


class Runs(Source):
    """כל ריצה נקראת פעם אחת, גם כשהיא משמשת לכמה ימים"""

    def __init__(self, log=print):
        super().__init__(log=log)
        self.kept = {}

    def read(self, m, run, cells):
        k = m, run
        if k not in self.kept:
            self.kept[k] = super().read(m, run, cells)
        return self.kept[k]

    def forget(self, before):
        self.kept = {k: v for k, v in self.kept.items() if k[1] >= before}


def midnight(date):
    return dt.datetime.combine(date, dt.time(), TZ).astimezone(UTC)


def rain(t0, hours, log=print):
    """מה נמדד בכל תחנה בכל שעה. None כשהשירות לא עונה, nan בשעה שחסרות בה מדידות"""
    a, b = t0, t0 + dt.timedelta(hours=hours)

    def one(part):
        for wait in (3, 10, None):              # השירות מפספס לפעמים פנייה אחת, ובלי ניסיון נוסף כל שאר הימים היו נדחים
            try:
                r = requests.get(GAUGES % ('&'.join(part), f'{a:%Y%m%d%H%M}', f'{b:%Y%m%d%H%M}'), headers=UA, timeout=(8, 60))
                r.raise_for_status()
                return r.json()['data']['records']
            except (requests.RequestException, ValueError):
                if wait is None:
                    raise
                time.sleep(wait)
    parts = [STATIONS[i:i + 7] for i in range(0, len(STATIONS), 7)]
    try:
        with ThreadPoolExecutor(3) as ex:
            rows = [x for p in ex.map(one, parts) for x in p]
    except Exception as e:   # noqa: BLE001 - רשת או מבנה שהשתנה: ננסה שוב בריצה הבאה
        log(f'המדידות: {type(e).__name__} {str(e)[:100]}')
        return None
    mm, n = {s: np.zeros(hours) for s in STATIONS}, {s: np.zeros(hours) for s in STATIONS}
    for x in rows:
        t = dt.datetime.strptime(x['date'], '%d/%m/%Y %H:%M').replace(tzinfo=UTC)
        h = int((t - t0).total_seconds() // 3600)
        try:
            v = float(x['Rain'])
        except (TypeError, ValueError):
            continue
        if x['sid'] in mm and 0 <= h < hours and 0 <= v <= 60:
            mm[x['sid']][h] += v
            n[x['sid']][h] += 1
    out = {}
    for s in STATIONS:
        full = np.median(n[s][n[s] > 0]) if (n[s] > 0).any() else 6
        out[s] = np.where(n[s] >= .6 * full, mm[s], np.nan)
    return out


def said(src, idx, date, lead, keys):
    """מה המודלים אמרו על היום הזה כמה ימים קודם. {מודל: [מקום, שעה]} משלוש שעות לפני חצות ועד שלוש אחריה"""
    t0 = hour_of(midnight(date)) - NEAR
    run = dt.datetime.combine(date - dt.timedelta(days=lead), dt.time(12), UTC)

    def one(m):
        A, used = src.merged(m, run, [idx[m][k] for k in keys], t0, 24 + 2 * NEAR)
        return m, A if used else None
    with ThreadPoolExecutor(len(MODELS)) as ex:
        return {m: A for m, A in ex.map(one, MODELS) if A is not None}


def keep_official(store, path, now, log=print):
    """רושם פעם ביום, מ-18:00, את התחזית הרשמית ליישוב הקרוב לכל תחנה. ריצות של מודלים אפשר לקרוא גם אחר כך, אבל תחזית רשמית ישנה
    לא נשמרת בשום מקום. בלי הרישום הזה אי אפשר יהיה לבדוק מי צדק כשהיא והאתר חלוקים"""
    ims, t = read_json(path), now.astimezone(TZ)
    evening = dt.datetime.combine(t.date(), dt.time(18), TZ).timestamp()
    if not ims or t.hour < 18 or ims['at'] < evening or store.get(doc := f'official/{t.date()}'):
        return False
    grid, out = load('grid.json'), {}
    known = [x for x in grid['places'] if str(x[0]) in ims['places']]
    for sid, _, lat, lon in grid['stations']:
        if str(sid) in STATIONS:
            km, lid = min((math.hypot((x[2] - lat) * 111, (x[3] - lon) * 94), x[0]) for x in known)
            p = ims['places'][str(lid)]
            out[str(sid)] = {'of': lid, 'km': r1(km), 'd': p['d'], 'h0': p['h0'], **{k: p[k] for k in ('code', 'pop', 'mm')}}
    store.commit([store.write(doc, {'gz': gzip.compress(json.dumps(out, separators=(',', ':')).encode()), 'at': dt.datetime.fromtimestamp(ims['at'], UTC)})], timeout=30)
    log(f'התחזית הרשמית של {t.date()} נרשמה ליד {len(out)} תחנות')
    return True


def r1(x):
    return round(float(x), 1)


def check_day(src, cal, idx, date, truth):
    """השורה של יום אחד: ספירות בלבד, כדי שאפשר יהיה לסכם כל תקופה"""
    keys, n24 = [f's{s}' for s in STATIONS] + [f'p{HOME}'], 24
    if n24 != (midnight(date + dt.timedelta(days=1)) - midnight(date)).total_seconds() / 3600:
        n24 = 23                                        # יום של החלפת שעון: השעה האחרונה לא נספרת
    order = list(MODELS)                                # בשורה נשמרים מספרים בלבד, לפי הסדר הזה
    row = {'d': date.isoformat(), 'site': {}, 'models': {}, 'area': {}, 'size': {}, 'home': {}}
    obs = np.stack([truth[s] for s in STATIONS])        # [תחנה, שעה]
    for lead in LEADS:
        got = said(src, idx, date, lead, keys)
        if len(got) < cal.d['min_models']:
            continue
        names = list(got)
        M = np.stack([got[m] for m in names])           # [מודל, מקום, שעה]
        ans, rel, amt, brier = [0] * 6, [[0, 0, 0.0] for _ in range(len(BINS) + 1)], [0, 0], 0.0
        per = {m: [0, 0, 0, 0, 0.0, 0.0, 0.0] for m in names}
        for i, s in enumerate(STATIONS):
            area = next(a for a, v in AREAS.items() if s in v)
            for a, b in WINDOWS:
                o = obs[i, a:min(b, n24)]
                if np.isnan(o).any():
                    continue
                o = float(o.sum())
                wet = o >= RAIN - 1e-6
                f = cal.features(M[:, i], a + NEAR, b + NEAR)
                p = cal.chance(f)
                if p is None:
                    continue
                k = {'yes': 0, 'maybe': 2, 'no': 4}[cal.answer(p)]
                ans[k + (not wet)] += 1
                brier += (p - wet) ** 2
                j = int(np.searchsorted(BINS, p, side='right'))
                rel[j][0] += 1
                rel[j][1] += wet
                rel[j][2] += p
                if wet:
                    q = cal.amount(f)
                    amt[0] += 1
                    amt[1] += q['0.1'] - .05 <= o <= q['0.9'] + .05
                size = 0 if o < SIZES[0] else 1 if o < SIZES[1] else 2
                for m, v in zip([names[i] for i in f['who']], f['each']):
                    x, t = v >= RAIN - 1e-6, per[m]
                    c = 0 if x and wet else 1 if wet else 2 if x else 3         # נחזה וירד, ירד בלי שנחזה, נחזה ולא ירד, יבש כמו שנחזה
                    t[c] += 1
                    t[4] += v
                    t[5] += o
                    t[6] += abs(v - o)
                    if lead == 1:
                        row['area'].setdefault(area, [[0] * 4 for _ in order])[order.index(m)][c] += 1
                        if wet:
                            row['size'].setdefault(str(size), [[0] * 2 for _ in order])[order.index(m)][c] += 1
        L = str(lead)
        row['site'][L] = {'ans': ans, 'brier': round(brier, 3), 'rel': [[n, int(w), round(p, 2)] for n, w, p in rel], 'amt': amt}
        row['models'][L] = [per[m][:4] + [r1(x) for x in per[m][4:]] if m in per else None for m in order]
        f = cal.features(M[:, -1], NEAR, NEAR + 24)
        p = cal.chance(f)
        if p is not None:
            q = cal.amount(f)
            row['home'][L] = [round(p * 100), *(r1(q[x]) for x in ('0.1', '0.5', '0.9'))]
    near = [float(truth[s][:n24].sum()) for s in AROUND if not np.isnan(truth[s][:n24]).any()]
    row['mm'] = [r1(np.mean(near)), r1(min(near)), r1(max(near)), len(near)] if near else None
    return row


def summary(rows, formula, leads=('1', '2', '3')):
    """הסיכום הציבורי: כמה פעמים אמרנו "צפוי" ו"לא צפוי", ובכמה מהן צדקנו. formula: הנוסחה שנבדקה (Calib.id)"""
    a = np.zeros(6, int)
    for r in rows:
        for x in leads:
            if x in r['site']:
                a += np.array(r['site'][x]['ans'])
    return {'formula': formula, 'from': rows[0]['d'], 'to': rows[-1]['d'], 'stations': len(STATIONS), 'leads': [int(x) for x in leads],
            'yes': [int(a[0] + a[1]), int(a[0])], 'maybe': [int(a[2] + a[3]), int(a[2])], 'no': [int(a[4] + a[5]), int(a[5])]}


def reorder(rows, old):
    """רשימת המודלים השתנתה מאז שהשורות נשמרו: מסדרים אותן מחדש"""
    new = list(MODELS)
    if old == new:
        return rows
    def fix(v, empty):
        return [v[old.index(m)] if m in old else empty for m in new]
    for r in rows:
        r['models'] = {k: fix(v, None) for k, v in r['models'].items()}
        r['area'] = {k: fix(v, [0] * 4) for k, v in r['area'].items()}
        r['size'] = {k: fix(v, [0] * 2) for k, v in r['size'].items()}
    return rows


def run(rows, days, now, src=None, minutes=4, log=print, measured=rain):
    """משלים את הימים שחסרים, מהחדש לישן, עד שנגמר הזמן. מחזיר את כל השורות לפי תאריך"""
    src, cal, idx, stop = src or Runs(log), Calib(), load('grid.json')['idx'], time.time() + minutes * 60
    have = {r['d']: r for r in rows}
    today = now.astimezone(TZ).date()
    for i in range(1, days + 1):
        d = today - dt.timedelta(days=i)
        if d.isoformat() in have or (i == 1 and now.astimezone(TZ).hour < 3):       # המדידות של הערב מגיעות באיחור
            continue
        if time.time() > stop:
            log('נגמר הזמן, ההמשך בריצה הבאה')
            break
        t = time.time()
        truth = measured(midnight(d), 24, log)
        if truth is None:
            break
        ok = sum(not np.isnan(v).any() for v in truth.values())
        if ok < len(STATIONS) // 2:
            log(f'{d}: מדידות מלאות רק מ-{ok} תחנות, מדלגים')
            continue
        have[d.isoformat()] = check_day(src, cal, idx, d, truth)
        src.forget(midnight(d) - dt.timedelta(days=max(LEADS) + 2))
        log(f'{d}: נבדק מול {ok} תחנות, {time.time() - t:.0f} שנ׳')
    return [have[k] for k in sorted(have)][-KEEP:]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--days', type=int, default=4)
    ap.add_argument('--minutes', type=float, default=4)
    ap.add_argument('--last', default='last', help='התיקייה של מה שפורסם בפעם הקודמת')
    a = ap.parse_args()
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
    from rainbot import private_store
    store = private_store.from_env(os.environ)
    if not store:
        print('אין מפתח למסד הפרטי, האימות לא רץ')
        return
    now = dt.datetime.now(UTC)
    try:
        keep_official(store, os.path.join(a.last, 'ims.json'), now)
    except Exception as e:   # noqa: BLE001 - רישום לעתיד, לא עוצר את הבדיקה של היום
        print(f'התחזית הרשמית לא נרשמה: {type(e).__name__} {str(e)[:100]}')
    d = json.loads((store.get('state/verify') or {}).get('json') or '{}')
    cal = Calib().id
    old = reorder(d.get('rows', []), d.get('order', [])) if d.get('cal') == cal else []        # הנוסחה השתנתה: בודקים הכול מחדש
    rows = run(old, a.days if len(old) >= 60 else 95, now, minutes=a.minutes)                     # חסר הרבה: משלימים את העונה, 4 דקות בכל ריצה
    if rows and rows != old:
        d = {'made': int(now.timestamp()), 'order': list(MODELS), 'names': [x['name'] for x in MODELS.values()], 'about': [x['about'] for x in MODELS.values()],
             'learned': LEARNED, 'cal': cal, 'bins': BINS, 'rows': rows}
        store.commit([store.write('state/verify', {'json': json.dumps(d, ensure_ascii=False, separators=(',', ':')), 'at': now})], timeout=30)
    if len(rows) >= 30:                     # סיכום של כמה ימים בודדים מטעה. עד אז נשאר הסיכום הקודם
        write_json(os.path.join(a.out, 'proof.json'), summary(rows[-92:], cal))


if __name__ == '__main__':
    main()
