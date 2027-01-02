"""The app's reader features: share sizes, new names, trigger levels, pins, read ticks and data ages."""
import json
import os
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
NOW = "2027-01-01T23:00:00Z"  # 07:00 SGT on 2 January


def row(sym, close, e50, **extra):
    return dict(dict(sym=sym, kind="stock", close=close, e20=close, e50=e50, rsi=55.0, d20=0.5, stop_pct=2.0,
                     stop_atr=1.5, to_hi=3.0, pre_breakout=True, asof="2026-12-31"), **extra)


def data(storage=None, rows=None, watch=None, built="2027-01-02 05:55", edition=None):
    rows = rows or [row("AAA", 100.0, 95.0)]
    sleeve = dict(scanned="x", bar_day="2026-12-31", breakouts=[], watch=watch or [])
    return dict(built=built, errors={}, work_url=None, edition=edition, setups=None, breakouts=None,
                pullback=dict(scanned=built, notes=[], total=len(rows), noise=0, buy_zone=len(rows), rows=rows, all=rows),
                jev=dict(prebreak=sleeve, growth=dict(sleeve, watch=[])), _storage=storage or {}, _now=NOW)


def render(d):
    out = subprocess.run(["node", os.path.join(HERE, "render_app.js")], input=json.dumps(d),
                         capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


class Features(unittest.TestCase):
    def test_no_share_size_until_the_reader_enters_a_risk(self):
        self.assertNotIn(" sh</i>", render(data())["today"])

    def test_shares_are_risk_over_close_minus_stop_rounded_down(self):
        today = render(data({"morning-edge-risk": "99"}))["today"]
        self.assertIn(">19 sh</i>", today)  # 99 / (100 - 95) = 19.8
        self.assertIn("stop 95.00", today)

    def test_shares_beside_a_trigger_level_are_sized_at_the_level(self):
        d = data({"morning-edge-risk": "100"}, watch=[dict(ticker="AAA", level=105.0, rev_yoy=None)])
        today = render(d)["today"]
        self.assertIn(">20 sh</i>", today)            # bought at the close: 100 / 5
        self.assertIn('>up to 10 sh · US$1,050</i><i class="sh s2">stop 95.00</i>', today)  # 100 / 10

    def test_a_watch_level_below_the_close_is_not_a_trigger(self):
        d = data(watch=[dict(ticker="AAA", level=99.0, rev_yoy=None)])
        self.assertNotIn("Waiting for a breakout", render(d)["today"])

    def test_only_names_missing_from_the_last_look_are_new(self):
        seen = dict(cur=dict(stamp="2026-12-30|old", names=["p:AAA"]), prev=None)
        d = data({"morning-edge-seen": json.dumps(seen)}, rows=[row("AAA", 100.0, 95.0), row("BBB", 50.0, 49.0)])
        today = render(d)["today"]
        self.assertEqual(today.count('<span class="nw">new</span>'), 1)
        self.assertIn('>BBB</a><span class="nw">new</span>', today)

    def test_first_ever_look_marks_nothing_new(self):
        self.assertNotIn('class="nw"', render(data())["today"])

    def test_a_pinned_name_is_shown_first_and_a_broken_pin_store_is_ignored(self):
        today = render(data({"morning-edge-pins": '["AAA","ZZZ"]'}))["today"]
        self.assertIn("<h2>Pinned</h2>", today)
        self.assertIn("Not in any list in this build.", today)
        self.assertNotIn("Pinned", render(data({"morning-edge-pins": "{not json"}))["today"])

    def test_read_count_and_no_tick_for_a_link_that_is_not_https(self):
        ed = dict(date="2027-01-01", file="2027-01-01.html", lead=dict(url="https://x.test/a", title="Lead"),
                  dek="", byline="", why="", story=[], note="", editions=["2027-01-01"], reads=[],
                  briefs=[dict(url="javascript:alert(1)", title="B1", src="", body="", why="")])
        read = json.dumps(dict(date="2027-01-01", urls=["https://x.test/a"]))
        paper = render(data({"morning-edge-read": read}, edition=ed))["paper"]
        self.assertIn("All 1 read.", paper)
        self.assertNotIn("javascript:", paper)

    def test_old_numbers_are_called_old(self):
        d = data(rows=[row("AAA", 100.0, 95.0, asof="2026-12-20")], built="2026-12-30 07:30")
        today = render(d)["today"]
        self.assertIn('<span class="warn">Pre-breakouts <b>20 Dec</b> close (13 days old)</span>', today)
        self.assertIn("Paper <b>n/a</b>", today)

    def test_tickers_open_the_matching_tradingview_chart(self):
        stocks = render(data(rows=[row("BRK-B", 100.0, 95.0)]))["stocks"]
        self.assertIn("https://www.tradingview.com/chart/?symbol=BRK.B", stocks)

    def test_stocks_table_shows_shares_and_their_cost(self):
        stocks = render(data({"morning-edge-risk": "100"}, rows=[row("AAA", 100.0, 95.0)]))["stocks"]
        self.assertIn("<td>95.00</td><td>20</td><td>2,000</td>", stocks)

    def test_a_coin_is_never_given_a_share_count(self):
        d = data({"morning-edge-risk": "100"}, rows=[row("BTC", 100.0, 95.0, kind="crypto")])
        self.assertNotIn(" sh</i>", render(d)["today"])

    def test_no_share_count_when_the_close_is_under_the_stop(self):
        self.assertNotIn(" sh</i>", render(data({"morning-edge-risk": "100"}, rows=[row("AAA", 94.0, 95.0)]))["today"])

    def test_a_coin_never_gets_a_trigger_level(self):
        d = data(rows=[row("AAA", 100.0, 95.0, kind="crypto")], watch=[dict(ticker="AAA", level=105.0, rev_yoy=None)])
        self.assertNotIn("Waiting for a breakout", render(d)["today"])

    def test_the_age_line_shows_the_older_sleeve(self):
        d = data()
        d["jev"]["growth"] = dict(d["jev"]["growth"], bar_day="2026-12-08")
        self.assertIn("Breakouts <b>8 Dec</b> close", render(d)["today"])


def press(steps, d=None, saved=None, blocked=False):
    d = d or data()
    d.pop("_storage"), d.pop("_now")
    out = subprocess.run(["node", os.path.join(HERE, "features_app.js")], capture_output=True, text=True, encoding="utf-8", check=True,
                         input=json.dumps(dict(data=d, saved=saved, blocked=blocked, steps=steps)))
    return json.loads(out.stdout)


class Buttons(unittest.TestCase):
    def test_typing_a_risk_resizes_every_tab_and_is_saved(self):
        r = press([["risk", "100"], ["risk", "50"]])
        self.assertIn(">10 sh</i>", r["today"])
        self.assertIn("<td>10</td><td>1,000</td>", r["stocks"])
        self.assertEqual(r["saved"]["morning-edge-risk"], "50")

    def test_a_risk_still_works_when_the_browser_blocks_storage(self):
        self.assertIn(">20 sh</i>", press([["risk", "100"]], blocked=True)["today"])

    def test_search_gives_the_shares_and_cost_at_the_close(self):
        r = press([["risk", "100"], ["find", "aaa"]])
        self.assertIn("20 shares (US$2,000) if bought at the close", r["found"])
        self.assertIn("is not in any list", press([["find", "QQQ"]])["found"])

    def test_a_stock_and_a_coin_with_one_ticker_stay_apart(self):
        d = data(rows=[row("STX", 100.0, 95.0), row("STX", 2.0, 1.9, kind="crypto")])
        found = press([["find", "STX"]], d)["found"]
        self.assertEqual(found.count('<div class="hit">'), 2)
        self.assertIn("CRYPTOCOM%3ASTXUSD", found)

    def test_pin_then_unpin(self):
        r = press([["pin", "AAA"]])
        self.assertIn("<h2>Pinned</h2>", r["today"])
        self.assertNotIn("<h2>Pinned</h2>", press([["pin", "AAA"], ["pin", "AAA"]])["today"])

    def test_a_thirteenth_pin_is_shown(self):
        old = json.dumps(["P%d" % i for i in range(12)])
        self.assertIn('data-pin="AAA"', press([["pin", "AAA"]], saved={"morning-edge-pins": old})["today"])

    def test_ticking_a_story_marks_it_read(self):
        ed = dict(date="2027-01-01", file="2027-01-01.html", lead=dict(url="https://x.test/a", title="Lead"), dek="",
                  byline="", why="", story=[], note="", editions=["2027-01-01"], reads=[], briefs=[])
        r = press([["read", "https://x.test/a"]], data(edition=ed))
        self.assertIn("All 1 read.", r["paper"])

    def test_an_amount_still_in_the_box_is_used_by_every_tab_when_the_page_redraws(self):
        r = press([["risk", "100"], ["typing", "50"], ["pin", "AAA"]])
        self.assertIn(">10 sh</i>", r["today"])
        self.assertIn("<td>10</td><td>1,000</td>", r["stocks"])
        self.assertEqual(r["saved"]["morning-edge-risk"], "50")

    def test_a_coin_pin_and_a_stock_pin_are_separate(self):
        d = data(rows=[row("STX", 100.0, 95.0), row("STX", 2.0, 1.9, kind="crypto")])
        r = press([["pin", "STX coin"]], d)
        self.assertEqual(r["today"].count('<div class="pinned">'), 1)
        self.assertIn('STX</a> <span class="s">coin</span>', r["today"])

    def test_pins_work_when_the_browser_blocks_storage(self):
        self.assertIn("<h2>Pinned</h2>", press([["pin", "AAA"]], blocked=True)["today"])

    def test_a_damaged_last_look_entry_never_blanks_the_page(self):
        for bad in ('{"cur":{"names":[]}}', '{"cur":{"stamp":null,"names":[]}}', '{"cur":{"stamp":7,"names":[]}}'):
            self.assertIn("pre-breakouts", press([], saved={"morning-edge-seen": bad})["today"])

    def test_a_risk_typed_with_a_thousands_comma_is_read_in_full(self):
        self.assertIn(">200 sh</i>", press([["risk", "1,000"]])["today"])

    def test_an_unclear_amount_gives_no_share_count_at_all(self):
        for bad in ("12,5", "0,5", "0,500", "50k", "1.000,50", "-5", "1e3", "abc"):
            r = press([["risk", bad]])
            self.assertNotIn(" sh</i>", r["today"], bad)
            self.assertIn("No share sizes", r["today"], bad)

    def test_search_uses_the_same_amount_as_the_lists_when_another_tab_changes_it(self):
        found = lambda *steps: press([*steps, ["find", "aaa"]])["found"]
        self.assertEqual(found(["risk", "100"], ["elsewhere", "500"]), found(["risk", "100"]))

    def test_sizes_are_hidden_while_the_box_differs_from_them(self):
        self.assertTrue(press([["risk", "1,000"], ["edit", "100"]])["editing"])
        self.assertFalse(press([["risk", "1,000"], ["edit", "100"], ["risk", "100"]])["editing"])
        self.assertFalse(press([["risk", "1,000"], ["edit", "100"], ["edit", "1,000"]])["editing"])

    def test_the_box_keeps_exactly_what_was_typed_through_a_redraw(self):
        for text in ("12.", "0.", "1,"):
            self.assertIn('value="%s"' % text, press([["risk", text]])["today"])

    def test_find_shows_and_hides_the_search_box(self):
        self.assertFalse(press([["toggle", ""]])["searchHidden"])
        self.assertTrue(press([["toggle", ""], ["toggle", ""]])["searchHidden"])

    def test_listen_reads_the_mornings_numbers(self):
        spoken = press([["listen", ""]])["spoken"]
        self.assertIn("1 pre-breakouts.", spoken)
        self.assertIn("A A A", spoken)


if __name__ == "__main__":
    unittest.main()
