"""נקודת הרשת הקרובה בכל מודל, לכל אחד מ-175 המקומות ולכל תחנת מדידה. מריצים רק כשהרשימה או רשת של מודל משתנות.
python scripts/outlook_grid.py <locations_info.json> <stations.json> [תיקיית מטמון]  ->  outlook/grid.json"""
import json
import os
import sys

import fsspec
import numpy as np
import omfiles

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from outlook.config import HERE, MODELS  # noqa: E402

# רשתות רגילות: דרום, מערב, צפון, מזרח
BOX = {
    'ncep_gfs013': (-89.912125, -180, 89.912125, 179.88281), 'meteofrance_arpege_europe': (20, -32, 72, 42),
    'ukmo_global_deterministic_10km': (-90, -180, 89.90625, 179.85938), 'cmc_gem_gdps_15km': (-90, -180, 90, 179.85),
    'cma_grapes_global': (-89.9375, -180, 89.9375, 179.875), 'ecmwf_aifs025_single': (-90, -180, 90, 179.75)}
NATIVE = {'dwd_icon_eu_native': 'dwd_icon_eu_native', 'dwd_icon_global_native': 'dwd_icon_global_native', 'dwd_aicon_global_native': 'dwd_icon_global_native'}


def km(la, lo, lat, lon):
    r = np.radians
    c = np.sin(r(la)) * np.sin(r(lat)) + np.cos(r(la)) * np.cos(r(lat)) * np.cos(r(lo) - r(lon))
    return 6371 * np.arccos(np.clip(c, -1, 1))


def regular(m, la, lo):
    (ny, nx), (s, w, n, e) = MODELS[m]['shape'], BOX[m]
    dy, dx = (n - s) / (ny - 1), (e - w) / (nx - 1)
    y, x = round((la - s) / dy), round((lo - w) / dx)
    return [int(y), int(x), round(float(km(la, lo, s + y * dy, w + x * dx)), 1)]


def o1280():
    """הרשת המצומצמת של ECMWF: קווי הרוחב, כמה נקודות בכל קו, והיכן כל קו מתחיל"""
    n = 1280
    z = np.pi * (4 * np.arange(1, 2 * n + 1) - 1) / (8 * n + 2)
    lat = 90 - np.degrees(z + 1 / (8 * (2 * n) ** 2 * np.tan(z)))
    per = np.array([20 + 4 * min(j, 2 * n - 1 - j) for j in range(2 * n)])
    return lat, per, np.concatenate([[0], np.cumsum(per)])


def native(m, cache):
    path = os.path.join(cache, NATIVE[m], 'coordinates.om')
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fsspec.filesystem('s3', anon=True).get(f'openmeteo/data/{NATIVE[m]}/static/coordinates.om', path)
    c = omfiles.OmFileReader(path)
    return [np.ravel(c.get_child_by_name(k).read_array((slice(None), slice(None)))) for k in ('lat', 'lon')]


def main():
    places = json.load(open(sys.argv[1], encoding='utf-8'))
    places = places.get('data', places) if isinstance(places, dict) else places
    places = list(places.values()) if isinstance(places, dict) else places
    stations = json.load(open(sys.argv[2], encoding='utf-8'))
    cache = sys.argv[3] if len(sys.argv) > 3 else 'om_static'
    P = [[int(p['lid']), p['name'].strip(), round(float(p['lat']), 4), round(float(p['lon']), 4)] for p in places]
    S = [[int(s[0]), s[1].strip(), round(s[2], 4), round(s[3], 4)] for s in stations]
    pts = [('p%d' % p[0], p[2], p[3]) for p in P] + [('s%d' % s[0], s[2], s[3]) for s in S]
    idx, far = {}, {}
    for m in MODELS:
        if m in BOX:
            idx[m] = {k: regular(m, la, lo) for k, la, lo in pts}
        elif m == 'ecmwf_ifs':
            lat, per, start = o1280()
            assert start[-1] == MODELS[m]['shape'][1]
            idx[m] = {}
            for k, la, lo in pts:
                best = []
                for j in np.argsort(abs(lat - la))[:3]:
                    x = round((lo % 360) / (360 / per[j])) % per[j]
                    best.append((float(km(la, lo, lat[j], x * 360 / per[j])), int(start[j] + x)))
                d, i = min(best)
                idx[m][k] = [0, i, round(d, 1)]
        else:
            la_, lo_ = native(m, cache)
            assert len(la_) == MODELS[m]['shape'][1], (m, len(la_))
            near = np.where((la_ > 28.5) & (la_ < 34.5) & (lo_ > 33) & (lo_ < 37))[0]
            idx[m] = {}
            for k, la, lo in pts:
                d = km(la, lo, la_[near], lo_[near])
                i = int(np.argmin(d))
                idx[m][k] = [0, int(near[i]), round(float(d[i]), 1)]
        far[m] = max(v[2] for v in idx[m].values())
    print('המרחק הגדול ביותר לנקודת הרשת (ק"מ):', far)
    out = dict(places=P, stations=S, idx={m: {k: v[:2] for k, v in d.items()} for m, d in idx.items()})
    with open(os.path.join(HERE, 'grid.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print(len(P), 'מקומות,', len(S), 'תחנות')


if __name__ == '__main__':
    main()
