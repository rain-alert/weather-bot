"""בדיקות לכפתור "יורד גשם" של המשפחה (family.py): קודים, הגבלת לחיצות, מיזוג לחיצות לגשם אחד,
לחיצה בודדת כשהמכ"ם שקט, ושילוב עם הדיווחים שלך מטלגרם. בלי רשת"""
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import config, family, learn  # noqa: E402
from rainbot.config import TZ  # noqa: E402

T = datetime(2026, 12, 1, 18, 0, 0, tzinfo=TZ)


def csv_text(rows):
    lines = ["Timestamp,קוד,זמן"]
    for code, t in rows:
        lines.append(f"{t.strftime('%d/%m/%Y %H:%M:%S')},{code},{int(t.timestamp() * 1000)}")
    return "\n".join(lines)


def poll(state, now, rows, alerts=()):
    with mock.patch.object(config, "FAMILY_CSV_URL", "https://example.invalid/x.csv"), \
            mock.patch.object(config, "FAMILY_CODES", "אמא:aa11, אבא:bb22,cc33"):
        return family.poll(state, now, list(alerts), fetch=lambda url: csv_text(rows))


class ParseTests(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(family.parse_codes("אמא:AA11, bb22\ncc33"), {"aa11", "bb22", "cc33"})
        self.assertEqual(family.parse_codes(None), set())
        # הצורה שבסוד בפועל: קוד ואחריו שם בעברית, שורה לכל אחד, ושורה בלי שם
        self.assertEqual(family.parse_codes("ab1cd2 אמ\nef3gh4 אב\nij5kl6\n"), {"ab1cd2", "ef3gh4", "ij5kl6"})
        self.assertEqual(family.parse_codes("mom: ab1cd2, dad - ef3gh4"), {"ab1cd2", "ef3gh4"})

    def test_unknown_code_ignored(self):
        rows = family.parse_rows(csv_text([("zz99", T), ("aa11", T)]), {"aa11"}, T)
        self.assertEqual([r[1] for r in rows], ["aa11"])

    def test_sheet_time_without_client_time(self):
        text = "Timestamp,קוד\n01/12/2026 18:00:00,aa11"
        self.assertEqual(family.parse_rows(text, {"aa11"}, T)[0][2], T)

    def test_one_link_for_everyone_counts_each_phone(self):
        state = {}
        rows = [("aa11.x7k2", T), ("aa11.x7k2", T + timedelta(minutes=3)), ("aa11.m9q4", T + timedelta(minutes=4)),
                ("zz99.x7k2", T + timedelta(minutes=4))]
        self.assertEqual(poll(state, T + timedelta(minutes=5), rows), ["onset", "rate", "confirm"])

    def test_one_link_lone_tap_needs_another_phone(self):
        state = {"last_near": {"km": None, "t": T.isoformat()}, "learn": {"wet": False}}
        rows = [("aa11.x7k2", T), ("aa11.m9q4", T + timedelta(minutes=5))]
        self.assertEqual(poll(state, T + timedelta(minutes=6), rows), ["pending", "onset"])

    def test_quoted_gviz_csv_with_t_prefix(self):
        text = f'"Timestamp","קוד","זמן"\n"12/1/2026 18:00:00","ab1cd2","t{int(T.timestamp() * 1000)}"'
        self.assertEqual(family.parse_rows(text, {"ab1cd2"}, T)[0][1:], ("ab1cd2", T))

    def test_wrong_phone_clock_uses_sheet_time(self):
        text = f"Timestamp,קוד,זמן\n01/12/2026 18:00:00,aa11,{int((T + timedelta(hours=3)).timestamp() * 1000)}"
        self.assertEqual(family.parse_rows(text, {"aa11"}, T)[0][2], T)

    def test_off_when_no_secrets(self):
        with mock.patch.object(config, "FAMILY_CSV_URL", None):
            self.assertEqual(family.poll({}, T, fetch=lambda u: self.fail("fetched")), [])


class MergeTests(unittest.TestCase):
    def test_six_taps_are_one_rain(self):
        state = {}
        rows = [("aa11", T), ("bb22", T + timedelta(minutes=2)), ("cc33", T + timedelta(minutes=4))]
        done = poll(state, T + timedelta(minutes=5), rows)
        self.assertEqual(done, ["onset", "confirm", "confirm"])
        lr = state["learn"]
        self.assertEqual(len(lr["events"]), 1)
        self.assertEqual(lr["events"][0]["onset"], T.isoformat(timespec="minutes"))
        self.assertEqual(lr["events"][0]["by"], "family")
        self.assertEqual(lr["misses"], 1)
        # הריצה הבאה: אותן שורות + עוד שלוש לחיצות. לא נספרות פעמיים, ולא גשם חדש
        rows += [("aa11", T + timedelta(minutes=12)), ("bb22", T + timedelta(minutes=15)),
                 ("cc33", T + timedelta(minutes=18))]
        self.assertEqual(poll(state, T + timedelta(minutes=20), rows), ["confirm"] * 3)
        self.assertEqual(len(state["learn"]["events"]), 1)
        self.assertEqual(state["family"]["count"], 6)

    def test_rate_limit(self):
        state = {}
        done = poll(state, T + timedelta(minutes=5), [("aa11", T), ("aa11", T + timedelta(minutes=3))])
        self.assertEqual(done, ["onset", "rate"])

    def test_old_rows_skipped(self):
        state = {}
        self.assertEqual(poll(state, T + timedelta(hours=5), [("aa11", T)]), ["old"])
        self.assertNotIn("learn", state)

    def test_late_tap_mid_storm_is_not_new_rain(self):
        state = {}
        poll(state, T + timedelta(minutes=1), [("aa11", T)])
        state["learn"]["wet"] = True
        done = poll(state, T + timedelta(minutes=41), [("aa11", T), ("bb22", T + timedelta(minutes=40))])
        self.assertEqual(done, ["confirm"])
        self.assertEqual(len(state["learn"]["events"]), 1)

    def test_tap_after_long_dry_gap_is_new_rain(self):
        state = {}
        poll(state, T + timedelta(minutes=1), [("aa11", T)])
        lr = state["learn"]
        lr["wet"], lr["dry_since"] = False, (T + timedelta(minutes=10)).isoformat()
        done = poll(state, T + timedelta(minutes=51), [("aa11", T), ("bb22", T + timedelta(minutes=50))])
        self.assertEqual(done, ["onset"])
        self.assertEqual(len(state["learn"]["events"]), 2)


class TelegramMixTests(unittest.TestCase):
    def test_your_report_then_family_confirms(self):
        state = {}
        self.assertEqual(learn.user_report(state, "rain", T), "onset")
        self.assertEqual(poll(state, T + timedelta(minutes=6), [("aa11", T + timedelta(minutes=5))]), ["confirm"])
        self.assertEqual(len(state["learn"]["events"]), 1)
        self.assertEqual(state["learn"]["events"][0]["by"], "user")

    def test_family_first_then_your_report_is_same_rain(self):
        state = {}
        poll(state, T + timedelta(minutes=1), [("aa11", T)])
        self.assertEqual(learn.user_report(state, "rain", T + timedelta(minutes=5)), "continued")
        self.assertEqual(len(state["learn"]["events"]), 1)

    def test_your_later_report_in_same_run_wins_nothing_twice(self):
        # הדיווח שלך מטלגרם עובד קודם באותה ריצה, אבל הלחיצה של המשפחה הייתה לפניו: עדיין גשם אחד
        state = {}
        learn.user_report(state, "rain", T + timedelta(minutes=3))
        self.assertEqual(poll(state, T + timedelta(minutes=4), [("aa11", T)]), ["confirm"])
        self.assertEqual(len(state["learn"]["events"]), 1)

    def test_your_dry_after_family_rain_is_not_false_alarm(self):
        state = {}
        poll(state, T + timedelta(minutes=1), [("aa11", T)])
        alert = T - timedelta(minutes=20)
        self.assertEqual(learn.user_report(state, "dry", T + timedelta(minutes=30), [alert]), "paused")
        self.assertEqual(state["learn"].get("user_false", 0), 0)


class QuietRadarTests(unittest.TestCase):
    def quiet(self):
        return {"last_near": {"km": None, "t": T.isoformat()}, "learn": {"wet": False}}

    def test_lone_tap_waits(self):
        state = self.quiet()
        self.assertEqual(poll(state, T + timedelta(minutes=1), [("aa11", T)]), ["pending"])
        self.assertEqual(state["learn"]["events"], [])

    def test_second_person_confirms_lone_tap(self):
        state = self.quiet()
        poll(state, T + timedelta(minutes=1), [("aa11", T)])
        rows = [("aa11", T), ("bb22", T + timedelta(minutes=8))]
        self.assertEqual(poll(state, T + timedelta(minutes=9), rows), ["onset"])
        lr = state["learn"]
        self.assertEqual(len(lr["events"]), 1)
        self.assertEqual(lr["events"][0]["onset"], T.isoformat(timespec="minutes"))

    def test_same_person_twice_does_not_confirm(self):
        state = self.quiet()
        rows = [("aa11", T), ("aa11", T + timedelta(minutes=12))]
        self.assertEqual(poll(state, T + timedelta(minutes=13), rows), ["pending", "pending"])
        self.assertEqual(state["learn"]["events"], [])

    def test_unconfirmed_tap_expires(self):
        state = self.quiet()
        poll(state, T + timedelta(minutes=1), [("aa11", T)])
        self.assertEqual(poll(state, T + timedelta(minutes=30), [("aa11", T)]), ["pending_expired"])
        self.assertNotIn("pending", state["family"])

    def test_rain_nearby_counts_at_once(self):
        state = self.quiet()
        state["last_near"]["km"] = 6.0
        self.assertEqual(poll(state, T + timedelta(minutes=1), [("aa11", T)]), ["onset"])


class StatusTests(unittest.TestCase):
    def test_public_has_no_codes(self):
        state = {}
        poll(state, T + timedelta(minutes=1), [("aa11", T)])
        pub = family.public(state)
        self.assertEqual(pub, {"reports": 1, "last": T.isoformat(timespec="seconds")})
        self.assertNotIn("aa11", repr(state["learn"]["user"]))
        self.assertIsNone(family.public({}))


if __name__ == "__main__":
    unittest.main()
