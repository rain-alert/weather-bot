"""המראה לאתר הפרטי (5.2): מה נכתב, ושום תקלה בה לא נוגעת בהתראות"""
import base64
import gzip
import json
import os
import re
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import requests

from rainbot import config, learn, messages, mirror, private_store, telegram


class FakeStore(private_store.Store):
    """מסד מדומה: שומר את הכתיבות, ולפי הצורך נכשל או מתעכב"""

    def __init__(self, fail=None, delay=0):
        super().__init__(project="p", emulator="x")
        self.done, self.fail, self.delay, self.docs = [], fail, delay, set()

    def commit(self, writes, timeout=None):
        time.sleep(self.delay)
        if self.fail:
            raise self.fail
        for w in writes:
            name = (w.get("update") or {}).get("name")
            if w.get("currentDocument") == {"exists": False} and name in self.docs:
                raise RuntimeError("Firestore 409: ALREADY_EXISTS")
            if name:
                self.docs.add(name)
        self.done.append(writes)

    def fields(self, path):
        for writes in self.done:
            for w in writes:
                if (w.get("update") or {}).get("name", "").endswith("/" + path):
                    return {k: private_store.decode(v) for k, v in w["update"]["fields"].items()}
        return None

    def get(self, path):
        return self.fields(path)


class Reply:
    status_code, text = 200, ""

    def __init__(self, result):
        self.result = result

    def json(self):
        return {"ok": True, "result": self.result}


def telegram_ok(url, **kw):
    """התשובה של טלגרם: מספר, זמן, והטקסט בלי התגיות"""
    p = kw.get("json") or kw.get("data")
    r = {"message_id": 71, "date": 1798300000}
    if "sendPhoto" in url:
        r.update(caption=telegram.plain_text(p.get("caption", "")), photo=[{"file_id": "a"}])
    else:
        r["text"] = telegram.plain_text(p["text"])
    return Reply(r)


class MirrorTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.addCleanup(setattr, mirror, "_mirror", None)
        self.addCleanup(telegram.LOG.clear)
        telegram.LOG.clear()

    def use(self, **kw):
        store = FakeStore(**kw)
        mirror._mirror = mirror.Mirror(store, os.path.join(self.dir.name, "mirror.json"))
        return store

    def send(self, call):
        with mock.patch.object(telegram.requests, "post", side_effect=telegram_ok):
            return call()

    def test_message_as_telegram_confirmed_it(self):
        store = self.use()
        seen = datetime.now(config.TZ)
        mirror.context(radar="2026-12-26T23:00:00+02:00", stage="early", eta=[20, 30], seen=seen, score=None)
        self.assertEqual(self.send(lambda: telegram.deliver(b"png", "🌧️ <b>גשם בדרך</b>\nעוד 22 דק'")), "ok")
        self.assertTrue(mirror.safe("flush"))
        d = store.fields("messages/71")
        self.assertEqual((d["type"], d["confirmed"], d["photo"], d["id"], d["stage"]), ("soon", "yes", True, 71, "early"))
        self.assertEqual(d["at"].timestamp(), 1798300000)
        self.assertIn("<b>גשם בדרך</b>", d["text"])
        self.assertNotIn("score", d)
        self.assertEqual(store.fields("photos/71")["data"], b"png")
        # הטקסט נכתב לפני התמונה, והשרת רושם את רגע הכתיבה
        self.assertEqual(store.done[0][0]["updateTransforms"], [{"fieldPath": "stored", "setToServerValue": "REQUEST_TIME"}])

    def test_export_brings_every_picture(self):
        """הייצוא לניתוח: התמונה של כל הודעה, ו-null כשהתמונה לא נשמרה"""
        from scripts import private_export
        store = self.use()
        self.send(lambda: telegram.deliver(b"png", "🌧️ <b>גשם בדרך</b>"))
        mirror.safe("flush")
        store.get = store.fields
        found = {"messages": [("71", {"photo": True}), ("72", {"photo": True}), ("73", {"photo": False})]}
        with mock.patch.object(private_export, "docs", side_effect=lambda _, name, *when: found.get(name, [])):
            out = json.loads(private_export.collect(store, None, None))
        self.assertEqual([m["doc"] for m in out["messages"]], ["71", "72", "73"])
        self.assertEqual(out["photos"], {"71": {"data": base64.b64encode(b"png").decode(), "mime": "image/png"}, "72": None})

    def test_update_keeps_the_reply(self):
        store = self.use()
        self.send(lambda: telegram.send_update(70, "🔄 <b>עדכון: הגשם צפוי בעוד ~10 דק'</b>"))
        mirror.safe("flush")
        d = store.fields("messages/71")
        self.assertEqual((d["type"], d["kind"], d["reply_to"]), ("update", "update", 70))

    def test_telegram_text_wins(self):
        """כשטלגרם קיבל טקסט אחר (גיבוי בלי תגיות), מוצג מה שהוא באמת הציג"""
        store = self.use()
        e = {"t": "2026-12-26T23:00:00+02:00", "text": "<b>שבור</b>", "id": 5}
        mirror.safe("push", e, {"message_id": 5, "date": 1798300000, "text": "a < b"})
        mirror.safe("flush")
        self.assertEqual(store.fields("messages/5")["text"], "a &lt; b")

    def test_no_answer_from_telegram_is_marked(self):
        store = self.use()
        with mock.patch.object(telegram.requests, "post", side_effect=requests.exceptions.ReadTimeout()):
            self.assertEqual(telegram.send_telegram("⚠️ <b>גשם בעוד דקות</b>"), "maybe")
        mirror.safe("flush")
        d = [w["update"]["fields"] for ws in store.done for w in ws][0]
        self.assertEqual(private_store.decode(d["confirmed"]), "no")

    def test_failure_never_reaches_the_alert(self):
        for fail in (requests.exceptions.ConnectTimeout(), RuntimeError("Firestore 500"), ValueError("x")):
            self.use(fail=fail)
            self.assertEqual(self.send(lambda: telegram.deliver(b"png", "☔ <b>יורד גשם</b>")), "ok")
            self.assertTrue(mirror.safe("flush"))

    def test_slow_database_does_not_delay_the_alert(self):
        self.use(delay=.5)
        t = time.monotonic()
        self.send(lambda: telegram.deliver(b"png", "☔ <b>יורד גשם</b>"))
        self.assertLess(time.monotonic() - t, .3)
        self.assertFalse(mirror._mirror.flush(.05))       # וגם הסיום לא מחכה יותר מהזמן שהוקצב

    def test_missed_messages_are_completed_once(self):
        log = [{"t": f"2026-12-17T10:0{i}:00+02:00", "kind": "alert", "text": "☔ יורד גשם"} for i in range(3)]
        self.use(fail=requests.exceptions.ConnectionError())
        mirror.safe("catch_up", log)
        mirror.safe("flush")
        store = self.use()
        self.assertEqual(mirror.safe("catch_up", log), 3)
        mirror.safe("flush")
        self.assertEqual(len(store.done), 3)
        self.assertEqual(store.fields("messages/t20261217100000")["confirmed"], "log")
        self.assertEqual(mirror.safe("catch_up", log), 0)
        # זיכרון שנמחק: הניסיון החוזר לא יוצר כפילות
        again = mirror.Mirror(store)
        again.catch_up(log)
        again.flush()
        self.assertEqual((len(store.done), len(again.memo["done"])), (3, 3))

    def test_rows_by_hour(self):
        store, path = self.use(), os.path.join(self.dir.name, "h.jsonl")
        rows = [{"t": f"2026-12-26T{h}:{m}:01+02:00"} for h, m in (("21", "50"), ("21", "55"), ("22", "00"))]
        with open(path, "w") as f:
            f.write("\n".join(map(json.dumps, rows)) + "\n")
        mirror.safe("rows", path)
        mirror.safe("flush")
        docs = {ws[0]["update"]["name"].split("/")[-1]: ws[1]["transform"]["fieldTransforms"][0]["appendMissingElements"]["values"] for ws in store.done}
        self.assertEqual({k: len(v) for k, v in docs.items()}, {"2026-12-26T21": 2, "2026-12-26T22": 1})
        mirror.safe("rows", path)
        mirror.safe("flush")
        self.assertEqual(len(store.done), 2)

    def test_state_and_backup_in_one_write(self):
        """המצב נקרא באתר כטקסט, והגיבוי חוזר בדיוק כמו שנשמר"""
        store, now, saved = self.use(), datetime(2026, 12, 28, 10, 0, tzinfo=config.TZ), {"learning": {"params": {"system": {"eta_scale": 1.1}}}, "mem": {"events": ["גל"] * 900}}
        self.assertIsNone(mirror.safe("restore"))
        mirror.safe("state", {"status": {"stage": "early"}, "memory": {"events": []}}, saved, now)
        mirror.safe("flush")
        self.assertEqual([len(w) for w in store.done], [3])
        self.assertEqual(store.fields("state/status"), {"json": '{"stage": "early"}', "at": now})
        self.assertLess(len(store.fields("state/backup")["gz"]), 500)
        self.assertEqual(mirror.safe("restore"), saved)
        store.done.clear()
        mirror.safe("state", {"status": {}, "memory": {}}, None, now)        # אין מה לגבות: הגיבוי הקיים לא נדרס
        mirror.safe("flush")
        self.assertIsNone(store.fields("state/backup"))

    def test_lost_cache_is_restored_from_the_private_backup(self):
        store, state = self.use(), {}
        store.get = lambda path: {"gz": gzip.compress(json.dumps({"learning": {"params": {"system": {"eta_scale": 1.1}}}}).encode())}
        self.assertTrue(learn.missing(state))
        self.assertTrue(learn.restore(state, mirror.safe("restore")))
        self.assertEqual(state["learn"]["params"]["system"]["eta_scale"], 1.1)
        store.get = mock.Mock(side_effect=OSError("network"))               # אין רשת: הבוט ממשיך בלי מה שנלמד
        with mock.patch("builtins.print"):
            self.assertFalse(learn.restore({}, mirror.safe("restore")))

    def test_radar_data_is_kept_for_two_weeks(self):
        store, t, path = self.use(), datetime(2026, 12, 28, 10, 5, tzinfo=config.TZ), os.path.join(self.dir.name, "a.npz")
        with mock.patch("builtins.print"):
            self.assertIsNone(mirror.safe("frames", "alert", t, path))        # הקובץ לא נשמר: הריצה ממשיכה
        with open(path, "wb") as f:
            f.write(b"npz")
        for k in (0, 1, 14 * 288):
            mirror.safe("frames", f"alert_{k}", t + timedelta(minutes=5 * k), path)
        mirror.safe("flush")
        names = [w[0]["update"]["name"].split("/")[-1] for w in store.done]
        self.assertEqual((names[0] == names[2], names[0] == names[1]), (True, False))      # אחרי שבועיים אותה משבצת נדרסת
        self.assertEqual(store.fields("frames/" + names[1]), {"name": "alert_1", "at": t + timedelta(minutes=5), "data": b"npz"})

    def test_off_without_the_key(self):
        self.assertIsNone(mirror.start({}))
        self.assertIsNone(mirror.start({"FIREBASE_KEY": "not json"}))
        self.assertIsNone(mirror.safe("push", {}))
        self.assertEqual(self.send(lambda: telegram.send_telegram("☔ גשם")), "ok")

    def test_types(self):
        for text, kind, want in (("☔ <b>יורד גשם בגבעת שמואל</b>", "alert", "now"), ("🌧️ <b>עכשיו מטפטף, וגשם חזק יותר בדרך</b>", "alert", "now"),
                                 ("⚠️ <b>גשם בעוד דקות ספורות (~5 דק')</b>", "alert", "soon"), ("🌧️ <b>גשם בדרך לגבעת שמואל</b>", "alert", "soon"),
                                 ("⛈️ <b>הגשם מתחזק: גשם חזק עכשיו</b>", "alert", "strong"), ("❎ <b>עדכון: הגשם כבר לא צפוי להגיע</b>", "update", "cancel"),
                                 ("🔄 <b>עדכון: הגשם בדרך אלינו</b>", "update", "update"), ("🌤️ <b>הגשם בגבעת שמואל נגמר</b>", "alert", "end"),
                                 ("🌦️ <b>צפוי גשם בשעות הקרובות</b>", "alert", "early"), ("☔ נרשם", "reply", "reply"), ("📡 המכ\"ם לא זמין", "alert", "system")):
            self.assertEqual(mirror.type_of(text, kind), want, text)

    def test_every_rain_title_has_a_type(self):
        """28.12: "ייתכן גשם בגבעת שמואל" נרשם באתר כהודעת מערכת, כי הכותרת הזו לא הייתה ברשימה"""
        with open(messages.__file__, encoding="utf-8") as f:
            titles = re.findall(r'"((?:⛈️|🌧️|☔|⚡|🌦️|⚠️|🔭|⏳|❎|🔄|🌤️) <b>[^"\n]+)', f.read())
        self.assertGreater(len(titles), 18)
        self.assertEqual([t for t in titles if "{what}" not in t and mirror.type_of(t) == "system"], [])
        for title, want in (("🌦️ <b>ייתכן גשם בגבעת שמואל</b>", "soon"), ("🌦️ <b>ייתכן שתא גשם יגיע לגבעת שמואל</b>", "soon"),
                            ("☔ <b>תא גשם נוצר עכשיו מעל גבעת שמואל</b>", "now"), ("⚡ <b>תא גשם נוצר ממש ליד גבעת שמואל</b>", "soon"),
                            ("⛈️ <b>ייתכן גשם חזק יותר בקרוב בגבעת שמואל</b>", "strong")):
            self.assertEqual(mirror.type_of(title), want, title)

    def test_values_round_trip(self):
        v = {"a": 1, "b": 2.5, "c": True, "d": None, "e": [1, "ש"], "f": {"g": b"\x00\xff"}, "h": datetime(2026, 12, 26, tzinfo=config.TZ)}
        self.assertEqual({k: private_store.decode(private_store.encode(x)) for k, x in v.items()}, v)


if __name__ == "__main__":
    unittest.main()
