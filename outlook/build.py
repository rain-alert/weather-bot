"""בונה את קבצי התחזית לאתר: קובץ לכל מקום, ואינדקס אחד עם המקומות, המודלים והסיכום לכל יום.

    python -m outlook.build <תיקיית פלט> [--last <התיקייה מהריצה הקודמת>]

רץ מ-.github/workflows/forecast.yml ומתפרסם בענף forecast. כשאין שום דבר חדש מאז הפעם הקודמת הוא לא כותב כלום.
לא קשור לבוט ולהתראות"""
import argparse
import datetime as dt
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import ims_city
from .calib import Calib
from .config import HOURS, MAX_RUN_AGE_H, MIN_MODELS, MODELS, load
from .source import UTC, Source, hour_of

TZ = ims_city.TZ
DAYS = HOURS // 24
IMS_EVERY_H, IMS_KEEP_H = 2, 30        # קוראים את השירות המטאורולוגי כל שעתיים, ומציגים את הקריאה האחרונה עד 30 שעות
WARN_EVERY_H = 1                       # גם כשהאזהרות הרשמיות לא השתנו, השעה שלהן מתעדכנת לפחות פעם בשעה


def day_edges(now):
    """[(תאריך, שעה ראשונה, שעה אחרונה)], בשעות מחצות של היום. ביום של החלפת שעון יש 23 או 25 שעות"""
    t = now.astimezone(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    edges = [hour_of((t + dt.timedelta(days=i)).replace(tzinfo=TZ)) for i in range(DAYS + 1)]
    return [((t + dt.timedelta(days=i)).date().isoformat(), a - edges[0], b - edges[0]) for i, (a, b) in enumerate(zip(edges, edges[1:]))], edges[0]


def read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write_json(path, d):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def row(v):
    """מ"מ לשעה כמספרים שלמים של מאיות. null = המודל לא מגיע לשעה הזו"""
    return [None if np.isnan(x) else int(round(float(x) * 100)) for x in v]


def summary(cal, M, days, now_i):
    """לכל יום: [סיכוי באחוזים, הכמות הנמוכה, האמצעית והגבוהה אם יירד]. היום נספר מהשעה הנוכחית"""
    out = []
    for _, a, b in days:
        a = max(a, now_i)
        f = cal.features(M, a, min(b, M.shape[1])) if b > a else {'n': 0}
        p = cal.chance(f)
        if p is None:
            out.append(None)
            continue
        q = cal.amount(f)
        out.append([round(p * 100, 1), *(round(q[k], 1) for k in ('0.1', '0.5', '0.9'))])      # עשירית אחוז, כדי שסף ה-70% ייצא אותו דבר בכל עמוד
    return out


def ims_now(last, now, log):
    """מה שהשירות אומר עכשיו, או הקריאה האחרונה אם היא עוד טרייה או שהוא לא עונה"""
    old = read_json(os.path.join(last, 'ims.json')) if last else None
    age = (now.timestamp() - old['at']) / 3600 if old else 1e9
    if old and age < IMS_EVERY_H:
        return old
    new = ims_city.fetch(log)
    if new:
        return dict(new, at=int(now.timestamp()))
    return old if age < IMS_KEEP_H else None


def warnings_now(last, now, log):
    """(האזהרות הרשמיות, האם צריך לפרסם אותן). כשהשירות לא עונה נשארות הקודמות, עם השעה שלהן: האתר לא מציג אזהרות ישנות"""
    old = read_json(os.path.join(last, 'warn.json')) if last else None
    new = ims_city.fetch_warnings(log)
    if new is None:
        return old, False
    return {'at': int(now.timestamp()), 'list': new}, not old or old['list'] != new or now.timestamp() - old['at'] > WARN_EVERY_H * 3600


def official(x, days):
    """מה שהשירות אומר על כל יום: [מינימום, מקסימום, קוד מזג האוויר]"""
    by = {d[0]: d[1:4] for d in (x or {}).get('d', [])}
    return [by.get(date) for date, _, _ in days]


def unchanged(source, last, days, now, places, formula):
    """אותו יום, אותם מקומות, אותה נוסחה, אותן ריצות של המודלים, והתחזית הרשמית עוד טרייה: אין מה לבנות מחדש"""
    old = read_json(os.path.join(last, 'index.json')) if last else None
    if not old or old['days'] != [list(x) for x in days] or [p[0] for p in old['places']] != [p[0] for p in places] \
            or old.get('formula') != formula or now.timestamp() - (old.get('ims_at') or 0) > IMS_EVERY_H * 3600:
        return False

    def same(m):
        try:
            return int(source.latest(m['id'])[0].timestamp()) == m['run']
        except Exception:   # noqa: BLE001 - אם אי אפשר לבדוק, בונים
            return False
    with ThreadPoolExecutor(len(MODELS)) as ex:
        return {m['id'] for m in old['models']} == set(MODELS) and all(ex.map(same, old['models']))


def build(out, last=None, now=None, source=None, log=print):
    now = now or dt.datetime.now(UTC)
    grid, cal, source = load('grid.json'), Calib(), source or Source(log=log)
    days, t0 = day_edges(now)
    warn, warn_new = warnings_now(last, now, log)
    if unchanged(source, last, days, now, grid['places'], cal.id):
        if warn_new:
            fresh_proof = os.path.exists(os.path.join(out, 'proof.json'))
            shutil.copytree(last, out, dirs_exist_ok=True, ignore=lambda d, names: ['proof.json'] if fresh_proof else [])
            write_json(os.path.join(out, 'warn.json'), warn)
        log('אין ריצות חדשות מאז הפעם הקודמת' + (', מתעדכנות רק האזהרות' if warn_new else ''))
        return None
    keys, now_i = [f'p{p[0]}' for p in grid['places']], hour_of(now) - t0
    with ThreadPoolExecutor(3) as ex:
        a, b, c = ex.submit(source.all, grid['idx'], keys, t0), ex.submit(source.all, grid['idx'], keys, t0, back=24), ex.submit(ims_now, last, now, log)
        cur, prev, ims = a.result(), b.result(), c.result()
    fresh = {m: r for m, r in cur.items() if (now - r['run']).total_seconds() <= MAX_RUN_AGE_H * 3600}
    if len(fresh) < MIN_MODELS:
        raise SystemExit(f'רק {len(fresh)} מודלים עדכניים. לא מפרסמים, הקבצים הקודמים נשארים')
    names = [m for m in MODELS if m in fresh]
    all_now = np.round(np.stack([fresh[m]['A'] for m in names]).astype(float), 2)      # [מודל, מקום, שעה], מעוגל כמו בקבצים
    models = [{'id': m, 'name': MODELS[m]['name'], 'about': MODELS[m]['about'], 'api': MODELS[m]['api'], 'km': MODELS[m]['km'],
               'run': int(fresh[m]['run'].timestamp()) if m in fresh else None} for m in MODELS]
    places, names_of = [], {p[0]: p[1] for p in grid['places']}
    for i, (lid, name, lat, lon, *near) in enumerate(grid['places']):
        d = {'id': lid, 'name': name, 't0': t0, 'made': int(now.timestamp()),
             'now': {m: row(fresh[m]['A'][i]) for m in names}, 'prev': {m: row(prev[m]['A'][i]) for m in MODELS if m in prev}}
        x = (ims or {}).get('places', {}).get(str(near[0] if near else lid))
        if x:                     # לנקודה שאין לשירות (outlook/extra.json): המקום הקרוב שיש לו, עם השם שלו
            d['ims'] = dict(x, at=ims['at'], **({'of': names_of[near[0]]} if near else {}))
        write_json(os.path.join(out, 'p', f'{lid}.json'), d)
        places.append([lid, name, lat, lon, summary(cal, all_now[:, i], days, now_i), official(x, days), grid['region'][str(lid)]])
    for name, data in (('ims.json', ims), ('warn.json', warn)):
        if data:
            write_json(os.path.join(out, name), data)
    # מספרי הדיוק של הנוסחה הזאת בלבד: מהבדיקה של עכשיו, או מהפעם הקודמת, או מה שנמדד כשהנוסחה נלמדה
    seen = (read_json(os.path.join(x, 'proof.json')) for x in (out, last) if x)
    proof = next((x for x in seen if x and x.get('formula') == cal.id), None) or load('proof.json')
    write_json(os.path.join(out, 'proof.json'), proof)
    index = {'v': 2, 'made': int(now.timestamp()), 't0': t0, 'hours': HOURS, 'days': [list(x) for x in days], 'models': models,
             'text': (ims or {}).get('text') or {}, 'ims_at': (ims or {}).get('at'), 'proof': proof, 'formula': cal.id, 'places': places}
    index['cal'] = load('cal_old.json')     # רק לדפים שנפתחו לפני 27.12 ולא נטענו מאז. הדף של היום לא קורא את זה. אפשר למחוק מאמצע ינואר
    write_json(os.path.join(out, 'index.json'), index)
    log(f'נבנו {len(places)} מקומות מ-{len(names)} מודלים, השירות המטאורולוגי: {"כן" if ims else "אין"}')
    return index


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--last')
    a = ap.parse_args()
    build(a.out, a.last)


if __name__ == '__main__':
    main()
