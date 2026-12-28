"""5.3: מה שהבוט מפרסם לאתר הציבורי: public.json (רשימה סגורה) ותמונות המכ"ם. בלי רשת."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import numpy as np
from PIL import Image

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
from rainbot import config, ims_radar, main, radar_pics, storage, view  # noqa: E402
from rainbot.config import TZ  # noqa: E402
from rainbot.render import DBZ_COLORS  # noqa: E402

NOW = datetime(2026, 12, 28, 10, 0, tzinfo=TZ)
SECRET = "סודי"


def iso(m):
    return (NOW + timedelta(minutes=m)).isoformat(timespec="seconds")


def paths(x, at=""):
    """כל השדות בקובץ, כולל בתוך רשימות: now.eta.mid, trend[].t"""
    if isinstance(x, dict):
        return {p for k, v in x.items() for p in paths(v, f"{at}.{k}" if at else k) | ({f"{at}.{k}" if at else k})}
    if isinstance(x, list):
        return {p for v in x for p in paths(v, at + "[]")}
    return set()


class PublicFileTests(unittest.TestCase):
    ALLOWED = {"updated", "radar", "radar_src", "radar_down_since", "ims_down_since", "rain_ended_at", "nearest15_km",
               "front_km", "heading", "speed", "home_dbz", "intensity_trend", "chance", "report", "push",
               "now", "now.state", "now.since", "now.told_at", "now.upd", "now.cancelled_at", "now.eta", "now.eta.mid",
               "now.eta.lo", "now.eta.hi", "now.eta.close", "now.eta.conf", "now.eta.nearby",
               "nowcast", "nowcast.dur", "watch", "watch.eta", "watch.front_km", "trend", "trend[].t", "trend[].n15",
               "frames", "frames.bounds", "frames.list", "frames.list[].t", "frames.list[].file"}

    def publish(self, res, state, active):
        """מריץ את הפרסום האמיתי ומחזיר את public.json ואת המצב המלא. שום קובץ אחר לא נכתב לתיקיית הפרסום"""
        d = tempfile.mkdtemp()
        with mock.patch.object(config, "STATUS_DIR", d), \
                mock.patch.object(storage, "read_trend", return_value=[{"t": iso(-5), "n15": 17.0, "m10": 33.0}]):
            full = storage.write_status(res, {"nearest15_km": 17.0}, state, NOW - timedelta(minutes=8), NOW,
                                        {"radar": {"ok": True, "why": SECRET}}, active)
        self.assertEqual(os.listdir(d), ["public.json"])
        with open(os.path.join(d, "public.json"), encoding="utf-8") as f:
            return json.load(f), full

    def state(self):
        return {"tg_log": [{"t": iso(-10), "text": SECRET, "kind": "alert", "id": 7}],
                "alerts": [{"t": iso(-10), "stage": "early", "why": SECRET}],
                "sources": {"ims": {"ok": 1.0, "lag": 7.2, "role": SECRET}, "used": "ims"},
                "learn": {"events": [{"onset": iso(-600), "alert_lead": 7, "err_med": -2.0, "by": SECRET}],
                          "user": [{"t": iso(-600), "text": SECRET}]},
                "family": {"n": 3, "last": SECRET}, "season": {"note": SECRET}, "rain_ended_at": iso(-3),
                "_frames_pub": {"bounds": radar_pics.BOUNDS, "src": "ims", "list": [{"t": 1, "file": "radar_1.png", "why": SECRET}]}}

    def res(self):
        return {"stage": "early", "src": "cells", "eta": [20, 40], "eta_mid": 30, "score": 7, "peak_dbz": 41.0, "front_km": 16.8,
                "motion_used": {"speed": 42.0, "vx": 40.0, "vy": 8.0}, "trend": "up", "forecast_agree": True, "boost": 1.1,
                "nowcast": {"p": 0.85, "eta": [20, 40], "dur": 45, "blocks": []}, "conf": {"level": "high", "why": [SECRET]}}

    def test_report_button_code(self):
        """5.7: רק הקוד הגלוי של האתר. הסודות של המשפחה לא יוצאים"""
        out, _ = self.publish(None, self.state(), False)
        self.assertNotIn("report", out)                                      # אין גיליון לקרוא ממנו: אין כפתור
        with mock.patch.object(config, "FAMILY_CSV_URL", "https://example.invalid/" + SECRET), \
                mock.patch.object(config, "FAMILY_CODES", "fam" + SECRET + "7"):
            out, full = self.publish(None, self.state(), False)
            self.assertEqual(out["report"], config.PUBLIC_REPORT_CODE)
            self.assertNotIn(SECRET, json.dumps(out, ensure_ascii=False))
            with mock.patch.object(config, "PUBLIC_REPORT_CODE", ""):
                self.assertNotIn("report", self.publish(None, self.state(), False)[0])

    def test_alert_state_has_only_public_fields(self):
        out, full = self.publish(self.res(), self.state(), True)
        self.assertEqual(out["now"]["state"], "early")
        self.assertEqual(set(out["now"]["eta"]), {"mid", "lo", "hi", "close", "conf"})
        self.assertEqual((out["speed"], out["front_km"], out["nowcast"]), (42, 16.8, {"dur": 45}))
        self.assertEqual(out["frames"]["list"], [{"t": 1, "file": "radar_1.png"}])
        self.assertLessEqual(paths(out), self.ALLOWED)
        self.assertIn(SECRET, json.dumps(full, ensure_ascii=False))          # המצב המלא, לאתר האישי, כן מכיל אותם
        self.assertNotIn(SECRET, json.dumps(out, ensure_ascii=False))

    def test_quiet_watch_and_blind(self):
        out, _ = self.publish(None, self.state(), False)
        self.assertEqual(out["now"]["state"], "blind")
        self.assertIsNone(out["frames"])            # אין מכ"ם: לא מצביעים על תמונות מריצה קודמת
        for watch in (None, {"eta": [60, 85], "peak_dbz": 41, "front_km": 51.0}):
            res = dict(self.res(), stage=None, watch=watch)
            with mock.patch.object(storage, "watch_ok", return_value=True):
                out, _ = self.publish(res, self.state(), False)
            self.assertEqual(out["now"]["state"], "watch" if watch else "quiet")
            self.assertEqual(out["watch"], {"eta": [60, 85], "front_km": 51.0} if watch else None)
            self.assertLessEqual(paths(out), self.ALLOWED)
            self.assertNotIn(SECRET, json.dumps(out, ensure_ascii=False))

    def test_new_field_stays_private(self):
        out, full = self.publish(self.res(), self.state(), True)
        full["now"]["reason"] = full["new"] = SECRET
        self.assertNotIn(SECRET, json.dumps(view.public(full), ensure_ascii=False))


T8 = int(NOW.timestamp()) - 480


def service_png(size=940):
    """תמונה כמו של השירות: כל צבעי הסרגל בריבועים, על רקע שקוף, ועוד צבע שלא על הסרגל. קטנה = יבשה"""
    img = np.zeros((size, size, 4), np.uint8)
    rng = np.random.default_rng(3)
    for rgb in ims_radar.LUT_COLORS[::7] if size > 60 else ():
        y, x = rng.integers(0, size - 60, 2)
        img[y:y + 60, x:x + 60] = [*np.round(rgb).astype(int), 255]
    img[450:470, 465:485] = (120, 120, 120, 255)
    out = io.BytesIO()
    Image.fromarray(img, "RGBA").save(out, "PNG")
    return out.getvalue()


class RadarPictureTests(unittest.TestCase):
    def setUp(self):
        self.state, self.status = tempfile.mkdtemp(), tempfile.mkdtemp()
        for k, v in (("STATE_DIR", self.state), ("STATUS_DIR", self.status)):
            p = mock.patch.object(config, k, v)
            p.start()
            self.addCleanup(p.stop)

    def test_map_shows_what_the_bot_sees(self):
        """בכל נקודה ברשת של הבוט, הדרגה בתמונה הציבורית היא בדיוק הדרגה של מה שהבוט פענח שם"""
        png = service_png()
        pub = Image.open(io.BytesIO(radar_pics.recolor(png)))
        self.assertEqual(pub.size, (940, 940))
        py, px = ims_radar.grid_pixels(940, 940)
        seen = np.searchsorted([lo for lo, _ in DBZ_COLORS], ims_radar.decode_image(png), side="right")
        np.testing.assert_array_equal(np.asarray(pub)[py, px], seen)
        self.assertGreaterEqual(len(np.unique(seen)), 6)
        rgba = np.asarray(pub.convert("RGBA"))[py, px]
        self.assertTrue((rgba[seen == 0][:, 3] == 0).all())
        for k, (_, rgb) in enumerate(DBZ_COLORS, 1):
            if (seen == k).any():
                self.assertEqual(tuple(rgba[seen == k][0]), (*rgb, radar_pics.ALPHA))

    def test_bounds_hold_the_grid(self):
        (s, w), (n, e) = radar_pics.BOUNDS
        self.assertTrue(s < 29.5 < 33.4 < n and w < 34.2 < 35.9 < e)        # מאילת עד מטולה

    def test_names_are_measuring_times_and_old_ones_go(self):
        dry, t0 = service_png(40), int(NOW.timestamp())
        first = {t0 + 300 * k: dry for k in range(5)}
        radar_pics.update(first)
        self.assertEqual(first, {})
        self.assertEqual([x["t"] for x in radar_pics.publish(NOW)["list"]], [t0 + 300 * k for k in range(5)])
        radar_pics.update({t0 + 300 * 14: dry})
        got = radar_pics.publish(NOW + timedelta(minutes=75))
        times = [t0 + 300 * k for k in (2, 3, 4, 14)]
        self.assertEqual(got["list"], [{"t": t, "file": f"radar_{t}.png"} for t in times])
        self.assertEqual(sorted(os.listdir(self.status)), [f"radar_{t}.png" for t in times])

    def test_no_pictures(self):
        radar_pics.update({})
        self.assertIsNone(radar_pics.publish(NOW))

    def test_originals_are_kept_after_download(self):
        png, t = service_png(), int(NOW.timestamp())
        index = {"data": {"types": {"IMSRadar": [
            {"forecast_time": (NOW - timedelta(minutes=10 * k)).strftime("%Y-%m-%d %H:%M:%S"), "file_name": f"/x/{k}_0.png"}
            for k in range(4)]}}}
        reply = mock.Mock(content=png, json=lambda: index)
        with mock.patch.object(ims_radar, "http_get", return_value=reply), mock.patch.dict(ims_radar.ORIGINALS, clear=True):
            ims_radar.get_fields(None, ims_radar.FrameStore())
            self.assertEqual(sorted(ims_radar.ORIGINALS), [t - 600 * k for k in (3, 2, 1, 0)])
            self.assertEqual(ims_radar.ORIGINALS[t], png)

    def run_publish(self, src, originals=True):
        """main.publish כמו בריצה אמיתית, בלי רשת ובלי טלגרם. תמונת השירות נמדדה 8 דקות לפני הריצה"""
        state, seen = {}, {}
        res = {"stage": None, "diag": {"nearest_km": None}}
        d = {"time": NOW, "iso": iso(0), "age": 8.0, "fsum": None, "gauge": None}
        with mock.patch.dict(main.RADAR_INFO, {"src": src}, clear=True), \
                mock.patch.dict(ims_radar.ORIGINALS, {T8: service_png(40)} if originals else {}, clear=True), \
                mock.patch.object(main.alerts, "update_state"), mock.patch.object(main.storage, "append_history"), \
                mock.patch.object(main.season, "read_rows", return_value=[]), mock.patch.object(main.season, "update"), \
                mock.patch.object(main.memory, "safe", return_value=[]), mock.patch.object(main.storage, "save_state"), \
                mock.patch.object(main.alerts, "qualifies", return_value=False), mock.patch.object(main, "storm_weather", return_value=False), \
                mock.patch.object(main.storage, "write_status", side_effect=lambda r, s, st, *a, **k: seen.update(st)):
            main.publish(state, res, d, NOW, {"hold": None, "sent": False, "delivery": None}, {})
        return seen["_frames_pub"]

    def test_only_pictures_of_the_service(self):
        """כשהבוט עבר לגיבוי נשארות תמונות השירות האחרונות, עם שעת המדידה שלהן. תמונות של RainViewer לא יוצאות לציבור"""
        mine = [{"t": T8, "file": f"radar_{T8}.png"}]
        self.assertEqual(self.run_publish("ims")["list"], mine)
        self.assertEqual(self.run_publish("rainviewer", originals=False)["list"], mine)

    def test_old_pictures_go(self):
        radar_pics.update({T8: service_png(40)})
        self.assertIsNotNone(radar_pics.publish(NOW + timedelta(minutes=config.MAX_FRAME_AGE_MIN - 9)))
        self.assertEqual(os.listdir(self.status), [f"radar_{T8}.png"])
        self.assertIsNone(radar_pics.publish(NOW + timedelta(minutes=config.MAX_FRAME_AGE_MIN - 7)))
        self.assertEqual(os.listdir(self.status), [])

    def test_picture_failure_does_not_stop_the_run(self):
        with mock.patch.object(radar_pics, "recolor", side_effect=ValueError), mock.patch("builtins.print"):
            self.assertIsNone(self.run_publish("ims"))


class PublicLogTests(unittest.TestCase):
    """הלוג של GitHub פתוח לכל אחד"""

    def test_row_is_not_printed(self):
        row = {"v": "5.4", "t": iso(0), "radar": iso(-8), "stage": "early", "user": [["rain", SECRET]], "score": 7}
        for r, text in ((row, "5.4 10:00: נבדקה תמונת מכ\"ם מ-09:52"), ({"v": "5.4", "t": iso(0), "radar_err": SECRET}, "5.4 10:00: אין מכ\"ם")):
            with mock.patch("builtins.print") as out:
                main.log_row(r, False)
            self.assertEqual(out.call_args.args, (text,))
        with mock.patch("builtins.print") as out:
            main.log_row(row, True)                       # הרצה יבשה והרצה חוזרת: השורה המלאה
        self.assertEqual(json.loads(out.call_args.args[0]), row)

    def test_reports_are_not_printed(self):
        with mock.patch.object(main.feedback, "poll", return_value=[(SECRET, "onset")]), \
                mock.patch.object(main.family, "poll", return_value=[SECRET]), mock.patch.object(main.thresholds, "drop_rainy_negatives"), \
                mock.patch.object(main.wave, "reported"), mock.patch("builtins.print") as out:
            self.assertEqual(len(main.read_reports({}, NOW)), 2)
        out.assert_not_called()


class PublishScriptTests(unittest.TestCase):
    def test_public_file_and_pictures_reach_the_branch(self):
        d, remote = tempfile.mkdtemp(), tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        for name in ("status.json", "messages.json", "learning.json", "public.json", "radar_100.png", "radar_400.png", "note.txt"):
            with open(os.path.join(d, name), "w") as f:
                f.write("{}")
        env = {**os.environ, "STATUS_DIR": d, "GH_TOKEN": "x", "GITHUB_REPOSITORY": "o/r", "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": f"url.file://{remote}.insteadOf",
               "GIT_CONFIG_VALUE_0": "https://x-access-token:x@github.com/o/r.git"}
        run = subprocess.run(["bash", os.path.join(ROOT, "scripts", "publish_status.sh")], env=env, capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stdout), (0, ""), run.stderr)
        files = subprocess.run(["git", "--git-dir", remote, "ls-tree", "--name-only", "status"], capture_output=True, text=True, check=True)
        self.assertEqual(files.stdout.split(), ["public.json", "radar_100.png", "radar_400.png"])


class StartForecastTests(unittest.TestCase):
    """מנוע התחזית מופעל כל חצי שעה מתוך ריצות הבוט, כי ה-cron של GitHub מופעל רק פעם בכמה שעות"""

    def run_script(self, minutes_ago):
        d = tempfile.mkdtemp()
        last = (datetime.now(TZ) - timedelta(minutes=minutes_ago)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if minutes_ago else ""
        with open(os.path.join(d, "gh"), "w") as f:       # gh מדומה: עונה מתי הייתה ההפעלה הקודמת, ורושם הפעלות חדשות
            f.write(f'#!/bin/sh\ncase "$*" in *dispatches*) echo "$*" >> {d}/sent;; *) echo "{last or "2000-01-01T00:00:00Z"}";; esac\n')
        os.chmod(os.path.join(d, "gh"), 0o755)
        subprocess.run(["bash", os.path.join(ROOT, "scripts", "start_forecast.sh")], check=True, stdout=subprocess.DEVNULL,
                       env={**os.environ, "PATH": d + os.pathsep + os.environ["PATH"], "GITHUB_REPOSITORY": "o/r", "GH_TOKEN": "x"})
        try:
            with open(os.path.join(d, "sent")) as f:
                return f.read().strip()
        except FileNotFoundError:
            return None

    def test_every_half_hour(self):
        self.assertEqual(self.run_script(29), "api -X POST repos/o/r/actions/workflows/forecast.yml/dispatches -f ref=main")
        self.assertIsNone(self.run_script(26))
        self.assertIsNotNone(self.run_script(None))        # עוד לא רץ אף פעם


if __name__ == "__main__":
    unittest.main()
