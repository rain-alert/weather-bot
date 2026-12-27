"""מתחזיות המודלים לתשובה: סיכוי לגשם, טווח כמויות, שעות והסכמה.

הנוסחה נלמדה מ-35 תחנות מדידה ונבדקה על עונות שלא השתתפו בלמידה (notes/FORECAST.md). היא לא ממוצע של המודלים:
היא אומרת בכמה מהמקרים שבהם המודלים נראו כך, באמת ירד גשם. אותו חישוב ואותם מספרים (calib.json) נמצאים גם בדפדפן
(docs/rain.js), ובדיקה אוטומטית משווה בין השניים"""
import hashlib
import json
import math

import numpy as np

from .config import load

EPS = 1e-6              # שארית עיגול של סכומים, כדי שהדפדפן ופה יספרו אותו דבר

class Calib:
    def __init__(self, d=None):
        self.d = d or load('calib.json')
        self.id = hashlib.sha1(json.dumps(self.d, sort_keys=True).encode()).hexdigest()[:8]      # תשובות שנבדקו בנוסחה אחרת נבדקות מחדש

    # --- מה המודלים אומרים על חלון השעות [a, b) ---

    def features(self, M, a, b):
        """M: מערך [מודל, שעה] של מ"מ. נספרים רק מודלים שמכסים את כל החלון"""
        w = M[:, a:b]
        ok = ~np.isnan(w).any(1)
        n = int(ok.sum())
        if not n or b <= a:
            return dict(n=0)
        mm = w[ok].sum(1)
        around = np.nanmax(M[ok, max(0, a - self.d['near']):b + self.d['near']], 1)
        return dict(n=n, lg=float(np.log1p(4 * mm).mean()), wet=float((mm >= .1 - EPS).mean()), near=float((around >= .1 - EPS).mean()),
                    mm=float(mm.mean()), each=[float(x) for x in mm], who=[int(i) for i in np.flatnonzero(ok)])

    # --- התשובות ---

    def chance(self, f):
        """הסיכוי שיירד גשם בחלון (0.2 מ"מ ומעלה; בשעה בודדת 0.1): כמה גשם המודלים נותנים, וכמה מהם רואים גשם בסביבת השעות
        האלה. שני המקדמים חיוביים, ולכן יותר גשם במודל או חלון ארוך יותר אף פעם לא מורידים את הסיכוי"""
        if f['n'] < self.d['min_models']:
            return None
        c = self.d['coef']
        return float(np.interp(sig(c[0] + c[1] * math.sqrt(max(0, f['lg'])) + c[2] * f['near']), self.d['kx'], self.d['ky']))

    def amount(self, f):
        """כמה יירד אם יירד: {אחוזון: מ"מ}. בין 0.1 ל-0.9 נמצאת הכמות שנמדדה ב-82% מהמקרים"""
        s = math.sqrt(max(0, f['mm']))
        v = [max(0, c[0] + c[1] * s + c[2] * f['lg']) ** 2 for c in (self.d['q'][k] for k in sorted(self.d['q'], key=float))]
        return dict(zip(sorted(self.d['q'], key=float), np.maximum.accumulate(v).tolist()))

    def exceed(self, f, p=None):
        """הסיכוי ליותר מ-1, 5, 10 ו-20 מ"מ. אף פעם לא יותר מהסיכוי לגשם עצמו"""
        x, out, top = [1, f['lg'], f['wet'], f['near'], math.sqrt(max(0, f['mm']))], {}, 1 if p is None else p
        for k in sorted(self.d['ex'], key=float):
            top = min(top, sig(sum(a * b for a, b in zip(self.d['ex'][k], x))))
            out[k] = top
        return out

    def answer(self, p):
        return None if p is None else 'yes' if p >= self.d['yes'] else 'no' if p <= self.d['no'] else 'maybe'

    def hourly(self, M, a, b):
        """הסיכוי בכל שעה לחוד"""
        return [self.chance(self.features(M, h, h + 1)) for h in range(a, b)]


def sig(z):
    return 1 / (1 + math.exp(-min(30, max(-30, z))))
