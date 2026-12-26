"""5.0: הנתונים נשארים יציבים כשהאתר של השירות המטאורולוגי לא עונה"""
import io
import json
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

import numpy as np
import requests
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rainbot import alerts, ims_radar, main, messages, radar, sources  # noqa: E402
from rainbot.config import TZ  # noqa: E402

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=TZ)


def image():
    im = np.zeros((94, 94, 4), np.uint8)
    im[30:60, 20:50] = (0x01, 0xd3, 0x1c, 255)
    b = io.BytesIO()
    Image.fromarray(im).save(b, "PNG")
    return b.getvalue()


PNG = image()


class Site(requests.Session):
    """האתר של השירות: פריים כל 5 דקות, מתפרסם 7 דקות אחרי המדידה. down = לא עונה"""

    def __init__(self):
        super().__init__()
        self.now, self.down, self.images, self.fail_images = T0, False, 0, False

    def get(self, url, **_k):
        if self.down or (self.fail_images and url.endswith(".png")):
            raise requests.ConnectTimeout()
        r = mock.Mock(status_code=200, content=PNG)
        if url.endswith(".png"):
            self.images += 1
            return r
        last = self.now - timedelta(minutes=7)
        last -= timedelta(minutes=last.minute % 5)
        items = [{"file_name": f"/x/{(last - timedelta(minutes=5 * k)):%Y%m%d%H%M}_0.png",
                  "forecast_time": f"{last - timedelta(minutes=5 * k):%Y-%m-%d %H:%M:00}"} for k in range(12)]
        r.json.return_value = {"data": {"types": {"IMSRadar": items}}}
        return r


class StableData(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for p in (mock.patch.object(ims_radar.config, "STATE_DIR", self.dir.name),
                  mock.patch.object(radar.time, "sleep"),
                  mock.patch.object(main, "RADAR_PRIMARY", "ims"),
                  mock.patch.object(main, "get_rainviewer", side_effect=self.rainviewer)):
            p.start()
            self.addCleanup(p.stop)
        self.site = Site()

    @staticmethod
    def rainviewer(_s, now):
        return [np.zeros(radar.XX.shape, np.float32)] * 4, [{"time": int(now.timestamp()) - 300}] * 4, None

    def check(self, minute, down=False):
        self.site.now, self.site.down = T0 + timedelta(minutes=minute), down
        return main.get_radar(self.site, self.site.now)

    def test_only_new_frames_are_downloaded(self):
        self.check(0)
        self.assertEqual(self.site.images, 4)
        self.check(1)
        self.assertEqual(self.site.images, 4)          # אותו פריים: שום הורדה
        for m in range(5, 65, 5):
            self.check(m)
        n = self.site.images
        self.check(65)
        self.assertEqual(self.site.images, n + 1)      # אחרי שהמאגר מלא: תמונה אחת לכל פריים חדש

    def test_stored_fields_are_identical(self):
        a, fa, _ = self.check(0)
        b, fb, _ = self.check(1, down=True)
        self.assertEqual([f["time"] for f in fa], [f["time"] for f in fb])
        for x, y in zip(a, b):
            np.testing.assert_array_equal(x, y)

    def test_ten_percent_failures_never_switch_to_backup(self):
        """השער של שלב 1: 10% מהבדיקות נכשלות, ואין מעבר לגיבוי ואין פריים שחוזר אחורה"""
        rng, last, failed = random.Random(5), 0, 0
        for m in range(0, 24 * 60, 5):
            down = m > 0 and rng.random() < 0.10 and not self.site.down
            failed += down
            _f, frames, err = self.check(m, down)
            self.assertIsNone(err)
            self.assertEqual(main.RADAR_INFO["src"], "ims", m)
            self.assertEqual(bool(main.RADAR_INFO["cmp"]["ims"].get("stored")), down)
            self.assertGreaterEqual(frames[-1]["time"], last)
            last = frames[-1]["time"]
        self.assertGreater(failed, 15)

    def test_long_outage_uses_backup(self):
        self.check(0)
        self.check(5, down=True)
        self.assertEqual(main.RADAR_INFO["src"], "ims")
        self.check(20, down=True)
        self.assertEqual(main.RADAR_INFO["src"], "rainviewer")

    def test_image_failure_keeps_previous_frames(self):
        _, frames, _ = self.check(0)
        self.site.fail_images = True
        _, again, err = self.check(5)
        self.assertIsNone(err)
        self.assertEqual(again[-1]["time"], frames[-1]["time"])

    def test_broken_store_is_ignored(self):
        with open(os.path.join(self.dir.name, "ims_frames.npz"), "wb") as f:
            f.write(b"PK broken")
        self.assertIsNone(self.check(0)[2])
        self.assertEqual(self.site.images, 4)

    def test_dry_run_does_not_write(self):
        main.get_radar(self.site, self.site.now, keep=False)
        self.assertEqual(os.listdir(self.dir.name), [])

    def test_stored_frame_keeps_its_age(self):
        self.check(0)
        self.check(5, down=True)
        self.assertGreaterEqual(main.RADAR_INFO["cmp"]["ims"]["age"], 12)
        self.assertTrue(sources.ims_fresh(main.RADAR_INFO["cmp"]))
        json.dumps(main.RADAR_INFO["cmp"])


class Notices(unittest.TestCase):
    def test_primary_down_once_after_an_hour_and_up(self):
        st, got = {}, []
        for m in range(0, 121, 5):
            k = alerts.primary_health(st, False, T0 + timedelta(minutes=m))
            if k:
                got.append((m, k))
                st["ims_down_notified"] = True
        self.assertEqual(got, [(60, "down")])
        self.assertEqual(alerts.primary_health(st, True, T0 + timedelta(minutes=125)), "up")
        self.assertIn("הגיבוי", messages.primary_down_message(T0))

    def test_single_failures_are_silent(self):
        st = {}
        for m in range(0, 600, 5):
            self.assertIsNone(alerts.primary_health(st, m % 25 != 0, T0 + timedelta(minutes=m)))

    def test_run_gap(self):
        st = {}
        self.assertFalse(alerts.run_gap(st, None, T0))
        self.assertFalse(alerts.run_gap(st, T0 - timedelta(minutes=11), T0))
        self.assertTrue(alerts.run_gap(st, T0 - timedelta(minutes=20), T0))
        st["run_gap_sent"] = T0.isoformat()
        self.assertFalse(alerts.run_gap(st, T0 + timedelta(minutes=30), T0 + timedelta(minutes=60)))


if __name__ == "__main__":
    unittest.main()
