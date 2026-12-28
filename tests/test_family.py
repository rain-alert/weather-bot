"""בדיקות לכפתור "יורד גשם" של המשפחה (family.py): קודים, הגבלת לחיצות, מיזוג לחיצות לגשם אחד,
לחיצה בודדת כשהמכ"ם שקט, ושילוב עם הדיווחים שלך מטלגרם. 5.7: הכפתור באתר הציבורי, ודיווחי זבל. בלי רשת"""
import contextlib
import copy
import io
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import config, family, learn, learn_state, main  # noqa: E402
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
        self.assertEqual(poll(state, T + timedelta(hours=5), [("aa11", T)]), [])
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


class PublicSiteTests(unittest.TestCase):
    """5.7: הכפתור באתר הציבורי. אותם כללים כמו המשפחה, קוד נפרד שאפשר לכבות"""
    WEB = config.PUBLIC_REPORT_CODE

    def quiet(self):
        return {"last_near": {"km": None, "t": T.isoformat()}, "learn": {"wet": False}}

    def test_counts_exactly_like_family(self):
        a, b = {}, {}
        for state, code in ((a, "aa11"), (b, self.WEB)):
            rows = [(f"{code}.x7k2", T), (f"{code}.m9q4", T + timedelta(minutes=4))]
            self.assertEqual(poll(state, T + timedelta(minutes=5), rows, [T - timedelta(minutes=30)]), ["onset", "confirm"])
        self.assertTrue(all(u.pop("pub") for u in b["learn"]["user"]))       # ההבדל היחיד בלמידה: הסימון
        self.assertEqual(a["learn"], b["learn"])
        self.assertEqual(b["learn"]["events"][0]["by"], "family")

    def test_family_reports_are_not_marked(self):
        state = {}
        poll(state, T + timedelta(minutes=5), [("aa11.x7k2", T), (f"{self.WEB}.m9q4", T + timedelta(minutes=4))])
        self.assertEqual([u.get("pub") for u in state["learn"]["user"]], [None, True])

    def test_one_press_in_15_minutes(self):
        m = lambda n: T + timedelta(minutes=n)
        rows = [(f"{self.WEB}.x7k2", m(0)), (f"{self.WEB}.x7k2", m(12)), (f"{self.WEB}.x7k2", m(15)), ("aa11.m9q4", m(1)), ("aa11.m9q4", m(12))]
        self.assertEqual(poll({}, m(16), rows), ["onset", "confirm", "rate", "confirm", "confirm"])

    def test_off(self):
        state = {}
        with mock.patch.object(config, "PUBLIC_REPORT_CODE", ""):
            self.assertEqual(poll(state, T + timedelta(minutes=5), [(f"{self.WEB}.x7k2", T), ("aa11.m9q4", T)]), ["onset"])
            self.assertEqual(len(state["learn"]["user"]), 1)
            with mock.patch.object(config, "FAMILY_CSV_URL", "https://example.invalid/x"):
                self.assertIsNone(family.button())

    def test_button_needs_somewhere_to_read_from(self):
        with mock.patch.object(config, "FAMILY_CSV_URL", None):
            self.assertIsNone(family.button())
        with mock.patch.object(config, "FAMILY_CSV_URL", "https://example.invalid/x"):
            self.assertEqual(family.button(), self.WEB)

    def test_works_without_family_codes(self):
        with mock.patch.object(config, "FAMILY_CSV_URL", "https://example.invalid/x"), mock.patch.object(config, "FAMILY_CODES", None):
            done = family.poll({}, T, fetch=lambda url: csv_text([(f"{self.WEB}.x7k2", T), ("aa11.m9q4", T)]))
        self.assertEqual(done, ["onset"])

    def test_same_phone_on_both_pages_does_not_confirm_itself(self):
        state = self.quiet()
        rows = [("aa11.x7k2", T), (f"{self.WEB}.x7k2", T + timedelta(minutes=16))]
        self.assertEqual(poll(state, T + timedelta(minutes=17), rows), ["pending", "pending"])
        self.assertEqual(state["learn"]["events"], [])

    def test_site_and_family_confirm_each_other(self):
        for a, b, marks in (("aa11", self.WEB, [None, True]), (self.WEB, "aa11", [True, None])):
            state = self.quiet()
            rows = [(f"{a}.x7k2", T), (f"{b}.m9q4", T + timedelta(minutes=5))]
            self.assertEqual(poll(state, T + timedelta(minutes=6), rows), ["pending", "onset"])
            self.assertEqual([u.get("pub") for u in state["learn"]["user"]], marks)

    def test_hundreds_of_presses_do_not_push_out_your_reports(self):
        state = {}
        for i in range(20):                      # 20 דיווחים שלך, על 20 גשמים שונים ביומיים האחרונים
            learn.user_report(state, "rain", T - timedelta(hours=2 * (20 - i)))
        rows = [("aa11.fam1", T)] + [(f"{self.WEB}.d{i:03d}", T + timedelta(seconds=20 * i + 5)) for i in range(250)]
        done = poll(state, T + timedelta(minutes=100), rows)
        self.assertEqual((done[0], set(done[1:])), ("onset", {"confirm"}))
        users = state["learn"]["user"]
        self.assertEqual(len(users), config.REPORTS_KEEP)
        self.assertEqual(sum(1 for u in users if not u.get("src")), 20)
        self.assertEqual(sum(1 for u in users if u.get("src") and not u.get("pub")), 1)
        self.assertEqual([u["t"] for u in users], sorted(u["t"] for u in users))
        self.assertEqual(users[-1]["t"], rows[-1][1].isoformat(timespec="seconds"))      # והאחרונות נשארו
        self.assertEqual(len(state["learn"]["events"]), 21)

    def test_shown_as_one_line_per_rain(self):
        state = {}
        web = [(f"{self.WEB}.d{i}", T + timedelta(minutes=i)) for i in (1, 7, 19, 38)] + [(f"{self.WEB}.e1", T + timedelta(minutes=80))]
        poll(state, T + timedelta(minutes=2), [("aa11.fam1", T)] + web[:1])
        state["learn"]["wet"] = True
        poll(state, T + timedelta(minutes=81), web[1:])
        at = lambda m: (T + timedelta(minutes=m)).isoformat(timespec="seconds")
        self.assertEqual(learn.light(state)["user"], [
            {"t": at(0), "kind": "rain", "src": "family"},
            {"t": at(1), "kind": "rain", "src": "family", "pub": True, "n": 4, "last": at(38)},
            {"t": at(80), "kind": "rain", "src": "family", "pub": True, "n": 1, "last": at(80)}])

    def test_run_row_says_each_result_once(self):
        with mock.patch.object(main.family, "poll", return_value=["onset"] + ["confirm"] * 40), \
                mock.patch.object(main.feedback, "poll", return_value=[]), mock.patch.object(main.mirror, "safe", return_value=None):
            self.assertEqual(main.read_reports({"learn": {}}, T), [("family", "onset"), ("family", "confirm")])


class OpenFormTests(unittest.TestCase):
    """5.7: כל אחד יכול לשלוח לטופס. שום שורה לא עוצרת את הבוט, ולא מסתירה את הדיווחים האמיתיים"""

    def test_junk_rows_do_not_stop_the_bot(self):
        good = f"01/12/2026 18:00:00,aa11,t{int(T.timestamp() * 1000)}"
        for junk in ("t" + "9" * 30, "9" * 18, "\u00b2" * 13, "\u0661" * 13, "x" * 5000, "web1." + "x" * 5000, "", ",,,,", '"a\nb"', "=1+1"):
            text = f"Timestamp,קוד,זמן\n01/12/2026 17:59:00,aa11,{junk}\n01/12/2026 17:59:30,{junk},{junk}\n{good}"
            got = family.parse_rows(text, {"aa11", "web1"}, T)
            self.assertEqual(got[-1][1:], ("aa11", T), junk[:20])
            self.assertLessEqual(max(len(k) for k, _, _ in got), 80)

    def test_a_fault_changes_nothing_and_says_no_content(self):
        state = {"learn": {"user": [{"t": T.isoformat(), "kind": "rain"}]}, "family": {"count": 7}, "wave": {"x": 1}}
        before = copy.deepcopy(state)
        out = io.StringIO()
        with mock.patch.object(family, "report", side_effect=ValueError("aa11.x7k2")), contextlib.redirect_stdout(out):
            self.assertEqual(poll(state, T + timedelta(minutes=1), [("aa11.x7k2", T)]), [])
        self.assertEqual(state, before)
        self.assertIn("ValueError", out.getvalue())
        self.assertNotIn("aa11", out.getvalue())

    def test_long_sheet_is_not_read_again_every_run(self):
        # 500 שורות ישנות בגיליון. עד 5.6 הן דחקו את הלחיצות החדשות מ-seen, וכל לחיצה נקראה שוב ושוב
        old = [("aa11.x7k2", T - timedelta(days=2, minutes=i)) for i in range(500)]
        state = {}
        rows = old + [("aa11.x7k2", T), ("bb22.m9q4", T + timedelta(minutes=2))]
        self.assertEqual(poll(state, T + timedelta(minutes=3), rows), ["onset", "confirm"])
        for m in (4, 9, 14):
            self.assertEqual(poll(state, T + timedelta(minutes=m), rows), [])
        self.assertEqual(state["family"]["count"], 2)
        self.assertEqual(len(state["family"]["seen"]), 2)

    def test_newest_first_is_read_in_order(self):
        rows = [("bb22", T + timedelta(minutes=4)), ("aa11", T)]
        state = {}
        self.assertEqual(poll(state, T + timedelta(minutes=5), rows), ["onset", "confirm"])
        self.assertEqual(state["learn"]["events"][0]["onset"], T.isoformat(timespec="minutes"))

    def test_sheet_without_a_header_line(self):
        text = "\n".join(csv_text([("aa11", T)]).split("\n")[1:])
        self.assertEqual(len(family.parse_rows(text, {"aa11"}, T)), 1)

    def test_phones_are_forgotten_after_two_hours(self):
        state = {}
        poll(state, T, [("web1.d1", T)])
        poll(state, T + timedelta(hours=3), [("web1.d2", T + timedelta(hours=3))])
        self.assertEqual(list(state["family"]["last"]), ["d2"])

    def test_asks_google_for_the_last_rows_only(self):
        url = "https://docs.google.com/spreadsheets/d/abc/gviz/tq?tqx=out:csv"
        self.assertEqual(family.newest_url(url), url + "&tq=select%20%2A%20order%20by%20A%20desc%20limit%20300")
        for other in ("https://docs.google.com/spreadsheets/d/e/abc/pub?output=csv", url + "&tq=select%20A"):
            self.assertEqual(family.newest_url(other), other)

    def test_falls_back_to_the_whole_sheet(self):
        url, asked = "https://docs.google.com/spreadsheets/d/abc/gviz/tq?tqx=out:csv", []

        def get(u, timeout):
            asked.append(u)
            ok = u == url
            return mock.Mock(status_code=200, text="a,b" if ok else '{"status":"error"}')
        with mock.patch.object(family.requests, "get", get), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(family.fetch_csv(url), "a,b")
            self.assertEqual(asked, [family.newest_url(url), url])
            asked.clear()
            with mock.patch.object(family.requests, "get", side_effect=family.requests.ConnectionError):
                self.assertIsNone(family.fetch_csv(url))


class KeepTests(unittest.TestCase):
    def test_only_old_site_confirmations_go_first(self):
        u = lambda i, **k: {"t": (T + timedelta(minutes=i)).isoformat(), "kind": "rain", **k}
        mine = [u(i) for i in range(60)]
        web = [u(100 + i, src="family", pub=True, same_as="x") for i in range(60)]
        self.assertEqual(learn_state.newest(mine + web), mine + web[-40:])
        self.assertEqual(learn_state.newest(mine[:30] + web), mine[:30] + web)
        many = [u(i) for i in range(130)]
        self.assertEqual(learn_state.newest(many), many[-100:])      # בלי האתר הציבורי: כמו תמיד


if __name__ == "__main__":
    unittest.main()
