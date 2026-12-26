"""5.0: מדי הגשם הקרובים מהקובץ הציבורי של השירות המטאורולוגי (בלי מפתח)"""
import unittest
from datetime import datetime
from unittest import mock

import requests

from rainbot import ims, main
from rainbot.config import TZ

NOW = datetime(2026, 12, 26, 20, 25, tzinfo=TZ)


def ob(name, t, rain):
    return f"<Observation><stn_name>{name}</stn_name><time_obs>2026-12-26T{t}:00</time_obs><Rain>{rain}</Rain></Observation>"


def xml(*obs):
    return ("<RealTimeData>" + "".join(obs) + "</RealTimeData>").encode()


class TestGauges(unittest.TestCase):
    def test_latest_and_hour(self):
        got = ims.parse_last_hour(xml(ob("BET DAGAN", "19:10", 5), ob("BET DAGAN", "20:10", 0.4), ob("BET DAGAN", "20:00", 0.2),
                                      ob("EILAT", "20:10", 9), ob("TEL AVIV COAST", "20:10", "")), NOW)
        self.assertEqual(got, {"בית דגן": {"t": "2026-12-26T20:10+02:00", "mm": 0.4, "mm_h": 0.6,
                                               "wet": {"19:10": 5.0, "20:00": 0.2, "20:10": 0.4}}})

    def test_stale_is_dropped(self):
        self.assertEqual(ims.parse_last_hour(xml(ob("BET DAGAN", "18:20", 1)), NOW), {})
        late = ims.parse_last_hour(xml(ob("BET DAGAN", "19:50", 0)), NOW)       # איחור רגיל של הקובץ
        self.assertEqual((late["בית דגן"]["mm"], late["בית דגן"]["wet"]), (0.0, {}))

    def test_failures_are_quiet(self):
        s = mock.Mock()
        s.get.side_effect = requests.ConnectTimeout()
        self.assertEqual(ims.fetch_last_hour(s, NOW), {})
        s.get.side_effect = None
        for body in (b"<html>", b"", xml(ob("BET DAGAN", "bad", 1))):
            s.get.return_value = mock.Mock(status_code=200, content=body)
            self.assertEqual(ims.fetch_last_hour(s, NOW), {})

    def test_shown_but_never_the_deciding_gauge(self):
        g = {"בית דגן": {"t": "x", "mm": 1.0, "mm_h": 1.0}}
        st = main.sources_status(True, 5, None, None, g)
        self.assertEqual(st["ims"], {"ok": True, "gauges": g})
        self.assertNotIn("mm_10min", st["ims"])
