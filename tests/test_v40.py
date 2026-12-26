"""4.0: מקורות (RainViewer גיבוי בלבד), זמן אמת לפי גיל המכ"ם, ביטחון בזמן, שכבות לאתר, ו-PR 28 (3.6.1). בלי רשת.

כולל מקרי קצה של נתונים חסרים, ישנים וסותרים: מכ"ם השירות נופל / ישן / סותר את RainViewer."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, config, confidence, messages, sources, storage, timing  # noqa: E402
from rainbot.config import TZ, VERSION  # noqa: E402
from rainbot.render import overlay_bounds, overlay_png  # noqa: E402
from rainbot.radar import XX  # noqa: E402

EAST = {"vx": 50.0, "vy": 0.0, "speed": 50.0, "consistent": True, "quality": 0.8}
RT = datetime(2026, 12, 6, 20, 40, tzinfo=TZ)


def res(stage="early", mid=40, score=3, **kw):
    r = {"stage": stage, "src": "system",
         "eta": (0, 0) if stage == "now" else ((mid - 10, mid + 10) if mid is not None else None),
         "eta_mid": 0 if stage == "now" else mid, "front_km": 6.0, "peak_dbz": 30.0, "score": score,
         "min_score": 3, "checks": {}, "motion": EAST, "motion_used": EAST, "trend": "steady",
         "forecast_agree": None, "watch": None,
         "nowcast": {"p": 1.0, "eta": (mid - 5, mid + 5), "eta_mid": mid, "dur": 30} if mid else None,
         "cell": None, "diag": {"max_dbz_4km": 0.0, "max_dbz_10km": 45.0}}
    r.update(kw)
    return r


def diag(age, at, ft=1796600000, err=None):
    return {"err": err} if err else {"age": age, "at": at, "pk": 30.0 if at else 0.0, "near": 1.4 if at else 7.6, "ft": ft}


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertRegex(VERSION, r"^\d+\.\d+(\.\d+)?-beta$")


class SourceRoleTests(unittest.TestCase):
    """RainViewer גיבוי בלבד"""

    def test_ims_primary_when_fresh(self):
        cmp = {"ims": diag(9, False), "rainviewer": diag(1, True)}
        self.assertEqual(sources.choose(["ims", "rainviewer"], cmp), "ims")

    def test_rainviewer_when_ims_stale(self):
        cmp = {"ims": diag(26, False), "rainviewer": diag(1, False)}
        self.assertEqual(sources.choose(["ims", "rainviewer"], cmp), "rainviewer")

    def test_rainviewer_when_ims_down(self):
        cmp = {"ims": diag(None, False, err="HTTP 503"), "rainviewer": diag(1, False)}
        self.assertEqual(sources.choose(["rainviewer"], cmp), "rainviewer")

    def test_stale_ims_kept_if_backup_older(self):
        cmp = {"ims": diag(26, False), "rainviewer": diag(40, False)}
        self.assertEqual(sources.choose(["ims", "rainviewer"], cmp), "ims")

    def test_nothing(self):
        self.assertIsNone(sources.choose([], {}))

    def test_dec6_2040_rainviewer_cannot_force_now(self):
        """6.12 20:35-20:45: RainViewer "מעל הבית" שני פריימים ברצף, מכ"ם השירות עדכני ויבש עד 4 ק"מ"""
        st = {"rv_wet": [1796600000 - 300]}
        cmp = {"ims": diag(7.2, False), "rainviewer": diag(2.2, True)}
        r = alerts.apply_sources(res("imminent", mid=10), None, None, RT, cmp, st)
        self.assertEqual(r["stage"], "imminent")
        self.assertTrue(r.get("rv_rejected"))

    def test_rainviewer_backup_still_works_when_ims_stale(self):
        cmp = {"ims": diag(25, False), "rainviewer": diag(2, True)}
        r = alerts.apply_sources(res(None, mid=None, eta=None, score=0), None, None, RT, cmp, {})
        self.assertEqual(r["stage"], "now")
        self.assertEqual(r["boost"], "radar_rainviewer")

    def test_contradiction_ims_wet_wins(self):
        cmp = {"ims": diag(8, True), "rainviewer": diag(1, False)}
        r = alerts.apply_sources(res(None, mid=None, eta=None, score=0), None, None, RT, cmp, {})
        self.assertEqual(r["stage"], "now")

    def test_track_stats(self):
        st = {}
        for _ in range(3):
            sources.track(st, {"ims": diag(7, True), "rainviewer": diag(1, False)}, "ims")
        sources.track(st, {"ims": diag(None, False, err="x"), "rainviewer": diag(1, False)}, "rainviewer")
        s = st["sources"]
        self.assertLess(s["ims"]["ok"], 1.0)
        self.assertAlmostEqual(s["ims"]["lag"], 7.0)
        self.assertLess(s["rainviewer"]["agree"], 1.0)
        self.assertEqual(s["used"], "rainviewer")
        pub = sources.public(st)
        self.assertEqual(pub["rainviewer"]["role"], "backup")
        self.assertEqual(pub["ims"]["role"], "primary")


class AgeAwareTests(unittest.TestCase):
    """השלב לפי הזמן שנשאר מעכשיו"""

    def test_early_becomes_imminent_with_old_frame(self):
        r = timing.apply_age(res("early", mid=28), 10)
        self.assertEqual(r["stage"], "imminent")
        self.assertEqual(r["stage_frame"], "early")
        self.assertEqual(r["eta_now"], 18)

    def test_fresh_frame_unchanged(self):
        r = timing.apply_age(res("early", mid=28), 2)
        self.assertEqual(r["stage"], "early")
        self.assertNotIn("stage_frame", r)

    def test_now_untouched(self):
        r = timing.apply_age(res("now"), 12)
        self.assertEqual(r["stage"], "now")

    def test_nearby_untouched(self):
        r = timing.apply_age(res("early", mid=30, nearby=True), 12)
        self.assertEqual(r["stage"], "early")

    def test_watch_promoted_to_early_inside_45_from_now(self):
        w = {"eta": (40, 60), "eta_mid": 50, "score": 3, "checks": {"motion": True, "size": True, "persist": True},
             "peak_dbz": 35.0, "front_km": 40.0, "cluster_km2": 400.0}
        r = timing.apply_age(res(None, mid=None, eta=None, score=0, watch=w), 9)
        self.assertEqual(r["stage"], "early")
        self.assertEqual(r["score"], 3)
        self.assertEqual(r["stage_frame"], "watch")

    def test_watch_not_promoted_when_still_far(self):
        w = {"eta": (50, 80), "eta_mid": 65, "score": 3, "checks": {}, "peak_dbz": 35.0, "front_km": 50.0,
             "cluster_km2": 400.0}
        r = timing.apply_age(res(None, mid=None, eta=None, score=0, watch=w), 9)
        self.assertIsNone(r["stage"])

    def test_absurd_age_ignored(self):
        r = timing.apply_age(res("early", mid=30), 300)
        self.assertEqual(r["stage"], "early")


class ConfidenceTests(unittest.TestCase):
    def test_high(self):
        self.assertEqual(confidence.assess(res("early", mid=30), 7, "ims")["level"], "high")

    def test_old_frame_and_backup(self):
        c = confidence.assess(res("early", mid=30), 20, "rainviewer")
        self.assertEqual(c["level"], "low")
        self.assertEqual(set(c["why"]), {"age", "backup"})

    def test_disagreement(self):
        r = res("early", mid=30, eta=(5, 15), eta_disc=(5, 15), nowcast={"p": 0.9, "eta": (40, 50), "eta_mid": 45})
        self.assertIn("disagree", confidence.assess(r, 5, "ims")["why"])

    def test_no_confidence_for_now_or_nearby(self):
        self.assertIsNone(confidence.assess(res("now"), 5))
        self.assertIsNone(confidence.assess(res("early", nearby=True), 5))

    def test_message_shows_confidence_and_age(self):
        r = res("imminent", mid=15)
        r["conf"] = {"level": "medium", "why": ["far"]}
        msg = messages.build_message(r, RT, RT + timedelta(minutes=8))
        self.assertIn("ביטחון בזמן: בינוני", msg)
        self.assertIn("(לפני 8 דק')", msg)


class SiteTests(unittest.TestCase):
    def test_overlay_png_and_bounds(self):
        raw = np.zeros(XX.shape, np.float32)
        raw[10:20, 10:20] = 40
        png = overlay_png(raw)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        (s, w), (n, e) = overlay_bounds()
        self.assertLess(s, 32.078)
        self.assertGreater(n, 32.078)
        self.assertLess(w, 34.847)
        self.assertGreater(e, 34.847)

    def test_status_v4_fields(self):
        d = tempfile.mkdtemp()
        with mock.patch.object(config, "STATUS_DIR", d), mock.patch.object(storage, "read_trend", return_value=[]):
            r = res("imminent", mid=20)
            r["conf"] = {"level": "high", "why": []}
            st = {"sources": {"ims": {"ok": 1.0, "lag": 7.2, "role": "primary"}, "used": "ims"},
                  "learn": {"events": [{"onset": "2026-12-06T16:40+02:00", "alert_lead": 7, "err_med": -2.0}]}}
            st["_frames_pub"] = storage.write_overlays([np.zeros(XX.shape, np.float32)] * 4, [1, 2, 3, 4])
            now = RT + timedelta(minutes=8)
            out = storage.write_status(r, {}, st, RT, now, {}, True)
            self.assertEqual(out["conf"], "high")
            self.assertEqual(out["age_min"], 8.0)
            self.assertEqual(out["arrival"]["mid"], (now + timedelta(minutes=12)).isoformat(timespec="minutes"))
            self.assertEqual(out["radar_src"], "ims")
            self.assertEqual(out["accuracy"]["events"][0]["lead"], 7)
            self.assertEqual(len(out["frames"]["list"]), 4)
            self.assertTrue(os.path.exists(os.path.join(d, "radar_3.png")))
            json.loads(open(os.path.join(d, "status.json")).read())


class HeavySoonTests(unittest.TestCase):
    """PR 28 (3.6.1) בתוך 4.0: "גשם חזק מתקרב" באמצע גשם רציף, גם בהשתקה"""

    def state(self):
        t = RT - timedelta(minutes=50)
        return {"last_alert": t.isoformat(), "last_stage": "now", "last_now_alert": t.isoformat(),
                "last_rain_seen": RT.isoformat(), "last_now_seen": (RT - timedelta(minutes=12)).isoformat(),
                "last_now_radar": (RT - timedelta(minutes=10)).isoformat(timespec="seconds"),
                "intensified": True, "last_alert_peak": 47.6, "last_house_dbz": 0.0,
                "last_house_radar": (RT - timedelta(minutes=5)).isoformat(timespec="seconds")}

    def test_dec6_2051_imminent_new_wave_without_rainviewer(self):
        # בלי ה"יורד גשם" של RainViewer, הפריים של 20:35 (בבית 0, גשם 5 ק"מ, 41 dBZ) מגיע ל-new_wave
        go, why = alerts.send_decision(self.state(), "imminent", RT + timedelta(minutes=7),
                                       RT.isoformat(timespec="seconds"), 41.0, 0.0,
                                       near={"d10": 41.0, "up": 5.1, "p": 1.0})
        self.assertTrue(go)
        self.assertIn(why, ("new_wave", "heavy_soon"))


if __name__ == "__main__":
    unittest.main()


class SameFrameAgeTests(unittest.TestCase):
    """4.0.1: 7.12 06:07 מוקדמת, 06:10 מיידית על אותו פריים (06:00) רק בגלל הגיל - לא שולחים פעמיים"""

    def test_no_escalation_on_same_frame(self):
        now = datetime(2026, 12, 7, 6, 10, tzinfo=TZ)
        st = {"last_alert": (now - timedelta(minutes=3)).isoformat(), "last_stage": "early",
              "last_alert_radar": "2026-12-07T06:00:00+02:00", "last_rain_seen": (now - timedelta(minutes=3)).isoformat()}
        ok, why = alerts.send_decision(st, "imminent", now, radar_iso="2026-12-07T06:00:00+02:00")
        self.assertFalse(ok)
        self.assertEqual(why, "same_frame")

    def test_escalation_on_next_frame(self):
        now = datetime(2026, 12, 7, 6, 13, tzinfo=TZ)
        st = {"last_alert": (now - timedelta(minutes=6)).isoformat(), "last_stage": "early",
              "last_alert_radar": "2026-12-07T06:00:00+02:00", "last_rain_seen": (now - timedelta(minutes=1)).isoformat()}
        ok, why = alerts.send_decision(st, "imminent", now, radar_iso="2026-12-07T06:05:00+02:00")
        self.assertTrue(ok)
        self.assertEqual(why, "escalation")


class ZigzagTests(unittest.TestCase):
    """4.0.2: 7.12 10:27 התראה (~11:07), 10:48 ביטול, 11:07 שוב בדרך, 11:15 מיידית על פריים ישן, 11:21 ביטול"""

    def _live(self, arr):
        return {"mkind": "approach", "arr": arr.isoformat(timespec="seconds")}

    def test_no_cancel_before_said_time_with_rain_near(self):
        from rainbot import live
        now = datetime(2026, 12, 7, 10, 48, tzinfo=TZ)
        res = {"stage": None, "diag": {"nearest_km": 15.8}}
        self.assertTrue(live._early_cancel_hold(self._live(now + timedelta(minutes=19)), res, now))

    def test_cancel_allowed_after_said_time(self):
        from rainbot import live
        now = datetime(2026, 12, 7, 9, 27, tzinfo=TZ)
        res = {"stage": None, "diag": {"nearest_km": 18.6}}
        self.assertFalse(live._early_cancel_hold(self._live(now - timedelta(minutes=10)), res, now))

    def test_cancel_allowed_when_rain_far(self):
        from rainbot import live
        now = datetime(2026, 12, 7, 0, 0, tzinfo=TZ)
        res = {"stage": None, "diag": {"nearest_km": 34.4}}
        self.assertFalse(live._early_cancel_hold(self._live(now + timedelta(minutes=36)), res, now))

    def test_age_only_escalation_on_seen_frame(self):
        st = {"last_radar": "2026-12-07T11:05:00+02:00"}
        self.assertTrue(alerts.age_only_repeat({"stage_frame": "early"}, st, "2026-12-07T11:05:00+02:00"))
        self.assertFalse(alerts.age_only_repeat({"stage_frame": "early"}, st, "2026-12-07T11:10:00+02:00"))
        self.assertFalse(alerts.age_only_repeat({}, st, "2026-12-07T11:05:00+02:00"))


class OldFrameTests(unittest.TestCase):
    """4.1.1: 7.12 13:32 המכ"ם החזיר 13:15 אחרי 13:20"""

    def test_same_source_older_frame_skipped(self):
        from rainbot import main
        st = {"last_radar": "2026-12-07T13:20:00+02:00", "last_radar_src": "ims"}
        self.assertTrue(main.older_frame(st, datetime(2026, 12, 7, 13, 15, tzinfo=TZ), "ims"))
        self.assertFalse(main.older_frame(st, datetime(2026, 12, 7, 13, 25, tzinfo=TZ), "ims"))
        self.assertFalse(main.older_frame(st, datetime(2026, 12, 7, 13, 20, tzinfo=TZ), "ims"))

    def test_source_switch_back_allowed(self):
        from rainbot import main
        st = {"last_radar": "2026-12-07T14:10:00+02:00", "last_radar_src": "rainviewer"}
        self.assertFalse(main.older_frame(st, datetime(2026, 12, 7, 14, 5, tzinfo=TZ), "ims"))
        self.assertFalse(main.older_frame({}, datetime(2026, 12, 7, 14, 5, tzinfo=TZ), "ims"))


class ToldTests(unittest.TestCase):
    """4.1.1: האתר מציג בדיוק את מה שנאמר בטלגרם (7.12 14:27: '~9 דק', בין 14:31 ל-14:41')"""

    def test_said_matches_message_and_survives_flicker(self):
        from rainbot import live
        now = datetime(2026, 12, 7, 14, 27, 11, tzinfo=TZ)
        res = {"stage": "imminent", "eta": (13, 20), "eta_mid": 16, "src": "cell", "conf": {"level": "high", "why": []}, "score": 3, "peak_dbz": 24.0,
               "diag": {}, "nowcast": None}
        st = {"live": {"t": now.isoformat(), "stage": "imminent", "mkind": "approach", "cancelled": False,
                       "arr": (now + timedelta(minutes=9)).isoformat(), "until": (now + timedelta(minutes=30)).isoformat()}}
        live._remember_said(st["live"], res, now, "2026-12-07T14:20:00+02:00")
        msg = messages.build_message(res, datetime(2026, 12, 7, 14, 20, tzinfo=TZ), now)
        said = st["live"]["said"]
        self.assertIn(f"בין {said['lo'][11:16]} ל-{said['hi'][11:16]}", msg)
        t = live.told(st, now + timedelta(minutes=6))
        self.assertEqual(t["lo"], said["lo"])
        self.assertFalse(t["cancelled"])
        self.assertIn("live", st)

    def test_cancelled_is_reported(self):
        from rainbot import live
        now = datetime(2026, 12, 7, 13, 37, tzinfo=TZ)
        st = {"live": {"t": (now - timedelta(minutes=42)).isoformat(), "stage": "early", "mkind": "approach",
                       "cancelled": True, "cancelled_at": now.isoformat(), "arr": (now - timedelta(minutes=7)).isoformat(),
                       "until": (now + timedelta(minutes=20)).isoformat()}}
        t = live.told(st, now)
        self.assertTrue(t["cancelled"])
        self.assertEqual(t["cancelled_at"], now.isoformat())
