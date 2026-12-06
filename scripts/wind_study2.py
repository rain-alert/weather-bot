"""4.0 (מחקר, שלב 2): מקורות רוח נוספים, לא רק Open-Meteo, והשפעת רוח חזקה על הדיוק.

    python scripts/wind_study2.py --out wind/wind_study2.json

מקורות שנבדקים (כל אחד רק אם הוא זמין מהרשת של GitHub):
  sonde      בלון המדידה של בית דגן (40179 / LLBD), מדידה אמיתית ב-00Z וב-12Z, 850 ו-700 hPa.
             נלקח הבלון הקרוב בזמן (עד 6 שעות). מקור: IEM RAOB, ואם לא - אוניברסיטת ויומינג.
  metar      תחנת נתב"ג (LLBG), רוח 10 מ' בכל חצי שעה. מקור: IEM ASOS.
  om_<model> מודלים נוספים דרך Open-Meteo: ECMWF IFS, GFS, ICON (700 hPa).

שתי שאלות:
  1. האם מקור הרוח מנבא את תנועת הגשם (יחס מהירות, הפרש כיוון) טוב יותר ממה שנמדד ב-wind_study.py.
  2. השאלה של איתי (7.12 01:37, "הרוחות החזקות הקדימו את הגשם"): האם כשהרוח חזקה, הגשם מגיע מוקדם יותר
     מהזמן שהמכ"ם חזה? טעות זמן ההגעה לפי המכ"ם, לפי עוצמת הרוח (בנתב"ג ובבלון). אם יש הטיה קבועה ברוח חזקה,
     בודקים תיקון שנקבע רק מהחלונות האחרים (בלי התאמת יתר) - ומשלבים רק אם הוא משפר.
"""
import argparse
import csv
import io
import json
import math
import os
import statistics
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import requests

sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.join(os.getcwd(), "scripts"))
from rainbot import learn  # noqa: E402
from rainbot.analysis import clean_field, estimate_motion, motion_weights  # noqa: E402
from rainbot.config import TARGET_LAT, TARGET_LON, TZ  # noqa: E402
from rainbot.radar import XX, YY  # noqa: E402
from wind_study import cached_frames, eta_mid, onsets  # noqa: E402

WINDOWS = [("2026-11-07T06:00", "2026-11-08T16:00"), ("2026-11-29T00:30", "2026-11-29T18:30"),
           ("2026-12-01T18:00", "2026-12-02T20:00"), ("2026-12-02T20:00", "2026-12-04T14:40"),
           ("2026-12-04T14:40", "2026-12-06T01:30"), ("2026-12-06T01:30", "2026-12-06T23:50"),
           ("2026-12-06T23:50", "2026-12-07T02:40")]   # הלילה של 7.12 (הגל של 01:37, רוח חזקה)
UA = {"User-Agent": "rain-bot-research/1.0"}
KT = 1.852


def uv(speed_kmh, dir_from):
    to = math.radians((dir_from + 180.0) % 360)
    return speed_kmh * math.sin(to), speed_kmh * math.cos(to)


# ---------- מקורות ----------
def sonde_iem(session, t):
    for st in ("LLBD", "40179", "OLBD"):
        try:
            r = session.get("https://mesonet.agron.iastate.edu/json/raob.py",
                            params={"ts": t.strftime("%Y%m%d%H%M"), "station": st}, headers=UA, timeout=30)
            if r.status_code != 200:
                continue
            prof = (r.json().get("profiles") or [{}])[0].get("profile") or []
            out = {}
            for p in prof:
                if p.get("pres") in (850, 700) and p.get("sknt") is not None and p.get("drct") is not None:
                    out[str(int(p["pres"]))] = uv(p["sknt"] * KT, p["drct"])
            if out:
                return out, "iem:" + st
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
            continue
    return None, None


def sonde_uwyo(session, t):
    try:
        r = session.get("https://weather.uwyo.edu/wsgi/sounding",
                        params={"datetime": t.strftime("%Y-%m-%d %H:%M:%S"), "id": "40179", "type": "TEXT:CSV",
                                "src": "UNKNOWN"}, headers=UA, timeout=30)
        if r.status_code != 200 or "pressure" not in r.text[:400].lower():
            return None, None
        rd = csv.DictReader(io.StringIO(r.text))
        out = {}
        for row in rd:
            keys = {k.lower().strip(): v for k, v in row.items() if k}
            pk = next((k for k in keys if k.startswith("pressure")), None)
            sk = next((k for k in keys if k.startswith("speed")), None)
            dk = next((k for k in keys if k.startswith("direction")), None)
            if not (pk and sk and dk):
                continue
            try:
                p = round(float(keys[pk]))
                s, d = float(keys[sk]), float(keys[dk])
            except ValueError:
                continue
            if p in (850, 700):
                unit_kt = "knot" in sk
                out[str(p)] = uv(s * (KT if unit_kt else 3.6), d)
        return (out, "uwyo") if out else (None, None)
    except requests.RequestException:
        return None, None


def soundings(session, t0, t1):
    res, srcs = {}, set()
    t = t0.astimezone(timezone.utc).replace(hour=0 if t0.astimezone(timezone.utc).hour < 12 else 12,
                                            minute=0, second=0, microsecond=0) - timedelta(hours=12)
    while t <= t1 + timedelta(hours=12):
        w, src = sonde_iem(session, t)
        if not w:
            w, src = sonde_uwyo(session, t)
        if w:
            res[t] = w
            srcs.add(src)
        t += timedelta(hours=12)
    return res, sorted(srcs)


def metar(session, t0, t1):
    a, b = t0.astimezone(timezone.utc) - timedelta(hours=2), t1.astimezone(timezone.utc) + timedelta(hours=2)
    r = session.get("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py",
                    params={"station": "LLBG", "data": ["drct", "sknt", "gust"], "year1": a.year, "month1": a.month,
                            "day1": a.day, "year2": (b + timedelta(days=1)).year, "month2": (b + timedelta(days=1)).month, "day2": (b + timedelta(days=1)).day, "tz": "Etc/UTC",
                            "format": "onlycomma", "latlon": "no", "missing": "M", "report_type": [3, 4]},
                    headers=UA, timeout=60)
    r.raise_for_status()
    out = {}
    for row in csv.DictReader(io.StringIO(r.text)):
        try:
            tt = datetime.strptime(row["valid"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
            s, d = float(row["sknt"]), float(row["drct"])
        except (ValueError, KeyError):
            continue
        g = row.get("gust")
        out[tt] = {"uv": uv(s * KT, d), "spd": s * KT, "gust": float(g) * KT if g not in (None, "M", "") else None}
    return out


def om_models(session, d0, d1):
    out = {}
    for model in ("ecmwf_ifs025", "gfs_seamless", "icon_seamless"):
        try:
            r = session.get("https://historical-forecast-api.open-meteo.com/v1/forecast",
                            params={"latitude": TARGET_LAT, "longitude": TARGET_LON, "start_date": d0, "end_date": d1,
                                    "hourly": "wind_speed_700hPa,wind_direction_700hPa", "models": model,
                                    "timezone": "UTC"}, headers=UA, timeout=30)
            r.raise_for_status()
            h = r.json()["hourly"]
            m = {}
            for i, t in enumerate(h["time"]):
                s, d = h["wind_speed_700hPa"][i], h["wind_direction_700hPa"][i]
                if s is not None and d is not None:
                    m[datetime.fromisoformat(t).replace(tzinfo=timezone.utc)] = uv(s, d)
            out[model] = m
        except (requests.RequestException, KeyError, ValueError) as ex:
            print("om", model, "failed", ex)
    return out


def nearest(d, t, max_h):
    if not d:
        return None
    tu = t.astimezone(timezone.utc)
    k = min(d, key=lambda x: abs((x - tu).total_seconds()))
    return d[k] if abs((k - tu).total_seconds()) <= max_h * 3600 else None


def stat(v):
    return {"n": len(v), "med_abs": round(statistics.median([abs(x) for x in v]), 1) if v else None,
            "bias": round(statistics.median(v), 1) if v else None,
            "within10": round(sum(1 for x in v if abs(x) <= 10) / len(v), 2) if v else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    data, avail = [], {"sonde": [], "metar": 0, "om": {}}
    with requests.Session() as session:
        fr = cached_frames(session)
        for wi, (s, e) in enumerate(WINDOWS):
            t0 = datetime.fromisoformat(s).replace(tzinfo=TZ)
            t1 = datetime.fromisoformat(e).replace(tzinfo=TZ)
            snd, ssrc = soundings(session, t0, t1)
            avail["sonde"] += ssrc
            try:
                met = metar(session, t0, t1)
            except requests.RequestException as ex:
                print("metar failed", ex)
                met = {}
            avail["metar"] += len(met)
            om = om_models(session, t0.date().isoformat(), (t1.date() + timedelta(days=1)).isoformat())
            for k, v in om.items():
                avail["om"][k] = avail["om"].get(k, 0) + len(v)
            rows, t = [], t0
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
                wind = {}
                sw = nearest(snd, t, 6)
                for lvl, vec in (sw or {}).items():
                    wind["sonde" + lvl] = vec
                mt = nearest(met, t, 0.75)
                if mt:
                    wind["metar"] = mt["uv"]
                for k, v in om.items():
                    x = nearest(v, t, 1)
                    if x:
                        wind["om_" + k] = x
                rows.append({"t": t, "w": wi, "m": m, "near": near, "at": learn.point_wet(fields[-1]), "wind": wind,
                             "msp": mt["spd"] if mt else None, "gust": mt["gust"] if mt else None,
                             "cl": cleaned[-1] if near is not None and near <= 80 else None})
                t += timedelta(minutes=10)
            ons = onsets(rows)
            for r in rows:
                nxt = next((o for o in ons if o > r["t"]), None)
                r["obs"] = (nxt - r["t"]).total_seconds() / 60 if nxt and (nxt - r["t"]) <= timedelta(minutes=120) else None
            data += rows
            print(s, len(rows), "frames", len(ons), "onsets", [o.strftime("%m-%d %H:%M") for o in ons],
                  "sonde", len(snd), ssrc, "metar", len(met), "om", {k: len(v) for k, v in om.items()}, flush=True)

    def ok(r):
        return r["m"] and r["m"]["consistent"] and r["m"]["quality"] >= 0.4

    good = [r for r in data if ok(r) and r["near"] is not None and r["near"] <= 80]
    rep = {"available": {"sonde_sources": sorted(set(avail["sonde"])), "metar_obs": avail["metar"], "om": avail["om"]},
           "motion": {}, "eta": {}, "strong_wind": {}}
    keys = sorted({k for r in good for k in r["wind"]})
    for k in keys:
        ratios, angs = [], []
        for r in good:
            if k not in r["wind"]:
                continue
            wx, wy = r["wind"][k]
            ws = math.hypot(wx, wy)
            if ws < 1:
                continue
            ratios.append(r["m"]["speed"] / ws)
            angs.append(abs((math.degrees(math.atan2(wx, wy) - math.atan2(r["m"]["vx"], r["m"]["vy"])) + 180) % 360 - 180))
        if ratios:
            rep["motion"][k] = {"n": len(ratios), "speed_ratio_med": round(statistics.median(ratios), 2),
                                "ratio_iqr": [round(float(np.percentile(ratios, 25)), 2),
                                              round(float(np.percentile(ratios, 75)), 2)],
                                "angle_med": round(statistics.median(angs), 1),
                                "angle_p90": round(float(np.percentile(angs, 90)), 1)}
    # ETA לפי כל מקור (גורם מהירות מהחלונות האחרים), מול המכ"ם, על אותם פריימים
    for k in keys:
        res = {"radar": [], "wind": [], "blend": [], "wind_on_bad": []}
        for wi in range(len(WINDOWS)):
            train = [r for r in good if r["w"] != wi and k in r["wind"] and math.hypot(*r["wind"][k]) >= 1]
            if len(train) < 20:
                continue
            fac = statistics.median(r["m"]["speed"] / math.hypot(*r["wind"][k]) for r in train)
            for r in data:
                if r["w"] != wi or r["obs"] is None or r["cl"] is None or k not in r["wind"]:
                    continue
                wx, wy = (v * fac for v in r["wind"][k])
                we = eta_mid(r["cl"], wx, wy)
                if ok(r):
                    re_ = eta_mid(r["cl"], r["m"]["vx"], r["m"]["vy"])
                    if re_ is None or we is None:
                        continue
                    res["radar"].append(re_ - r["obs"])
                    res["wind"].append(we - r["obs"])
                    be = eta_mid(r["cl"], (r["m"]["vx"] * 3 + wx) / 4, (r["m"]["vy"] * 3 + wy) / 4)
                    if be is not None:
                        res["blend"].append(be - r["obs"])
                elif we is not None:
                    res["wind_on_bad"].append(we - r["obs"])
        rep["eta"][k] = {n: stat(v) for n, v in res.items()}
    # רוח חזקה: האם המכ"ם מאחר (הגשם מגיע לפני הזמן) כשהרוח חזקה? טעות = חזוי פחות בפועל (שלילי = הגשם הקדים)
    errs = []
    for r in data:
        if r["obs"] is None or r["cl"] is None or not ok(r):
            continue
        re_ = eta_mid(r["cl"], r["m"]["vx"], r["m"]["vy"])
        if re_ is None or re_ > 90:
            continue
        s850 = math.hypot(*r["wind"]["sonde850"]) if "sonde850" in r["wind"] else None
        errs.append({"w": r["w"], "err": re_ - r["obs"], "msp": r["msp"], "gust": r["gust"], "s850": s850,
                     "rspd": r["m"]["speed"], "t": r["t"].strftime("%m-%d %H:%M"), "eta": round(re_), "obs": r["obs"]})
    for name, key, edges in (("metar_10m_kmh", "msp", (0, 15, 25, 35, 200)), ("gust_kmh", "gust", (0, 35, 50, 200)),
                             ("sonde850_kmh", "s850", (0, 40, 60, 80, 300)), ("radar_speed_kmh", "rspd", (0, 30, 45, 60, 300))):
        rep["strong_wind"][name] = {f"{lo}-{hi}": stat([x["err"] for x in errs if x[key] is not None and lo <= x[key] < hi])
                                    for lo, hi in zip(edges, edges[1:])}
    # תיקון לרוח חזקה (נבחן רק אם יש הטיה): גורם לזמן לפי רוח 10 מ' בנתב"ג, נקבע מהחלונות האחרים
    cv = {"base": [], "corr": []}
    for wi in range(len(WINDOWS)):
        tr = [x for x in errs if x["w"] != wi and x["msp"] is not None and x["msp"] >= 25 and x["obs"] > 0]
        if len(tr) < 10:
            continue
        fac = statistics.median(x["obs"] / max(x["eta"], 1) for x in tr)
        for x in errs:
            if x["w"] != wi:
                continue
            cv["base"].append(x["err"])
            e2 = x["eta"] * fac - x["obs"] if (x["msp"] is not None and x["msp"] >= 25) else x["err"]
            cv["corr"].append(e2)
    rep["strong_wind_correction_cv"] = {k: stat(v) for k, v in cv.items()}
    rep["tonight"] = [x for x in errs if x["w"] == len(WINDOWS) - 1]
    print(json.dumps(rep, indent=1, ensure_ascii=False))
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(rep, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
