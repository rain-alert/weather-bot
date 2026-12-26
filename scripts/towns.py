"""רשימת היישובים לחיפוש באתר, ונקודות תחזית נוספות ליישובים שרחוקים מ-175 המקומות של השירות המטאורולוגי.

    python scripts/towns.py <cities.json>   ->  docs/towns.json, outlook/extra.json   (אחר כך: scripts/outlook_grid.py)

cities.json: השמות והקואורדינטות מ-https://github.com/eladnava/pikud-haoref-api (Apache 2.0). מריצים רק כשרשימת המקומות משתנה"""
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAR = 10          # ק"מ. יישוב רחוק יותר מנקודת תחזית מקבל נקודה משלו, או של שכן
# לא יישובים: אזורי תעשייה, חוות, מתקנים, צמתים
NOT_TOWN = re.compile(r'(^|\s)(אזור|איזור) תעשי|^(חוות|החווה|פארק|מתחם|צומת|תחנת|חניון|מלונות|אתר|נמל|מצפה מדרג|גבעות עדן) ?|^מרכז אזורי|^בי"ס|^בית ספר|^בתי מלון|תעשיון|^בחלק|^בחר|מכללת|וצומת|סנטר|^מיני ישראל')
# ערים שמופיעות מחולקות לשכונות. העיר עצמה נמצאת ברשימת המקומות
SPLIT = re.compile(r'^(אשדוד|אשקלון|באר שבע|הרצליה|חדרה|חיפה|ירושלים|נתניה|ראשון לציון|רמת גן|תל אביב|עכו|צפת|קצרין|מודיעין)\s*-')
ALSO = {'תל אביב': 'תל אביב-יפו', 'יפו': 'תל אביב-יפו', 'מודיעין': 'מודיעין-מכבים-רעות', 'מכבים': 'מודיעין-מכבים-רעות', 'רעות': 'מודיעין-מכבים-רעות',
        'יהוד': 'יהוד-מונסון', 'מעלות': 'מעלות-תרשיחא', 'תרשיחא': 'מעלות-תרשיחא', 'פרדס חנה': 'פרדס חנה-כרכור', 'כרכור': 'פרדס חנה-כרכור',
        'נצרת עילית': 'נוף הגליל', 'חרמון': 'הר חרמון', 'הקריות': 'קריית מוצקין', 'קיבוץ עין גדי': 'עין גדי', 'ים המלח': 'עין גדי', 'הכרמל': 'פארק הכרמל'}

RENAME = {'אליפז ומכרות תמנע': 'אליפז', 'ואדי אל נעם דרום': 'ואדי אל נעם', 'מצוקי דרגות': 'מצפה שלם', "גבעת כ'ח": 'גבעת כ"ח', "ניר ח'ן": 'ניר ח"ן'}
# ראשי תיבות שנכתבו במקור עם גרש אחד: ביל'ו -> ביל"ו. ג' היא אות, ולא ראשי תיבות
SHORT = re.compile(r"([א-ת][א-ת]*[א-בד-ת])'([א-ת])(?=\s|$)")


def same(name):
    """אותו יישוב בכתיב אחר: מודיעין-מכבים-רעות ומודיעין מכבים רעות"""
    return re.sub(r'[\s-]+', ' ', name)


def km(a, b):
    return math.hypot((a[0] - b[0]) * 111.2, (a[1] - b[1]) * 111.2 * math.cos(math.radians(a[0])))


def main():
    cities = json.load(open(sys.argv[1], encoding='utf-8'))
    towns = {}
    for c in cities:
        name = re.sub(r'\s+', ' ', c['name']).strip()
        name = SHORT.sub(r'\1"\2', RENAME.get(name, name))
        if c['lat'] and not NOT_TOWN.search(name) and not SPLIT.search(name):
            towns[name] = (round(c['lat'], 4), round(c['lng'], 4))
    with open(os.path.join(ROOT, 'outlook', 'grid.json'), encoding='utf-8') as f:
        places = [p for p in json.load(f)['places'] if len(p) == 4]
    # כיסוי חמדן: בכל פעם היישוב שמקרב הכי הרבה יישובים שעוד רחוקים
    points, extra = [(p[0], (p[2], p[3])) for p in places], []
    left = {n: t for n, t in towns.items() if min(km(t, q) for _, q in points) > FAR}
    while left:
        near = {n: [m for m, u in left.items() if km(t, u) <= FAR] for n, t in left.items()}
        best = min(left, key=lambda n: (-len(near[n]), sum(km(left[n], left[m]) for m in near[n]) / len(near[n]), n))
        t = left[best]
        ims = min(places, key=lambda p: km(t, (p[2], p[3])))
        extra.append([9001 + len(extra), best, *t, ims[0]])
        points.append((extra[-1][0], t))
        left = {n: u for n, u in left.items() if n not in near[best]}
    known = {same(p[1]) for p in places} | {same(e[1]) for e in extra} | set(ALSO)
    ids = {p[1]: p[0] for p in places}
    out = [[a, ids[b], 0] for a, b in ALSO.items()]
    for name, t in sorted(towns.items()):
        if same(name) not in known:
            d, lid = min((km(t, q), i) for i, q in points)
            out.append([name, lid, round(d)])
    for path, d in (('docs/towns.json', out), ('outlook/extra.json', extra)):
        with open(os.path.join(ROOT, path), 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
            f.write('\n')
    print(len(out), 'יישובים לחיפוש,', len(extra), 'נקודות תחזית נוספות:', ', '.join(f'{e[1]}' for e in extra))


if __name__ == '__main__':
    main()
