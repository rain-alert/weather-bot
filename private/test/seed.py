"""ממלא את מסד הבדיקה המקומי (אמולטור) דרך הקוד שהבוט עצמו כותב איתו (rainbot/mirror.py). בלי שום נתון פרטי.

    python private/test/seed.py fill     ההודעות של 13-17.12 מהרצה חוזרת, מוזזות לימים האחרונים, עם תמונות, מצב ושורות
    python private/test/seed.py send     הודעה עם תמונה ועדכון אליה דרך telegram.py, מול טלגרם מדומה. מדפיס מתי אושרו
    python private/test/seed.py reports FILE    ריצה של הבוט שקוראת את הדיווחים מהאתר ועונה עליהם. המצב שלו נשמר ב-FILE"""
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, ROOT)
os.environ.setdefault("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
os.environ.update(STATE_DIR=tempfile.mkdtemp(), STATUS_DIR=tempfile.mkdtemp(), TELEGRAM_BOT_TOKEN="x", TELEGRAM_CHAT_ID="1")
import requests  # noqa: E402

from rainbot import config, family, memory, mirror, storage, telegram  # noqa: E402
from scripts.replay_full import load  # noqa: E402

DATA = os.path.join(ROOT, "scripts", "data")
FROM, TO = "2026-12-13T12", "2026-12-17T20"
KIND = {"text": "alert"}


def picture(n):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (900, 700), "#eef3f8")
    ImageDraw.Draw(im).ellipse((100 + n % 7 * 60, 150, 420 + n % 7 * 60, 480), fill="#2f7fd6")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def messages():
    """מה שהבוט היה שולח בימים האלה, לפי הקוד הנוכחי"""
    out = os.path.join(tempfile.mkdtemp(), "out.json")
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "replay_full.py"), ROOT, os.path.join(DATA, "live_rows.json.gz"),
                    os.path.join(DATA, "live_learning.json.gz"), out, FROM, TO], check=True, stdout=subprocess.DEVNULL)
    return load(out)["messages"]


def fill(m, now):
    host = os.environ["FIRESTORE_EMULATOR_HOST"]
    requests.delete(f"http://{host}/emulator/v1/projects/{m.store.project}/databases/(default)/documents", timeout=20).raise_for_status()
    sent = messages()
    shift = now - timedelta(minutes=25) - datetime.fromisoformat(sent[-1]["t"])
    moved = lambda t: (datetime.fromisoformat(t) + shift).isoformat(timespec="seconds")
    log, last = [], None
    for i, x in enumerate(sent):
        e = {"t": moved(x["t"]), "kind": KIND.get(x["kind"], x["kind"]), "text": x["text"], "id": 1000 + i}
        if x["kind"] == "alert":
            e["photo"], last = True, e["id"]
        elif x["kind"] == "update" and last:
            e["reply_to"] = last
        m.context = {"radar": moved(x["radar"]), "src": "ims", "stage": x.get("stage"), "eta": x.get("eta")}
        m.push(e, None, picture(i) if e.get("photo") and i > len(sent) - 40 else None)
        log.append(e)
    # הודעה עם קוד בתוכה: האתר מציג רק את התגיות שטלגרם מציג
    m.push({"t": moved(sent[0]["t"]), "kind": "alert", "id": 999, "text":
            '<b>מודגש</b> <img src=x onerror="window.HACKED=1"><script>window.HACKED=1</script><a href="javascript:window.HACKED=1">קישור</a>'})
    rows = [r for r in load(os.path.join(DATA, "live_rows.json.gz")) if "2026-12-16T20" < r["t"] < TO]
    rows = [{**r, **{k: moved(r[k]) for k in ("t", "radar") if r.get(k)}} for r in rows]
    # המקרים שבהם המכ"ם הישראלי מאכזב: לא ענה, איחר, ולא ענה אבל היו תמונות שמורות
    base = {k: v for k, v in rows[-1].items() if k not in ("radar_src", "radar_err", "sent")}
    for i, ims in enumerate(({"err": "הורדה נכשלה (ConnectTimeout)"}, {"age": 21.0}, {"age": 14.0, "stored": "הורדה נכשלה (ConnectTimeout)"})):
        t = datetime.fromisoformat(rows[-1]["t"]) + timedelta(minutes=5)
        rows.append({**base, "t": t.isoformat(), "radar": (t - timedelta(minutes=6)).isoformat(), "hold": "no_rain", "ims_cmp": {"ims": ims}, **({"radar_src": "ims"} if i == 2 else {})})
    path = os.path.join(config.STATE_DIR, "rows.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    m.rows(path)
    state = {"tg_log": log, "alerts": [{"t": log[-1]["t"], "stage": "early"}], "_frames_pub": None,
             "learn": load(os.path.join(DATA, "live_learning.json.gz"))["learning"],
             "sources": {"ims": {"ok": .98, "lag": 7.2, "role": "primary"}, "rainviewer": {"ok": 1.0, "lag": 4.1, "role": "backup"}, "used": "ims"}}
    # שלושה טלפונים באתר הציבורי ואחד מהמשפחה, על אותו גשם
    config.FAMILY_CSV_URL, config.FAMILY_CODES = "x", "fam7"
    presses = [(f"{config.PUBLIC_REPORT_CODE}.d1", 50), (f"{config.PUBLIC_REPORT_CODE}.d2", 44), ("fam7.d3", 42), (f"{config.PUBLIC_REPORT_CODE}.d4", 40)]
    done = family.poll(state, now, fetch=lambda _: "\n".join(f"{now - timedelta(minutes=m):%d/%m/%Y %H:%M:%S},{c}" for c, m in presses))
    if len(done) != 4:
        raise SystemExit(f"הלחיצות לא נקלטו: {done}")
    res = {"stage": "early", "src": "cells", "eta": [20, 40], "eta_mid": 30, "score": 7, "peak_dbz": 41.0, "front_km": 16.8,
           "motion_used": {"speed": 42.0, "vx": 40.0, "vy": 8.0}, "trend": "up", "forecast_agree": True, "boost": 1.1,
           "nowcast": {"p": 0.85, "eta": [20, 40], "dur": 45, "blocks": []}, "conf": {"level": "high", "why": []}}
    # גשם שמתקרב בשעתיים האחרונות, עם שתי בדיקות בלי מדידה באמצע
    for i in range(24):
        storage.append_history({"t": (now - timedelta(minutes=5 * (23 - i))).isoformat(timespec="seconds"), "nearest15_km": None if i in (9, 10) else round(63 - 2 * i, 1)})
    status = storage.write_status(res, {"nearest15_km": 17.0}, state, now - timedelta(minutes=8), now,
                                  {"radar": {"ok": True, "age_min": 8.0}, "forecast": {"ok": True, "prob": 60, "mm_3h": 1.2}, "ims": None}, True)
    docs = {"status": status, "memory": memory.public(state, now)}
    for k in ("season_seed", "memory_seed"):
        docs[k] = load(os.path.join(ROOT, "rainbot", "data", k + ".json"))
    m.state(docs, storage.backup(state, now), now)
    if not m.flush(60) or m.fails:
        raise SystemExit("המסד לא התמלא")
    print(json.dumps({"messages": len(sent) + 1, "types": sorted({mirror.type_of(x["text"]) for x in sent}), "last": log[-1]["t"],
                      "days": len({e["t"][:10] for e in log})}))


def send(m):
    """כמו בריצה אמיתית: telegram.py שולח, טלגרם מאשר, ורק אז המראה כותבת"""
    n = [5000]

    class Reply:
        status_code, text = 200, ""

        def __init__(self, r):
            self.r = r

        def json(self):
            return {"ok": True, "result": self.r}

    def post(url, **kw):
        n[0] += 1
        p = kw.get("json") or kw.get("data")
        return Reply({"message_id": n[0], "date": int(time.time()), ("caption" if "sendPhoto" in url else "text"): telegram.plain_text(p.get("caption") or p["text"])})

    telegram.requests.post = post
    m.store.token()
    mirror.context(radar=datetime.now(config.TZ).isoformat(timespec="seconds"), src="ims", seen=datetime.now(config.TZ), stage="early", eta=[20, 26])
    telegram.deliver(picture(1), "🌧️ <b>גשם בדרך לגבעת שמואל</b>\n\n⏱️ מגיע <b>בעוד ~22 דק'</b>")
    print(int(time.time() * 1000), flush=True)
    telegram.send_update(n[0], "🔄 <b>עדכון: הגשם צפוי בעוד ~15 דק'</b>")
    mirror.safe("flush")


def reports(path):
    from rainbot import feedback, main
    feedback.poll = family.poll = lambda *a, **kw: []
    state = load(path) if os.path.exists(path) else {}
    out = main.read_reports(state, datetime.now(config.TZ))
    main.save(state)
    mirror.safe("flush")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f)
    print(json.dumps([what for _, what in out or []]))


if __name__ == "__main__":
    M = mirror.start()
    if sys.argv[1:] == ["fill"]:
        fill(M, datetime.now(config.TZ))
    elif sys.argv[1:2] == ["reports"]:
        reports(sys.argv[2])
    else:
        send(M)
