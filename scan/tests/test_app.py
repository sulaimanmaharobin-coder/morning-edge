"""Run: python -m unittest discover -s scan/tests  (the rendering tests need node)"""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import build_app  # noqa: E402

BREAKOUTS = {"made_ms": 1, "bar_day": 20000, "breakouts": []}
WATCH = {"names": {"TER": {"level": 100.0}}}


def feed(**override):
    """jev() on a feed directory; override maps a file stem (with _) to raw text, or None to leave it out."""
    files = {f"{s}-{k}": json.dumps(v) for s in ("prebreak", "growth")
             for k, v in (("breakouts", BREAKOUTS), ("watch", WATCH))}
    files.update({k.replace("_", "-"): v for k, v in override.items()})
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
        os.mkdir(os.path.join(d, "state"))
        for name, raw in files.items():
            if raw is not None:
                with open(os.path.join(d, "state", name + ".json"), "w", encoding="utf-8") as f:
                    f.write(raw)
        return build_app.jev(d)


def render(**data):
    base = dict(built="2026-11-25 08:00", work_url=None, errors={}, edition=None, pullback=None, setups=None,
                breakouts=None, jev=None)
    out = subprocess.run(["node", os.path.join(HERE, "render_app.js")], input=json.dumps({**base, **data}),
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


class JevFeed(unittest.TestCase):
    def test_readable_feed_with_no_breakouts_is_empty(self):
        self.assertEqual(feed()["prebreak"]["breakouts"], [])
        self.assertEqual([w["ticker"] for w in feed()["prebreak"]["watch"]], ["TER"])

    def test_corrupt_breakouts_are_unavailable_and_other_sleeve_survives(self):
        j = feed(prebreak_breakouts="{bad")
        self.assertIsNone(j["prebreak"]["breakouts"])
        self.assertEqual(j["growth"]["breakouts"], [])

    def test_missing_or_wrong_shape_is_unavailable(self):
        for raw in (None, "[]", "{}", '{"breakouts": [{}]}'):
            with self.subTest(raw=raw):
                self.assertIsNone(feed(growth_breakouts=raw)["growth"]["breakouts"])

    def test_corrupt_watch_list_is_unavailable(self):
        self.assertIsNone(feed(growth_watch="{bad")["growth"]["watch"])


@unittest.skipUnless(shutil.which("node"), "needs node")
class Rendering(unittest.TestCase):
    def test_empty_feed_says_no_breakouts(self):
        self.assertEqual(render(jev=feed())["stocks"].count("No breakouts."), 2)

    def test_corrupt_breakouts_show_unavailable(self):
        page = render(jev=feed(prebreak_breakouts="{bad"))
        self.assertEqual(page["stocks"].count("No breakouts."), 1)
        self.assertIn("Breakouts unavailable.", page["stocks"])
        self.assertIn("jev-trader breakouts unavailable.", page["today"])

    def test_corrupt_watch_list_shows_unavailable(self):
        self.assertIn("Watch list unavailable.", render(jev=feed(growth_watch="{bad"))["stocks"])

    def test_feed_that_failed_to_build_is_not_called_unconnected(self):
        page = render(errors={"jev": "KeyError"})
        self.assertNotIn("Not connected", page["stocks"])
        self.assertIn("jev is unavailable", page["stocks"])
        self.assertIn("jev-trader breakouts unavailable.", page["today"])

    def test_crypto_table_shows_rsi_to_one_decimal(self):
        row = dict(coin="ETH", bias="neutral", entry=None, stop=None, target=None, rr=None, rsi=44.6,
                   structure="HH+HL", strict=False, missing="x")
        self.assertIn("<td>44.6</td>", render(setups=dict(rows=[row], failed=[]))["crypto"])

    def test_today_lists_last_close_breakouts_by_distance_over_level(self):
        j = feed()
        j["growth"]["bar_day"] = "2026-11-24"
        j["growth"]["breakouts"] = [dict(ticker="AAA", close=101.0, level=100.0, vol_ratio=1, rev_yoy=None, day="2026-11-24"),
                                    dict(ticker="BBB", close=105.0, level=100.0, vol_ratio=1, rev_yoy=None, day="2026-11-24"),
                                    dict(ticker="OLD", close=150.0, level=100.0, vol_ratio=1, rev_yoy=None, day="2026-10-01")]
        today = render(jev=j)["today"]
        self.assertIn("2 breakouts, 24 Nov close", today)
        self.assertLess(today.index("BBB"), today.index("AAA"))
        self.assertNotIn("OLD", today)

    def test_today_prints_stop_high_and_level_not_only_in_hover_text(self):
        row = dict(sym="AMGN", close=470.33, stop_pct=2.0, to_hi=3.9, d20=-0.3, rsi=50.5, e50=460.96, stop_atr=1.0)
        jev = feed(growth_breakouts=json.dumps({**BREAKOUTS, "breakouts": [
            {"ticker": "TER", "day": 20000, "close": 103.0, "level": 100.0}]}))
        page = render(pullback=dict(total=1, noise=0, scanned="2026-11-25 07:30", rows=[row], all=[], notes=[]), jev=jev)
        shown = re.sub(r"<[^>]*>", " ", page["today"])  # tags gone, so title="..." text is gone too
        self.assertIn("stop 2.0% below", shown)
        self.assertIn("high 3.9% above", shown)
        self.assertIn("level 100.00", shown)

    def test_page_reserves_scroll_space_for_the_tab_bar(self):
        with open(os.path.join(os.path.dirname(HERE), "app_template.html"), encoding="utf-8") as f:
            self.assertIn("scroll-padding-bottom:calc(60px + env(safe-area-inset-bottom))", f.read())

    def test_unconnected_jev_is_not_called_unavailable(self):
        self.assertIn("jev-trader is not connected.", render()["today"])

    def test_paper_shows_story_note_and_escapes_text(self):
        ed = dict(date="2026-11-25", file="2026-11-25.html", lead=dict(url="https://x.test/a", title="Lead <b>"),
                  dek="Dek", byline="Src \u00b7 Tue 24 Nov 2026 \u00b7 Read the original \u2197", why="Why",
                  story=["First para", "Second para"], note="Reddit was down.", editions=["2026-11-25", "2026-11-23"],
                  briefs=[dict(url="javascript:alert(1)", title="B1", src="S", body="Body", why="W")], reads=[])
        paper = render(edition=ed)["paper"]
        self.assertIn("Lead &lt;b&gt;", paper)
        self.assertIn("Full story", paper)
        self.assertIn("Reddit was down.", paper)
        self.assertNotIn("javascript:", paper)
        self.assertNotIn("Read the original", paper)
        self.assertIn('2026-11-23.html', paper)

    def test_no_setup_and_no_fresh_cross_summary(self):
        row = dict(coin="BTC", bias="neutral", entry=None, stop=None, target=None, rr=None, rsi=24.6,
                   structure="HH+HL", strict=False, missing="4H HH+HL against daily trend")
        today = render(setups=dict(rows=[row], failed=[]), breakouts=dict(rows=[], skipped=[]))["today"]
        self.assertIn("No setup in 1 coin. No fresh EMA cross.", today)

    def test_feed_numbers_that_are_not_numbers_never_become_markup(self):
        bad = '"><img src=x>'
        row = dict(sym="JNJ", kind="stock", close=1.0, d20=bad, rsi=bad, e50=bad, stop_pct=bad, stop_atr=bad, to_hi=bad,
                   pre_breakout=True)
        pb = dict(scanned="x", notes=[], total=1, noise=0, buy_zone=1, rows=[row], all=[row])
        bo = dict(rows=[dict(coin="BTC", label="FRESH-CROSS", gap=bad, cross_days=bad, vs_sma200=bad, d7=bad,
                             range14=bad, vol_k=bad, thin=False)], skipped=[])
        page = render(pullback=pb, breakouts=bo)
        for tab in ("today", "stocks", "crypto"):
            self.assertNotIn("<img", page[tab])

    def test_a_failed_list_that_is_not_a_list_never_becomes_markup(self):
        page = render(setups=dict(rows=[], failed={"length": "<img src=x>"}))
        for tab in ("today", "crypto"):
            self.assertNotIn("<img", page[tab])

    def test_edition_without_new_fields_still_renders(self):
        ed = dict(date="2026-11-20", file="2026-11-20.html", lead=dict(url="https://x.test/a", title="Lead"), dek="D",
                  byline="B", why="", briefs=[dict(url="https://x.test/b", title="B1", body="Body", why="W")], reads=[])
        paper = render(edition=ed)["paper"]
        self.assertIn("Lead", paper)
        self.assertIn("20 Nov", paper)


def desktop(state, exec_result, data=None):
    data = data or dict(built="2026-11-25 08:00", work_url=None, errors={}, edition=None, pullback=None, setups=None,
                        breakouts=None, jev=None)
    out = subprocess.run(["node", os.path.join(HERE, "desktop_app.js")],
                         input=json.dumps(dict(data=data, state=state, exec=exec_result)),
                         capture_output=True, text=True, encoding="utf-8", check=True).stdout
    return json.loads(out)


@unittest.skipUnless(shutil.which("node"), "needs node")
class DesktopApp(unittest.TestCase):
    def test_not_granted_asks_from_a_button_and_runs_nothing(self):
        r = desktop("prompt", None)
        self.assertIn("Turn on live updates", r["live"])
        self.assertEqual(r["execs"], 0)

    def test_denied_offers_to_change_the_permission(self):
        r = desktop("denied", None)
        self.assertIn("Change permission", r["live"])
        self.assertEqual(r["execs"], 0)

    def test_curl_failure_is_reported_in_plain_words(self):
        r = desktop("granted", dict(stdout="", stderr="", code=22, signal=None, truncated=False))
        self.assertIn("no connection, or the feed is not published yet", r["live"])

    def test_newer_feed_is_shown(self):
        new = dict(built="2026-11-26 07:35", work_url=None, errors={}, edition=None, setups=None, breakouts=None,
                   jev=None, pullback=dict(scanned="x", notes=[], total=7, noise=0, buy_zone=7, rows=[], all=[]))
        r = desktop("granted", dict(stdout=json.dumps(new), stderr="", code=0, signal=None, truncated=False))
        self.assertIn("Live feed, built 2026-11-26 07:35", r["live"])
        self.assertIn("7 pre-breakouts", r["today"])

    def test_unreadable_feed_keeps_the_old_page(self):
        r = desktop("granted", dict(stdout="<html>", stderr="", code=0, signal=None, truncated=False))
        self.assertIn("the feed was not readable", r["live"])
        self.assertIn("2026-11-25 08:00", r["live"])


def feed_data(built, total=1, buy=1, titles=("B1", "B2"), lead="Lead"):
    row = dict(sym="JNJ", kind="stock", close=1.0, d20=1.0, rsi=55.0, e50=0.9, stop_pct=3.0, stop_atr=1.5, to_hi=1.0,
               pre_breakout=True)
    ed = dict(date="2026-11-25", file="2026-11-25.html", lead=dict(url="https://x.test/a", title=lead), dek="D",
              byline="B", why="W", story=["One", "Two"], reads=[],
              briefs=[dict(url="https://x.test/b", title=t, src="S", body="Body", why="W") for t in titles])
    coin = dict(coin="BTC", bias="neutral", entry=None, stop=None, target=None, rr=None, rsi=40.0, structure="x",
                strict=False, missing="no trend")
    return dict(built=built, work_url=None, errors={}, edition=ed, setups=dict(rows=[coin], failed=[]), breakouts=None,
                jev=None,
                pullback=dict(scanned="x", notes=[], total=total, noise=0, buy_zone=buy, rows=[row], all=[row] * buy))


OLD = feed_data("2026-11-25 08:00")


def app_json(built="2026-11-25 11:30", total=7, **kw):
    return json.dumps(feed_data(built, total, **kw))


def phone(*feeds, **extra):
    out = subprocess.run(["node", os.path.join(HERE, "phone_app.js")],
                         input=json.dumps(dict(data=OLD, feeds=list(feeds) or [None], **extra)),
                         capture_output=True, text=True, encoding="utf-8", check=True, timeout=30).stdout
    return json.loads(out)


@unittest.skipUnless(shutil.which("node"), "needs node")
class PhoneRefresh(unittest.TestCase):
    def test_newer_feed_is_drawn_when_the_page_comes_back(self):
        r = phone(app_json())
        self.assertEqual(r["fetches"], [["app.json", "no-cache"]])
        self.assertIn("7 pre-breakouts", r["today"])

    def test_opened_sections_and_scrolling_survive_the_redraw(self):
        r = phone(app_json(buy=3, titles=("B2", "B3", "B1")), open=["B2|Why it matters", "Full buy zone", "|Full story"])
        self.assertTrue(r["redrawn"])
        self.assertEqual(sorted(x.split("|")[1] for x in r["open"]),
                         ["Full buy zone, crypto and stocks (3)", "Full story", "Why it matters"])
        self.assertIn("B2|Why it matters", r["open"])
        self.assertEqual(r["scrolls"], [[0, 700]])
        self.assertEqual(set(r["scrollLefts"]), {84})

    def test_same_or_older_feed_leaves_the_page_alone(self):
        for built in ("2026-11-25 08:00", "2026-11-24 07:30"):
            with self.subTest(built=built):
                self.assertFalse(phone(app_json(built))["redrawn"])

    def test_newer_feed_is_drawn_only_once(self):
        r = phone(app_json(), events=[["visibilitychange"], ["visibilitychange"]])
        self.assertEqual((len(r["fetches"]), r["redraws"]), (2, 1))

    def test_offline_error_or_unreadable_feed_keeps_the_page(self):
        for feed, status in ((None, 200), ("<html>", 200), ("{}", 200), (app_json(), 503)):
            with self.subTest(feed=feed and feed[:6], status=status):
                self.assertFalse(phone(feed, status=status)["redrawn"])

    def test_feed_that_cannot_be_drawn_keeps_old_numbers_and_open_sections(self):
        bad = json.loads(app_json())
        del bad["edition"]["briefs"]
        r = phone(json.dumps(bad), open=["Full buy zone", "Why not"])
        self.assertIn("1 pre-breakouts", r["today"])
        self.assertEqual(sorted(x.split("|")[1] for x in r["open"]),
                         ["Full buy zone, crypto and stocks (1)", "Why not", "Why not"])

    def test_full_story_does_not_open_for_a_different_lead(self):
        r = phone(app_json(lead="Another story"), open=["|Full story"])
        self.assertTrue(r["redrawn"])
        self.assertEqual(r["open"], [])

    def test_request_that_never_answers_is_given_up(self):
        self.assertEqual(phone("hang", expire=True)["aborted"], 1)

    def test_failed_fetch_is_tried_again(self):
        r = phone(None, app_json())
        self.assertEqual(len(r["fetches"]), 2)
        self.assertIn("7 pre-breakouts", r["today"])
        self.assertEqual(len(phone(None)["fetches"]), 3)

    def test_new_day_redraws_the_date_without_waiting_for_the_network(self):
        for feed in (None, "hang"):
            with self.subTest(feed=feed):
                r = phone(feed, nextDay=True)
                self.assertIn("26 Nov 2026", r["date"])
                self.assertIn("25 Nov 08:00", r["date"])

    def test_back_navigation_and_reconnecting_also_check(self):
        self.assertEqual(len(phone(app_json(), events=[["pageshow", {"persisted": True}]])["fetches"]), 1)
        self.assertEqual(len(phone(app_json(), events=[["online"]])["fetches"]), 1)
        self.assertEqual(phone(app_json(), events=[["pageshow", {"persisted": False}]])["fetches"], [])

    def test_hidden_page_and_claude_app_fetch_nothing(self):
        self.assertEqual(phone(app_json(), hidden=True)["fetches"], [])
        self.assertEqual(phone(app_json(), claude=True, events=[["visibilitychange"], ["online"]])["fetches"], [])


class AppPage(unittest.TestCase):
    def test_web_fonts_do_not_block_the_first_paint(self):
        with open(os.path.join(os.path.dirname(HERE), "app_template.html"), encoding="utf-8") as f:
            links = [line for line in f if "fonts.googleapis.com/css2" in line]
        self.assertEqual(len(links), 1)
        for part in ('media="print"', 'onload="this.media=\'all\'"', "display=optional"):
            self.assertIn(part, links[0])


class EditionParse(unittest.TestCase):
    def test_old_why_box_with_bold_label(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "2026-10-01.html"), "w", encoding="utf-8") as f:
                f.write('<h1><a href="https://x.test/a">Lead</a></h1><div class="story"><p>One</p>'
                        '<div class="why-box"><b>Why it matters to you.</b> Because <b>this</b>.</div></div>')
            ed = build_app.edition(d)
        self.assertEqual(ed["why"], "Because this.")
        self.assertEqual(ed["story"], ["One"])

    def test_reads_story_why_note_and_editions(self):
        site = os.path.dirname(os.path.dirname(HERE))
        with tempfile.TemporaryDirectory() as d:
            for f in ("2026-11-23.html", "2026-11-25.html"):
                shutil.copy(os.path.join(site, f), d)
            ed = build_app.edition(d)
        self.assertEqual(ed["date"], "2026-11-25")
        self.assertEqual(ed["editions"], ["2026-11-25", "2026-11-23"])
        self.assertEqual(len(ed["story"]), 4)
        self.assertTrue(ed["why"].startswith("If you run unattended"))
        self.assertTrue(ed["note"].startswith("Reddit and X"))
        self.assertEqual(ed["briefs"][0]["src"], "Claude blog (Anthropic) \u00b7 Tue 24 Nov 2026")


if __name__ == "__main__":
    unittest.main()
