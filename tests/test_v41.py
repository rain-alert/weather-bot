"""4.1: מראה של הטלגרם לאתר - ההודעות שנשלחו בפועל נשמרות במצב ומתפרסמות ב-messages.json. בלי רשת."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import config, feedback, storage, telegram  # noqa: E402
from rainbot.config import TZ  # noqa: E402


class Resp:
    def __init__(self, code=200, mid=7, text=""):
        self.status_code, self._mid, self.text = code, mid, text

    def json(self):
        return {"ok": True, "result": {"message_id": self._mid}}


class MirrorTests(unittest.TestCase):
    def setUp(self):
        telegram.LOG.clear()

    def test_sent_text_photo_update_logged(self):
        with mock.patch.object(telegram.requests, "post", return_value=Resp()):
            telegram.deliver(b"png", "<b>גשם בדרך</b>")
            telegram.send_update(7, "עדכון: בעוד 10 דק'")
        kinds = [(m["kind"], m.get("photo", False), m["text"]) for m in telegram.LOG]
        self.assertEqual(kinds, [("alert", True, "<b>גשם בדרך</b>"), ("update", False, "עדכון: בעוד 10 דק'")])

    def test_failed_send_not_logged(self):
        with mock.patch.object(telegram.requests, "post", return_value=Resp(500, text="err")):
            self.assertEqual(telegram.send_telegram("x"), "fail")
        self.assertEqual(telegram.LOG, [])

    def test_maybe_is_logged(self):
        import requests
        with mock.patch.object(telegram.requests, "post", side_effect=requests.exceptions.ReadTimeout()):
            self.assertEqual(telegram.send_telegram("אולי"), "maybe")
        self.assertEqual(len(telegram.LOG), 1)

    def test_bad_html_logs_once(self):
        calls = [Resp(400, text="can't parse entities"), Resp()]
        with mock.patch.object(telegram.requests, "post", side_effect=calls):
            self.assertEqual(telegram.send_telegram("<b>שבור"), "ok")
        self.assertEqual(len(telegram.LOG), 1)

    def test_feedback_reply_logged(self):
        with mock.patch.object(feedback.requests, "post", return_value=Resp()):
            feedback._send_reply("☔ נרשם")
        self.assertEqual(telegram.LOG[-1]["kind"], "reply")

    def test_log_capped(self):
        for i in range(telegram.LOG_MAX + 20):
            telegram.log_sent(str(i))
        self.assertEqual(len(telegram.LOG), telegram.LOG_MAX)
        self.assertEqual(telegram.LOG[-1]["text"], str(telegram.LOG_MAX + 19))

    def test_state_and_published_files(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(config, "STATE_FILE", os.path.join(d, "s.json")), \
                mock.patch.object(config, "STATE_DIR", d), mock.patch.object(config, "STATUS_DIR", d):
            state = {"tg_log": [{"t": "x", "kind": "alert", "text": "old"}]}
            telegram.log_sent("new")
            storage.save_state(state)
            self.assertEqual([m["text"] for m in state["tg_log"]], ["old", "new"])
            self.assertEqual(telegram.LOG, [])
            storage.save_state(state)     # שמירה שנייה לא משכפלת
            self.assertEqual(len(state["tg_log"]), 2)
            now = datetime(2026, 12, 7, 13, 0, tzinfo=TZ)
            st = storage.write_status(None, {}, state, None, now)
            self.assertEqual(st["messages"][-1]["text"], "new")
            self.assertEqual(st["messages_n"], 2)
            with open(os.path.join(d, "messages.json")) as f:
                self.assertEqual(len(json.load(f)["messages"]), 2)

    def test_state_keep_limit(self):
        state = {"tg_log": [{"t": "x", "kind": "alert", "text": str(i)} for i in range(storage.TG_KEEP)]}
        telegram.log_sent("last")
        storage.merge_tg_log(state)
        self.assertEqual(len(state["tg_log"]), storage.TG_KEEP)
        self.assertEqual(state["tg_log"][-1]["text"], "last")


if __name__ == "__main__":
    unittest.main()
