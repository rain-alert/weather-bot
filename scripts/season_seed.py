"""5.0: יוצר את rainbot/data/season_seed.json: הגלים שהבוט החי עבר לפני 5.0, לפי המדד הרשמי ומה שנשלח בפועל.

    python scripts/season_seed.py            (הקלט: scripts/data/live_rows.json.gz ו-live_learning.json.gz)
"""
import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from rainbot import scorecard as sc  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.season import SINCE  # noqa: E402
from replay_full import load  # noqa: E402
from scorecard import ERAS  # noqa: E402

rows = load(os.path.join(HERE, "data", "live_rows.json.gz"))
reports = load(os.path.join(HERE, "data", "live_learning.json.gz"))["learning"]["user"]
eras, cards = [], []
for name, a, b in ERAS:
    a, b = (datetime.fromisoformat(x).replace(tzinfo=TZ) for x in (a, b))
    r = sc.score(rows, reports, a, b)
    eras.append({"v": name, "from": a.date().isoformat(), "to": b.date().isoformat(),
                 **{k: r[k] for k in ("waves", "warned", "lead_med", "err1_med", "err2_med", "alerts", "false", "repeats",
                                      "cancels", "wrong_cancels", "messages")}})
    cards += [dict(c, v=name) for c in r["cards"]]
with open(os.path.join(HERE, "..", "rainbot", "data", "season_seed.json"), "w") as f:
    json.dump({"until": SINCE, "eras": eras, "cards": cards}, f, ensure_ascii=False, separators=(",", ":"))
for e in eras:
    print(e)
