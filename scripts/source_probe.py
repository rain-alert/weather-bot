"""5.0: בדיקה ידנית של מקורות אפשריים למד גשם בלי מפתח (רק מ-GitHub Actions יש גישה ל-ims.gov.il).

    python scripts/source_probe.py

מדפיס לכל כתובת: סטטוס, גודל, זמן, ותחילת התוכן. לא משנה כלום בבוט."""
import re
import sys
import time

import requests

sys.path.insert(0, ".")
from rainbot.ims_radar import HEADERS, IMS_RADAR_BASE  # noqa: E402

X = "/sites/default/files/ims_data/xml_files/"
PATHS = [X + "imslasthour.xml", X + "imslast24.xml", "/he/locations_info", "/he/now_analysis/2", "/he/stations", "/en/data_gov",
         "/he/current_data"]

for p in PATHS:
    t = time.time()
    try:
        r = requests.get(IMS_RADAR_BASE + p, headers=HEADERS, timeout=(5, 20))
        body = r.text
        print(f"\n=== {p}: HTTP {r.status_code} {len(r.content)}B {time.time() - t:.1f}s {r.headers.get('content-type')} "
              f"modified {r.headers.get('last-modified')}")
        print(re.sub(r"\s+", " ", body)[:900])
        for key in ("BET DAGAN", "Bet Dagan", "TEL AVIV", "גבעת שמואל", "Givat Shmuel"):
            i = body.find(key)
            if i >= 0:
                print(f"-- {key}:", re.sub(r"\s+", " ", body[max(0, i - 200):i + 700]))
        for m in sorted(set(re.findall(r"[\w/.:-]+(?:lasthour|last_hour|station_data|envista|xml_files)[\w/.:-]*", body)))[:20]:
            print("-- link", m)
    except requests.RequestException as e:
        print(f"\n=== {p}: {type(e).__name__}")
