"""התראות לטלפונים מהאתר הציבורי (5.8): מה נשלח ומתי, השתקות, ההצפנה מול התקן, ושום תקלה או רישום זבל לא נוגעים בבוט"""
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

from rainbot import config, private_store, push

T0 = datetime(2026, 12, 28, 20, 0, tzinfo=config.TZ)      # יום שני
APPLE, GOOGLE = "https://web.push.apple.com/QGk1-abcdefghij", "https://fcm.googleapis.com/fcm/send/abcdefghij:1"


def at(m):
    return T0 + timedelta(minutes=m)


def iso(m):
    return at(m).isoformat(timespec="seconds")


def view(state, told=None, mid=None, upd=None, **k):
    eta = k.pop("eta", {"mid": iso(mid), "lo": iso(mid), "hi": iso(mid), "close": False, "conf": "high"} if mid is not None else None)
    return {"state": state, "eta": eta, "told_at": None if told is None else iso(told), "upd": None if upd is None else iso(upd), "since": None, **k}


class Decide(unittest.TestCase):
    def play(self, *steps):
        """[(דקה, מצב, "יורד גשם" האחרון בטלגרם)] -> ההודעות שנשלחו"""
        memo, out = {}, []
        for m, v, *now in steps:
            memo, msg = push.decide(memo, v, .9, iso(now[0]) if now else None, at(m))
            memo = json.loads(json.dumps(memo))
            if msg:
                out.append((m, msg["kind"], msg["title"], msg["body"]))
        return out

    def test_rain_that_arrives(self):
        """התראה אחת, שינוי קטן לא נשלח, והגשם עצמו לא נשלח כי כבר ידעו"""
        got = self.play((0, view("quiet")), (5, view("early", 5, 30)), (10, view("early", 5, 30)), (15, view("early", 5, 38, 15)),
                        (30, view("imminent", 30, 36)), (37, view("now", 30, since=iso(35)), 37), (45, view("now", since=iso(35)), 45))
        self.assertEqual(got, [(5, "soon", "גשם בעוד כ-25 דקות", "בגבעת שמואל, בסביבות 20:30")])

    def test_big_change_and_cancel(self):
        got = self.play((0, view("early", 0, 30)), (10, view("early", 0, 55, 10)), (20, view("imminent", 0, 30, 20)),
                        (30, view("quiet", 0, upd=30, cancelled_at=iso(30))), (35, view("quiet", 0, upd=30, cancelled_at=iso(30))))
        self.assertEqual([x[:3] for x in got], [(0, "soon", "גשם בעוד כ-30 דקות"), (10, "update", "הגשם מתעכב"), (20, "update", "הגשם מקדים"), (30, "cancel", "הגשם כבר לא צפוי")])
        self.assertEqual(got[1][3], "עכשיו צפוי בעוד כ-45 דקות, בסביבות 20:55")

    def test_back_after_cancel(self):
        """אחרי ביטול: אותה התראה לא חוזרת מעצמה, אלא רק כשטלגרם אמר "שוב בדרך" או כשהגשם הגיע בכל זאת"""
        cancel = [(0, view("early", 0, 30)), (20, view("quiet", 0, upd=20, cancelled_at=iso(20)))]
        self.assertEqual([x[1] for x in self.play(*cancel, (25, view("early", 0, 40, 20)))], ["soon", "cancel"])
        self.assertEqual([x[1] for x in self.play(*cancel, (30, view("early", 0, 45, 30)))], ["soon", "cancel", "soon"])
        self.assertEqual([x[1] for x in self.play(*cancel, (40, view("now", since=iso(38)), 40))], ["soon", "cancel", "now"])

    def test_delayed_is_told_once(self):
        got = self.play((0, view("early", 0, 30)), (40, view("delayed", 0, upd=40)), (45, view("delayed", 0, upd=40)))
        self.assertEqual([x[1:3] for x in got], [("soon", "גשם בעוד כ-30 דקות"), ("cancel", "הגשם מתעכב")])

    def test_rain_without_warning(self):
        """בלי התראה לפניו "יורד גשם" נשלח, פעם אחת לכל גשם, ורק אחרי שטלגרם אמר אותו"""
        rain = view("now", since=iso(-5))
        self.assertEqual(self.play((0, rain), (5, rain, -300)), [])
        self.assertEqual([x[1:] for x in self.play((0, rain), (5, rain, 5), (10, rain, 5), (30, rain, 30))], [("now", "יורד גשם בגבעת שמואל", "התחיל בסביבות 19:55")])
        self.assertEqual(self.play((0, view("now"), 0)), [])                       # פריים בודד, עוד אין גל

    def test_only_what_telegram_said(self):
        self.assertEqual(self.play((0, view("early", None, 20)), (5, view("watch")), (10, view("blind")), (15, view("quiet"))), [])

    def test_radar_outage_keeps_the_alert(self):
        got = self.play((0, view("early", 0, 30)), (10, view("blind")), (20, view("early", 0, 32)), (33, view("now", since=iso(33)), 33))
        self.assertEqual(len(got), 1)

    def test_close_and_uncertain(self):
        got = self.play((0, view("imminent", 0, eta={"nearby": True})))
        self.assertEqual(got[0][2:], ("גשם קרוב לגבעת שמואל", "עלול להתחיל בכל רגע"))
        memo, msg = push.decide({}, view("early", 0, eta={"mid": iso(4), "conf": "low"}), .5, None, T0)
        self.assertEqual((msg["title"], msg["body"]), ("ייתכן גשם בעוד דקות ספורות", "בגבעת שמואל, בסביבות 20:04 (השעה עוד לא בטוחה)"))
        self.assertEqual(msg["ttl"], 600)

    def test_forgotten_alert_is_a_new_one(self):
        got = self.play((0, view("early", 0, 20)), (150, view("early", 150, 180)))
        self.assertEqual([x[1] for x in got], ["soon", "soon"])


class Mute(unittest.TestCase):
    def when(self, text):
        return datetime.fromisoformat(text).replace(tzinfo=config.TZ)

    def test_night(self):
        for t, quiet in (("22:59", False), ("23:00", True), ("03:00", True), ("06:59", True), ("07:00", False)):
            self.assertEqual(push.muted({"night": True}, self.when("2026-12-28T" + t)), quiet, t)
            self.assertFalse(push.muted({"night": False}, self.when("2026-12-28T" + t)))

    def test_work_hours(self):
        """אבא בעבודה: ראשון עד חמישי, 08:00 עד 17:00"""
        work = {"days": "01234", "from": 480, "to": 1020}
        for t, quiet in (("2026-12-27T08:00", True), ("2026-12-31T16:59", True), ("2026-12-31T17:00", False), ("2026-12-28T07:59", False), ("2027-01-01T10:00", False), ("2027-01-02T10:00", False)):
            self.assertEqual(push.muted(work, self.when(t)), quiet, t)
        self.assertFalse(push.muted({**work, "days": ""}, self.when("2026-12-28T10:00")))

    def test_window_over_midnight(self):
        shift = {"days": "4", "from": 22 * 60, "to": 6 * 60}            # משמרת לילה ביום חמישי
        for t, quiet in (("2026-12-31T21:59", False), ("2026-12-31T22:00", True), ("2027-01-01T05:59", True), ("2027-01-01T06:00", False), ("2026-12-31T05:00", False)):
            self.assertEqual(push.muted(shift, self.when(t)), quiet, t)
        self.assertTrue(push.muted({"days": "1", "from": 0, "to": 0}, self.when("2026-12-28T15:00")))

    def test_shabbat(self):
        """1.1.2027: השקיעה ב-16:46 וצאת השבת סביב 17:28. ובקיץ, בשעון קיץ: 25.6.2027, השקיעה ב-19:51"""
        for t, quiet in (("2027-01-01T15:50", False), ("2027-01-01T16:15", True), ("2027-01-02T10:00", True), ("2027-01-02T17:10", True), ("2027-01-02T17:45", False),
                         ("2027-06-25T18:50", False), ("2027-06-25T19:20", True), ("2027-06-26T20:10", True), ("2027-06-26T20:50", False), ("2026-12-28T12:00", False)):
            self.assertEqual(push.muted({"shabbat": True}, self.when(t)), quiet, t)

    def test_cancel_only_to_those_who_were_told(self):
        """ההתראה יצאה ב-06:50 בהשתקת לילה: הביטול של 07:10 לא נשלח למי שישן, ועדכון כן"""
        now, opened = self.when("2026-12-28T07:10"), self.when("2026-12-28T06:50").isoformat()
        self.assertFalse(push.wants({"night": True}, {"kind": "cancel", "opened": opened}, now))
        self.assertTrue(push.wants({"night": False}, {"kind": "cancel", "opened": opened}, now))
        self.assertTrue(push.wants({"night": True}, {"kind": "update", "opened": opened}, now))

    def test_junk_settings(self):
        for s in ({"days": 5, "from": "x", "to": None}, {"days": "9a", "from": 0, "to": 1439}, {"night": "yes"}, {}):
            self.assertFalse(push.muted(s, self.when("2026-12-28T03:00")), s)


class Crypto(unittest.TestCase):
    def test_rfc8291_example(self):
        """הדוגמה שבנספח A של RFC 8291, בית אחרי בית"""
        private = ec.derive_private_key(int.from_bytes(push.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        got = push.encrypt(b"When I grow up, I want to be a watermelon", "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                           "BTBZMqHH6r4Tts7J_aSIgg", push.unb64("DGv6ra1nlYgDCS1FRnbzlw"), private)
        self.assertEqual(push.b64(got), "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")

    def test_signature(self):
        key = push.new_key()
        head = push.sign(key, "https://web.push.apple.com", 1000)
        text, sig = re.fullmatch(r"vapid t=([\w-]+\.[\w-]+)\.([\w-]+), k=" + key["public"], head).groups()
        body, sig = json.loads(push.unb64(text.split(".")[1])), push.unb64(sig)
        self.assertEqual(body, {"aud": "https://web.push.apple.com", "exp": 1000 + 43200, "sub": push.SITE})
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(key["public"]))
        public.verify(utils.encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")), text.encode(), ec.ECDSA(hashes.SHA256()))


class Store:
    def __init__(self, subs=(), key=True):
        self.subs, self.key, self.writes = dict(subs), push.new_key() if key else None, []

    def get(self, path):
        return self.key

    def all(self, name, cap):
        return list(self.subs.items())

    def find(self, name, field, value):
        return [(i, s) for i, s in self.subs.items() if s.get(field) is value]

    write, drop, root = private_store.Store.write, private_store.Store.drop, "db"

    def commit(self, writes):
        self.writes += writes


class Http:
    def __init__(self, codes=()):
        self.codes, self.sent = dict(codes), []

    def mount(self, *a):
        pass

    def post(self, url, **kw):
        self.sent.append((url, kw))
        code = self.codes.get(url, 201)
        if isinstance(code, Exception):
            raise code
        return mock.Mock(status_code=code)


def phone(url, **k):
    return {"endpoint": url, "p256dh": push.new_key()["public"], "auth": push.b64(b"a" * 16), "night": False, "shabbat": False, "days": "", "from": 0, "to": 0, "new": False, **k}


class Send(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for p in (mock.patch.object(push.time, "sleep"), mock.patch("builtins.print")):
            self.addCleanup(p.stop)
            self.said = p.start()

    def make(self, subs, codes=(), **k):
        return push.Push(Store(subs, **k), os.path.join(self.dir.name, "push.json"), Http(codes))

    def go(self, p, v, now=T0):
        p.step({"now": v, "chance": .9}, None, now)
        p.flush()
        return [u for u, _ in p.http.sent]

    def test_goes_to_everyone_who_is_not_muted(self):
        p = self.make({"a": phone(APPLE), "b": phone(GOOGLE), "c": phone(APPLE + "2", days="1", **{"from": 1140, "to": 1260})})
        self.assertEqual(set(self.go(p, view("early", 0, 30))), {APPLE, GOOGLE})
        head = p.http.sent[0][1]
        self.assertEqual((head["headers"]["TTL"], head["headers"]["Urgency"], head["headers"]["Topic"], head["allow_redirects"]), ("1800", "high", "rain", False))
        self.assertEqual(len(self.go(push.Push(p.store, p.path, Http()), view("early", 0, 30), at(1))), 0)      # הריצה הבאה זוכרת

    def test_only_known_push_servers(self):
        """מי שכותב למסד כתובת אחרת לא גורם לבוט לפנות אליה"""
        for url in ("https://example.com/abcdefghijkl", "http://web.push.apple.com/abcdefghijkl", "https://169.254.169.254/latest/meta-data", "https://web.push.apple.com.evil.com/abcdefghijkl",
                    "https://web.push.apple.com@evil.com/abcdefghijkl", "https://evilpush.apple.com.x/abcdefghijkl", APPLE + "\n", None, 7):
            p = self.make({"x": phone(url), "y": phone(APPLE)})
            p.memo = {}
            self.assertEqual(self.go(p, view("early", 0, 30)), [APPLE], url)
            self.assertEqual(p.store.writes, [{"delete": "db/push/x"}])

    def test_gone_phones_are_removed_and_others_stay(self):
        p = self.make({"gone": phone(APPLE), "ok": phone(GOOGLE), "keys": phone(APPLE + "3", p256dh="B" * 87), "refused": phone(APPLE + "4"), "net": phone(APPLE + "5"), "empty": {}},
                      {APPLE: 410, APPLE + "4": 403, APPLE + "5": requests.ConnectionError(APPLE)})
        self.go(p, view("early", 0, 30))
        self.assertEqual({w["delete"] for w in p.store.writes}, {"db/push/gone", "db/push/keys", "db/push/empty"})
        self.assertNotIn("apple", str(self.said.call_args_list))              # הלוג פתוח לכולם: בלי כתובות

    def test_hello(self):
        p = self.make({"new": phone(APPLE, new=True), "old": phone(GOOGLE), "dead": phone(APPLE + "2", new=True), "later": phone(APPLE + "3", new=True)}, {APPLE + "2": 410, APPLE + "3": 503})
        p.warm()
        p.flush()
        self.assertNotIn(GOOGLE, [u for u, _ in p.http.sent])
        self.assertEqual([(w.get("delete") or w["update"]["name"]) for w in p.store.writes], ["db/push/new", "db/push/dead"])
        self.assertEqual(p.store.writes[0]["currentDocument"], {"exists": True})
        self.assertEqual([c.args[0] for c in self.said.call_args_list], [f"התראות לטלפונים: הודעת אישור לא נשלחה ({c})" for c in (410, 503)])

    def test_no_key_yet(self):
        p = self.make({"a": phone(APPLE)}, key=False)
        self.assertEqual(self.go(p, view("early", 0, 30)), [])
        self.assertIsNone(p.memo.get("pub"))

    def test_public_key_reaches_the_site(self):
        p = self.make({})
        p.warm()
        p.flush()
        with mock.patch.object(push, "ACTIVE", p):
            self.assertEqual(push.public_key(), p.store.key["public"])
        with open(p.path, encoding="utf-8") as f:
            self.assertNotIn(p.store.key["private"], f.read())
        self.go(p, view("early", 0, 30))
        self.assertEqual(p.memo["pub"], p.store.key["public"])

    def test_failure_never_reaches_the_bot(self):
        p = self.make({"a": phone(APPLE)})
        p.store.all = mock.Mock(side_effect=requests.ConnectionError(APPLE))
        self.go(p, view("early", 0, 30))
        self.assertNotIn("apple", str(self.said.call_args_list))
        with mock.patch.object(push, "ACTIVE", p):
            self.assertIsNone(push.safe("step", None, None, T0))
        with mock.patch.dict(os.environ, {"FIREBASE_KEY": ""}):
            push.start()
        self.assertIsNone(push.ACTIVE)
        self.assertIsNone(push.safe("step", {}, None, T0))
        self.assertIsNone(push.public_key())


if __name__ == "__main__":
    unittest.main()
