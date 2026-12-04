"""3.5.1: השוואה לגל אחד - מה נשלח (השיטה הישנה) לעומת הממוצע של 3.5.1, פריים אחרי פריים.

    python scripts/wave_compare.py --start 2026-12-04T13:00 --end 2026-12-04T16:00
"""
import argparse
import os
import sys
from datetime import datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import requests  # noqa: E402

import eta_study  # noqa: E402
from rainbot.backtest import Frames  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    a = ap.parse_args()
    eta_study.STEP = 5
    with requests.Session() as session:
        preds, on4, on25 = eta_study.collect("wave", a.start, a.end, Frames(session))
    print("התחלות גשם עד 4 ק\"מ:", on4)
    print("התחלות גשם עד 2.5 ק\"מ:", on25)
    print("פריים | מקור | ישן | דיסקה | נקודה (סיכוי) | 3.5.1 | הגעה ישן | הגעה 3.5.1")
    for x in preds:
        t = datetime.fromisoformat(x["t"])
        b = eta_study.base_mean(x)
        print(f"{x['t'][11:16]} | {x['src']} | {x['cur']:.0f} | "
              f"{'-' if x['disc'] is None else round(x['disc'])} | "
              f"{'-' if x['nc'] is None else x['nc']} ({x['ncp']}) | {b:.0f} | "
              f"{(t + timedelta(minutes=x['cur'])).strftime('%H:%M')} | {(t + timedelta(minutes=b)).strftime('%H:%M')}")


if __name__ == "__main__":
    main()
