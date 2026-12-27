"""תמונות המכ"ם לאתר הציבורי (5.3): התמונה המלאה של השירות המטאורולוגי, כל הארץ, כ-600 מטר לפיקסל.

עד 5.2 האתר קיבל את רשת העבודה של הבוט: 2 ק"מ לפיקסל, רק סביב גבעת שמואל. התמונות המקוריות יורדות ממילא לניתוח
(ims_radar.ORIGINALS), וכאן הן רק נצבעות מחדש, באותו סף ובאותם צבעים כמו התמונה בטלגרם. זה קורה אחרי שההתראות נשלחו.

השם של כל תמונה הוא שעת המדידה שלה. עד 5.2 השמות היו קבועים (radar_0..3), ומי שקיבל עותק שמור של GitHub (עד 5 דקות)
ראה תמונה ישנה עם שעה חדשה."""
import io
import os
import re
import shutil

import numpy as np
from PIL import Image

from . import config, ims_radar
from .render import DBZ_COLORS

KEEP_MIN = 60
ALPHA = 200
(_LAT_A, _LON_A), (_LAT_B, _LON_B) = config.IMS_RADAR_BOUNDS
BOUNDS = [[round(min(_LAT_A, _LAT_B), 5), round(min(_LON_A, _LON_B), 5)],
          [round(max(_LAT_A, _LAT_B), 5), round(max(_LON_A, _LON_B), 5)]]


def recolor(png):
    """התמונה של השירות -> PNG שקוף עם 6 דרגות עוצמה (15+ dBZ)"""
    rgba = np.ascontiguousarray(Image.open(io.BytesIO(png)).convert("RGBA"))
    colors, at = np.unique(rgba.view(np.uint32).ravel(), return_inverse=True)
    colors = colors.view(np.uint8).reshape(-1, 4)
    dbz = np.where(colors[:, 3] >= 128, ims_radar.color_dbz(colors[:, :3].astype(float)), 0.0)
    level = np.searchsorted([lo for lo, _ in DBZ_COLORS], dbz, side="right").astype(np.uint8)
    img = Image.fromarray(level[at].reshape(rgba.shape[:2]), "P")
    img.putpalette([0, 0, 0] + [v for _, rgb in DBZ_COLORS for v in rgb])
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True, bits=4, transparency=bytes([0] + [ALPHA] * len(DBZ_COLORS)))
    return out.getvalue()


def folder():
    return os.path.join(config.STATE_DIR, "radar_pub")


def _times(path):
    try:
        found = (re.fullmatch(r"radar_(\d+)\.png", n) for n in os.listdir(path))
    except OSError:
        return []
    return sorted(int(m[1]) for m in found if m)


def update(originals):
    """שומר את התמונות החדשות (originals: {זמן: PNG מקורי}, מתרוקן) ומוחק את מה שישן משעה"""
    path = folder()
    while originals:
        t, png = originals.popitem()
        os.makedirs(path, exist_ok=True)
        name = os.path.join(path, f"radar_{int(t)}.png")
        with open(name + ".tmp", "wb") as f:
            f.write(recolor(png))
        os.replace(name + ".tmp", name)
    times = _times(path)
    for t in times:
        if times[-1] - t > KEEP_MIN * 60:
            os.remove(os.path.join(path, f"radar_{t}.png"))


def publish(now):
    """מעתיק את התמונות לתיקיית הפרסום. מחזיר מה האתר צריך כדי להציג אותן, או None. גם כשהבוט עבר לגיבוי התמונות
    האחרונות של השירות נשארות, והאתר כותב מתי הן נמדדו. אחרי MAX_FRAME_AGE_MIN הן יורדות"""
    times = _times(folder())
    if times and now.timestamp() - times[-1] > config.MAX_FRAME_AGE_MIN * 60:
        times = []
    os.makedirs(config.STATUS_DIR, exist_ok=True)
    for t in set(_times(config.STATUS_DIR)) - set(times):
        os.remove(os.path.join(config.STATUS_DIR, f"radar_{t}.png"))
    for t in times:
        shutil.copyfile(os.path.join(folder(), f"radar_{t}.png"), os.path.join(config.STATUS_DIR, f"radar_{t}.png"))
    return {"bounds": BOUNDS, "src": "ims", "list": [{"t": t, "file": f"radar_{t}.png"} for t in times]} if times else None
