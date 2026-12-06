"""4.0 (מחקר): האם נתוני רוח מוסיפים ערך מדיד?

    python scripts/wind_study.py --out backtest/wind_study.json

לכל פריים בארכיון של מכ"ם השירות המטאורולוגי (כל 10 דק'), עם גשם עד 80 ק"מ:
  1. תנועת הגשם לפי המכ"ם (כמו בבוט: estimate_motion על 4 פריימים).
  2. הרוח של המודלים (Open-Meteo, תחזית היסטורית) ב-925/850/700/600/500 hPa באותה שעה.
  3. השוואה: הפרש מהירות וכיוון, ואיזה גובה מתאים הכי טוב לתנועת התאים.
  4. ערך לזמן ההגעה: בפריימים שבהם התנועה מהמכ"ם לא אמינה (אין / לא עקבית / איכות נמוכה), מה הטעות של זמן
     הגעה לפי הרוח, מול התחלת הגשם בפועל (20+ dBZ עד 2.5 ק"מ). ובפריימים שבהם המכ"ם אמין - האם שילוב עם הרוח
     משפר. גורם המהירות של הרוח נקבע בכל חלון רק מהחלונות האחרים (בלי התאמת יתר).
"""
import argparse
import json
import math
import os
import statistics
import sys
from datetime import datetime, timedelta

import numpy as np
import requests

sys.path.insert(0, os.getcwd())
from rainbot import backtest, learn  # noqa: E402
from rainbot.analysis import clean_field, estimate_motion, motion_weights, predict_eta  # noqa: E402
from rainbot.config import TARGET_LAT, TARGET_LON, TZ  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402

WINDOWS = [("2026-11-07T06:00", "2026-11-08T16:00"), ("2026-11-29T00:30", "2026-11-29T18:30"),
           ("2026-12-01T18:00", "2026-12-02T20:00"), ("2026-12-02T20:00", "2026-12-04T14:40"),
           ("2026-12-04T14:40", "2026-12-06T01:30"), ("2026-12-06T01:30", "2026-12-06T23:50")]
LEVELS = (925, 850, 700, 600, 500)
URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"


def cached_frames(session):
    fr = backtest.Frames(session)
    cache = os.environ.get("FRAME_CACHE")
    if not cache:
        return fr
    os.makedirs(cache, exist_ok=True)
    orig = fr.get

    def get(t):
        fn = os.path.join(cache, f"{t:%Y%m%d%H%M}.npy")
        if os.path.exists(fn):
            return np.load(fn)
        if os.path.exists(fn + ".none"):
            return None
        v = orig(t)
        if v is None:
            open(fn + ".none", "w").close()
        else:
            np.save(fn, v)
        return v
    fr.get = get
    return fr


def winds(session, d0, d1):
    hourly = ",".join(f"wind_speed_{l}hPa,wind_direction_{l}hPa" for l in LEVELS) + ",wind_speed_10m,wind_direction_10m"
    r = session.get(URL, params={"latitude": TARGET_LAT, "longitude": TARGET_LON, "start_date": d0, "end_date": d1,
                                 "hourly": hourly, "timezone": "Asia/Jerusalem"}, timeout=30)
    r.raise_for_status()
    h = r.json()["hourly"]
    out = {}
    for i, t in enumerate(h["time"]):
        row = {}
        for l in list(LEVELS) + ["10m"]:
            k = f"{l}hPa" if l != "10m" else "10m"
            s, d = h.get(f"wind_speed_{k}", [None])[i], h.get(f"wind_direction_{k}", [None])[i]
            if s is None or d is None:
                continue
            to = math.radians((d + 180.0) % 360)     # הכיוון שאליו הרוח נושבת
            row[str(l)] = (s * math.sin(to), s * math.cos(to))
        out[datetime.fromisoformat(t).replace(tzinfo=TZ)] = row
    return out


def wind_at(w, t):
    h0 = t.replace(minute=0, second=0, microsecond=0)
    a, b = w.get(h0), w.get(h0 + timedelta(hours=1))
    if not a or not b:
        return a or b
    f = (t - h0).total_seconds() / 3600.0
    return {k: (a[k][0] * (1 - f) + b[k][0] * f, a[k][1] * (1 - f) + b[k][1] * f) for k in a if k in b}


def onsets(rows):
    out, dry_since, wet = [], None, None
    for r in rows:
        if r["at"]:
            if wet is False and dry_since and r["t"] - dry_since >= timedelta(minutes=30):
                out.append(r["t"])
            wet = True
        else:
            if wet is not False:
                dry_since = r["t"]
            wet = False
    return out


def eta_mid(cleaned, vx, vy):
    s = math.hypot(vx, vy)
    if s < 5:
        return None
    e = predict_eta(cleaned, {"vx": vx, "vy": vy, "speed": s})
    return e[0] if e else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    data = []
    with requests.Session() as session:
        fr = cached_frames(session)
        for wi, (s, e) in enumerate(WINDOWS):
            t0 = datetime.fromisoformat(s).replace(tzinfo=TZ)
            t1 = datetime.fromisoformat(e).replace(tzinfo=TZ)
            try:
                w = winds(session, t0.date().isoformat(), t1.date().isoformat())
            except (requests.RequestException, KeyError, ValueError) as ex:
                print("wind fetch failed", s, ex)
                continue
            t = t0
            rows = []
            while t <= t1:
                ts = [t - timedelta(minutes=10 * k) for k in (3, 2, 1, 0)]
                fields = [fr.get(x) for x in ts]
                if any(f is None for f in fields):
                    t += timedelta(minutes=10)
                    continue
                cleaned = [clean_field(f)[0] for f in fields]
                m = estimate_motion([motion_weights(c) for c in cleaned], [int(x.timestamp()) for x in ts])
                dist = np.hypot(XX, YY)
                near = float(dist[cleaned[-1] > 0].min()) if (cleaned[-1] > 0).any() else None
                rows.append({"t": t, "w": wi, "m": m, "near": near, "at": learn.point_wet(fields[-1]),
                             "wind": wind_at(w, t), "cl": cleaned[-1] if near is not None and near <= 80 else None})
                t += timedelta(minutes=10)
            ons = onsets(rows)
            for r in rows:
                nxt = next((o for o in ons if o > r["t"]), None)
                r["obs"] = (nxt - r["t"]).total_seconds() / 60 if nxt and (nxt - r["t"]) <= timedelta(minutes=120) else None
            data += rows
            print(s, len(rows), "frames", len(ons), "onsets", flush=True)

    rep = {"levels": {}, "eta": {}}
    good = [r for r in data if r["m"] and r["m"]["consistent"] and r["m"]["quality"] >= 0.4 and r["near"] is not None
            and r["near"] <= 80 and r["wind"]]
    rep["n_good_motion"] = len(good)
    rep["n_rain_frames"] = sum(1 for r in data if r["near"] is not None and r["near"] <= 80)
    rep["n_bad_motion"] = sum(1 for r in data if r["near"] is not None and r["near"] <= 80
                              and not (r["m"] and r["m"]["consistent"] and r["m"]["quality"] >= 0.4))
    for l in [str(x) for x in LEVELS] + ["10m"]:
        ratios, angs, vecerr = [], [], []
        for r in good:
            if l not in r["wind"]:
                continue
            wx, wy = r["wind"][l]
            ws = math.hypot(wx, wy)
            ms = r["m"]["speed"]
            if ws < 1:
                continue
            ratios.append(ms / ws)
            angs.append(abs((math.degrees(math.atan2(wx, wy) - math.atan2(r["m"]["vx"], r["m"]["vy"])) + 180) % 360 - 180))
            vecerr.append(math.hypot(wx - r["m"]["vx"], wy - r["m"]["vy"]) / max(ms, 1))
        if ratios:
            rep["levels"][l] = {"n": len(ratios), "speed_ratio_med": round(statistics.median(ratios), 2),
                                "ratio_iqr": [round(float(np.percentile(ratios, 25)), 2), round(float(np.percentile(ratios, 75)), 2)],
                                "angle_med": round(statistics.median(angs), 1), "angle_p90": round(float(np.percentile(angs, 90)), 1),
                                "vec_err_rel_med": round(statistics.median(vecerr), 2)}
    # ETA: רוח מול מכ"ם, גורם מהירות מהחלונות האחרים בלבד
    for l in ("850", "700", "600"):
        res = {"radar_good": [], "wind_on_good": [], "blend_on_good": [], "wind_on_bad": []}
        for wi in range(len(WINDOWS)):
            train = [r for r in good if r["w"] != wi and l in r["wind"]]
            if len(train) < 20:
                continue
            fac = statistics.median(r["m"]["speed"] / max(math.hypot(*r["wind"][l]), 1) for r in train)
            for r in data:
                if r["w"] != wi or r["obs"] is None or r["cl"] is None or not r["wind"] or l not in r["wind"]:
                    continue
                wx, wy = (v * fac for v in r["wind"][l])
                we = eta_mid(r["cl"], wx, wy)
                ok = r["m"] and r["m"]["consistent"] and r["m"]["quality"] >= 0.4
                if ok:
                    re_ = eta_mid(r["cl"], r["m"]["vx"], r["m"]["vy"])
                    if re_ is not None:
                        res["radar_good"].append(re_ - r["obs"])
                        if we is not None:
                            res["wind_on_good"].append(we - r["obs"])
                            be = eta_mid(r["cl"], (r["m"]["vx"] * 3 + wx) / 4, (r["m"]["vy"] * 3 + wy) / 4)
                            if be is not None:
                                res["blend_on_good"].append(be - r["obs"])
                elif we is not None:
                    res["wind_on_bad"].append(we - r["obs"])
        rep["eta"][l] = {k: {"n": len(v), "med_abs": round(statistics.median([abs(x) for x in v]), 1) if v else None,
                             "bias": round(statistics.median(v), 1) if v else None,
                             "within10": round(sum(1 for x in v if abs(x) <= 10) / len(v), 2) if v else None}
                         for k, v in res.items()}
    print(json.dumps(rep, indent=1))
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(rep, f, indent=1)


if __name__ == "__main__":
    main()
