"""קו החוף וכמה ערים ל-docs/land.json: מפת הגיבוי של האתר, כשהמפה הרגילה (OpenFreeMap) לא נטענת.

הרצה: python scripts/land.py land-10m.json
land-10m.json: מהחבילה world-atlas ב-npm. הנתונים הם Natural Earth, נחלת הכלל. מריצים רק אם רוצים לשנות את האזור או את הדיוק"""
import json
import sys
from pathlib import Path

BOX = (24, 25, 44, 40)                  # מערב, דרום, מזרח, צפון: כל מה שאפשר לראות במפה
NEAR = (33.5, 29, 36.5, 34)             # סביב ישראל שומרים על קו מדויק
FINE, COARSE = .002, .03                # במעלות: כ-200 מטר, וכ-3 ק"מ בשאר האזור
CITIES = [["חיפה", 32.80, 34.99, 1], ["תל אביב", 32.08, 34.78, 1], ["ירושלים", 31.78, 35.21], ["באר שבע", 31.25, 34.79], ["מצפה רמון", 30.61, 34.80], ["אילת", 29.56, 34.95]]      # 1 = השם בצד הים


def rings(topo):
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        out = []
        for dx, dy in arc:
            x, y = x + dx, y + dy
            out.append((x * sx + tx, y * sy + ty))
        arcs.append(out)
    for shape in topo["objects"]["land"]["geometries"]:
        for polygon in shape["arcs"] if shape["type"] == "MultiPolygon" else [shape["arcs"]]:
            line = []                   # רק הקו החיצוני: בתוך האזור אין ליבשה חורים
            for i in polygon[0]:
                part = arcs[i] if i >= 0 else arcs[~i][::-1]
                line += part[1:] if line else part
            yield line


def clip(ring):
    """חיתוך לתיבה, צלע אחרי צלע"""
    for axis, edge, keep in ((0, BOX[0], 1), (0, BOX[2], -1), (1, BOX[1], 1), (1, BOX[3], -1)):
        out = []
        for a, b in zip(ring[-1:] + ring[:-1], ring):
            ina, inb = ((p[axis] - edge) * keep >= 0 for p in (a, b))
            if ina != inb:
                t = (edge - a[axis]) / (b[axis] - a[axis])
                out.append(tuple(a[k] + t * (b[k] - a[k]) for k in (0, 1)))
            if inb:
                out.append(b)
        ring = out
        if not ring:
            break
    return ring


def simplify(line):
    """Douglas-Peucker, בלי נקודות שסטייתן מהקו קטנה מהדיוק של אותו מקום"""
    keep, stack = {0, len(line) - 1}, [(0, len(line) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = line[a], line[b]
        size, best, worst = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** .5, None, 1
        for i in range(a + 1, b):
            x, y = line[i]
            off = abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / size if size else ((x - x1) ** 2 + (y - y1) ** 2) ** .5
            near = NEAR[0] <= x <= NEAR[2] and NEAR[1] <= y <= NEAR[3]
            if off / (FINE if near else COARSE) > worst:
                best, worst = i, off / (FINE if near else COARSE)
        if best:
            keep.add(best)
            stack += [(a, best), (best, b)]
    return [line[i] for i in sorted(keep)]


def main():
    out = []
    for ring in rings(json.loads(Path(sys.argv[1]).read_text())):
        ring = clip(ring)
        if len(ring) < 4:
            continue
        half = len(ring) // 2           # קו סגור: מפשטים כל חצי לבד, כדי שלקו יהיו שני קצוות
        ring = simplify(ring[:half + 1])[:-1] + simplify(ring[half:] + ring[:1])
        if len(ring) > 5:
            out.append([[round(y, 3), round(x, 3)] for x, y in ring])
    path = Path(__file__).parent.parent / "docs" / "land.json"
    path.write_text(json.dumps({"land": sorted(out, key=len, reverse=True), "cities": CITIES}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(len(out), "קווים,", sum(map(len, out)), "נקודות,", path.stat().st_size, "בתים")


if __name__ == "__main__":
    main()
