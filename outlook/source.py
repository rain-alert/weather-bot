"""קריאת תחזיות הגשם מהריצות המלאות של המודלים (AWS, בלי מפתח)"""
import datetime as dt
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests

from .config import BUCKET, HOURS, LATEST, MODELS, UA

UTC = dt.timezone.utc


def hour_of(t):
    return int(t.timestamp() // 3600)


def groups(cells, gap=8):
    """תאים סמוכים באותה שורה נקראים יחד: הם יושבים באותו גוש בקובץ"""
    out = []
    for y, x in sorted(set(map(tuple, cells))):
        if out and out[-1][0] == y and x - out[-1][2] <= gap:
            out[-1][2] = x
        else:
            out.append([y, x, x])
    return out


def spread(times, ref, values):
    """מפרקים (מ"מ עד השעה הזו) לשעות עגולות. מחזיר {שעה: ערך לכל תא}. פרק של 3 או 6 שעות מתחלק שווה בשווה"""
    out, prev = {}, ref
    for j, t in enumerate(times):
        n = (int(t) - prev) // 3600
        if n < 1:
            continue
        for h in range(prev // 3600, int(t) // 3600):
            out[h] = values[:, j] / n
        prev = int(t)
    return out


class Source:
    def __init__(self, fs=None, log=print):
        self.fs, self.log = fs, log

    def latest(self, m):
        """הריצה האחרונה שהושלמה, ומתי היא הגיעה"""
        r = requests.get(LATEST % m, headers=UA, timeout=20)
        r.raise_for_status()
        d = r.json()
        return dt.datetime.fromisoformat(d['reference_time'].replace('Z', '+00:00')), d.get('created_at')

    def read(self, m, run, cells):
        """(מפתח תא -> אינדקס), {שעה: מ"מ לכל תא}. None כשהריצה לא קיימת או שהרשת השתנתה"""
        import fsspec
        import omfiles
        if self.fs is None:
            self.fs = fsspec.filesystem('s3', anon=True, config_kwargs={'connect_timeout': 8, 'read_timeout': 30, 'retries': {'max_attempts': 3}})
        path = f'{BUCKET}/{m}/{run:%Y/%m/%d/%H}00Z/precipitation.om'
        for k in range(3):
            try:
                r = omfiles.OmFileReader.from_fsspec(self.fs, path)
                if tuple(r.shape[:2]) != tuple(MODELS[m]['shape']):
                    self.log(f'{m}: הרשת השתנתה ל-{r.shape}, המודל לא ייכלל')
                    return None
                times = np.asarray(r.get_child_by_name('time').read_array((slice(None),)))
                pos, parts, n = {}, [], 0
                for y, a, b in groups(cells):
                    v = np.asarray(r.read_array((slice(y, y + 1), slice(a, b + 1), slice(0, len(times))))).reshape(b - a + 1, -1)
                    for x in range(a, b + 1):
                        pos[(y, x)] = n + x - a
                    parts.append(v)
                    n += len(v)
                return pos, spread(times, int(run.timestamp()), np.maximum(np.concatenate(parts), 0))
            except FileNotFoundError:
                return None
            except Exception as e:                      # תקלת רשת רגעית
                err = e
                time.sleep(1 + k)
        self.log(f'{m} {run:%d.%m %H}Z: {type(err).__name__}: {str(err)[:100]}')
        return None

    def cycles(self, m, first, n=9):
        """שעות הריצה לאחור מהריצה הזו"""
        t, out = first, []
        while len(out) < n:
            if t.hour in MODELS[m]['runs']:
                out.append(t)
            t -= dt.timedelta(hours=3)
        return out

    def merged(self, m, newest, cells, t0, hours=HOURS):
        """לכל שעה הערך מהריצה החדשה ביותר שמכסה אותה: החדשה, אחריה ריצה עם טווח ארוך יותר, ולשעות שעברו היום ריצה שהתחילה לפניהן.
        מחזיר מערך [תא, שעה] והריצות ששימשו"""
        A = np.full((len(cells), hours), np.nan, np.float32)
        runs, used = self.cycles(m, newest), []

        def add(options):
            """הריצה הראשונה ברשימה שקיימת ממלאת את השעות שעוד חסרות. עד 3 ניסיונות"""
            for run in options[:3]:
                if run in used:
                    return
                got = self.read(m, run, cells)
                if not got:
                    continue
                pos, vals = got
                idx, todo = [pos[tuple(c)] for c in cells], np.isnan(A[0])
                for h, v in vals.items():
                    if 0 <= h - t0 < hours and todo[h - t0]:
                        A[:, h - t0] = v[idx]
                used.append(run)
                return
        add(runs)
        if not used:
            return A, used
        if used[0].hour not in MODELS[m]['long']:
            add([r for r in runs if r < used[0] and r.hour in MODELS[m]['long']])
        if np.isnan(A[0, 0]):
            add([r for r in runs if hour_of(r) <= t0])
        return A, used

    def all(self, idx, keys, t0, hours=HOURS, back=0):
        """כל המודלים במקביל. back = כמה שעות אחורה לקחת את הריצה (24 = מה נאמר אתמול)"""
        def one(m):
            t = time.time()
            try:
                newest, made = self.latest(m)
            except Exception as e:
                self.log(f'{m}: אין רשימת ריצות ({type(e).__name__})')
                return m, None
            newest -= dt.timedelta(hours=back)
            A, used = self.merged(m, newest, [idx[m][k] for k in keys], t0, hours)
            if not used or np.isnan(A).all():
                return m, None
            self.log(f'{m}: ריצות {[f"{u:%d.%m %H}Z" for u in used]}, {time.time() - t:.0f} שנ׳')
            return m, dict(A=A, run=used[0], made=made if not back else None)
        with ThreadPoolExecutor(len(MODELS)) as ex:
            return {m: r for m, r in ex.map(one, MODELS) if r}
