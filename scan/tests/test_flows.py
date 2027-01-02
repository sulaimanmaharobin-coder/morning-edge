"""The five flows that would hurt most if they broke, used as a reader would use them.

The site is built by the real scripts from made-up feeds, served from this machine and opened in a real
browser sized as an Android phone. Nothing leaves the machine. Needs node and Playwright (see .claude/CLAUDE.md);
without them these tests fail rather than pass unrun.

  1 publishing   2 share sizing   3 search and pins   4 read ticks   5 refresh on reopen
"""
import contextlib
import functools
import http.server
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import warnings
from datetime import date, datetime, timezone
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCAN = os.path.dirname(HERE)
sys.path.insert(0, SCAN)
import build_app  # noqa: E402
import crypto_feeds  # noqa: E402
import csp  # noqa: E402
import pullback_scan  # noqa: E402

NOW = "2027-01-01T23:00:00Z"  # 07:00 SGT on 2 January 2027
BUILT = datetime(2026, 12, 31, 22, 55, tzinfo=timezone.utc)  # shown as 2027-01-01 06:55 SGT
LATER = datetime(2027, 1, 1, 22, 55, tzinfo=timezone.utc)  # 2027-01-02 06:55 SGT
BAR_DAY = (date(2027, 1, 1) - date(1970, 1, 1)).days

EDITION = """<!doctype html><html><body><h1><a href="https://x.test/lead">Lead story</a></h1>
<p class="dek">Dek</p><div class="byline">Source</div><div class="why-box"><b>Why.</b> Because.</div>
<article class="brief"><h3><a href="https://x.test/b1">First brief</a></h3><p class="src">S</p><p>Body</p>
<p class="why">Why it matters: w</p></article>
<article class="read"><h4><a href="https://x.test/r1">First read</a></h4><p class="src">S</p><p class="why">w</p></article>
<footer></footer></body></html>"""


def stock(sym, close, e50, **extra):
    return dict(dict(sym=sym, kind="stock", close=close, e20=close, e50=e50, rsi=55.0, d20=0.5, stop_pct=2.0,
                     stop_atr=1.5, to_hi=3.0, status="buy", pre_breakout=True, asof="2027-01-01"), **extra)


ROWS = [stock("AAA", 100.0, 95.0), stock("BBB", 50.0, 49.0, stop_atr=1.6)]


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def build(site, work, rows=ROWS, built=BUILT, setups=None, breakouts=None, latest=True):
    """Run the real build and page-rule scripts on made-up feeds. latest=False keeps the scan's own output."""

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return built

    os.makedirs(site, exist_ok=True)
    os.makedirs(os.path.join(work, "scan"), exist_ok=True)
    shutil.copy(os.path.join(SCAN, "app_template.html"), os.path.join(work, "scan"))
    if not os.path.exists(os.path.join(site, "2027-01-01.html")):
        write(os.path.join(site, "2027-01-01.html"), EDITION)
    if latest:
        write(os.path.join(work, "scan", "out", "latest.json"),
              json.dumps(dict(scanned_sgt="2027-01-01 06:50", notes=[], rows=rows)))
    for sleeve in ("prebreak", "growth"):
        write(os.path.join(work, "jev", "state", f"{sleeve}-breakouts.json"),
              json.dumps(dict(made_ms=1, bar_day=BAR_DAY, breakouts=[])))
        write(os.path.join(work, "jev", "state", f"{sleeve}-watch.json"), json.dumps(dict(names={})))
    feeds = contextlib.ExitStack()
    with feeds, contextlib.redirect_stdout(io.StringIO()), warnings.catch_warnings():
        warnings.simplefilter("ignore", ResourceWarning)  # the build script leaves files for Python to close
        feeds.enter_context(mock.patch.object(build_app, "HERE", os.path.join(work, "scan")))
        feeds.enter_context(mock.patch.object(build_app, "datetime", Clock))
        feeds.enter_context(mock.patch.object(sys, "argv", ["build_app", site, os.path.join(work, "jev")]))
        for name, value in (("watchlist_setups", setups), ("breakout_scan", breakouts)):
            if value is not False:  # False runs the real feed, for tests that fake the network under it
                feeds.enter_context(mock.patch.object(build_app.crypto_feeds, name, lambda v=value: v or ([], [])))
        build_app.main()
        csp.lock(site)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class Browser:
    def __init__(self):
        if not shutil.which("node"):
            raise RuntimeError("node is not installed: the browser tests cannot run")
        self.p = subprocess.Popen(["node", os.path.join(HERE, "browser.js")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.read()

    def read(self):
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("the browser did not start: see .claude/CLAUDE.md for the Playwright install")
        reply = json.loads(line)
        if "error" in reply:
            raise AssertionError(reply["error"])
        return reply.get("ok")

    def __call__(self, op, **args):
        self.p.stdin.write(json.dumps(dict(op=op, **args)) + "\n")
        self.p.stdin.flush()
        return self.read()

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=30)
        self.p.stdout.close()


browser = None


def setUpModule():
    global browser
    browser = Browser()


def tearDownModule():
    if browser:
        browser.close()


class Site(unittest.TestCase):
    """A built site, served locally, and the gestures a reader has."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site, self.work = os.path.join(tmp.name, "site"), os.path.join(tmp.name, "work")
        os.makedirs(self.site)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=self.site))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = "http://127.0.0.1:%d/app.html" % server.server_port

    def open(self, **kw):
        browser("open", url=self.url, now=NOW, **kw)

    def tab(self, name):
        browser("click", sel=f"nav.tabs button[data-tab={name}]")

    def text(self, sel):
        return browser("text", sel=sel)

    def saved(self, key):
        return browser("js", code=f"localStorage.getItem('morning-edge-{key}')")

    def risk(self, amount):
        browser("type", sel="#today input.riskin", text=amount)

    def search(self, what):
        if browser("js", code="document.querySelector('.find').hidden"):
            browser("click", sel="button.findbtn")
        browser("type", sel=".find", text=what)

    def pin(self, sym):
        self.search(sym)
        browser("click", sel="#found button.pin")

    def pinned(self):
        return browser("js", code="[...document.querySelectorAll('#today .pinned b a')].map(a => a.textContent)")


# 1 ---------------------------------------------------------------------------------------------------------
class Publishing(Site):
    """From the exchanges' replies to the numbers on the phone, through every script the workflow runs."""

    def run_workflow(self, yahoo, coins=(), dead_coin=None, sp500_down=True):
        """pullback scan, inject, build and page rule, with only the network faked. yahoo=None means it is down."""

        def get_json(url, tries=3):
            if "get-tickers" in url:
                return {"result": {"data": [dict(i="ZZZ_USD", vv="1")]}}
            if "get-candlestick" in url:  # a falling coin: scanned, no setup
                return {"result": {"data": [dict(t=i * 86_400_000, h=301 - i, l=299 - i, c=300 - i) for i in range(250)]}}
            if yahoo is None:
                raise OSError("down")
            return yahoo

        def sp500(*args, **kw):
            if yahoo is None and sp500_down:
                raise OSError("down")
            return contextlib.closing(io.BytesIO(b"Symbol\nAAA\n"))

        def cdc(method, **params):
            if method == "get-tickers":
                return [dict(i=f"{c}_USD", vv="500000", b="1.00", k="1.001") for c in coins]
            if dead_coin and params["instrument_name"].startswith(dead_coin + "_"):
                raise RuntimeError("down")
            step = crypto_feeds.TF_MS[params["timeframe"]]
            end = int(time.time() * 1000) - 2 * step
            return [dict(t=end - step * (300 - i), h=101 + i * 0.1, l=99 + i * 0.1, c=100 + i * 0.1, v=10)
                    for i in range(300)]

        shutil.copytree(SCAN, os.path.join(self.work, "scan"), ignore=shutil.ignore_patterns("tests", "out", "__pycache__"))
        write(os.path.join(self.site, "2027-01-01.html"), EDITION)
        write(os.path.join(self.site, "index.html"), EDITION)
        with mock.patch.object(pullback_scan, "OUT", os.path.join(self.work, "scan", "out")), \
                mock.patch.object(pullback_scan, "get_json", get_json), \
                mock.patch.object(pullback_scan.urllib.request, "urlopen", sp500), \
                contextlib.redirect_stdout(io.StringIO()):
            pullback_scan.main()
        subprocess.run([sys.executable, os.path.join(self.work, "scan", "inject.py"), self.site], check=True,
                       capture_output=True)
        with mock.patch.object(crypto_feeds, "get", cdc), mock.patch.object(time, "sleep"):
            build(self.site, self.work, setups=False, breakouts=False, latest=False)

    def yahoo(self):
        """250 days rising 0.08 a day to 99.92, so the 50-day average (the stop) is 99.92 - 24.5 x 0.08 = 97.96."""
        closes = [80 + 0.08 * i for i in range(250)]
        quote = dict(close=closes, high=[c + 0.5 for c in closes], low=[c - 1.0 for c in closes])
        return {"chart": {"result": [dict(timestamp=[1_700_000_000 + 86_400 * i for i in range(250)],
                                          indicators=dict(quote=[quote]), meta={})]}}

    def test_the_publish_workflow_still_runs_each_step_the_tests_copy(self):
        with open(os.path.join(os.path.dirname(SCAN), ".github", "workflows", "pages.yml"), encoding="utf-8") as f:
            yml = f.read()
        steps = ["run: python scan/pullback_scan.py", "python scan/inject.py _site", "python scan/build_app.py _site /tmp/jev",
                 "python scan/csp.py _site", "! -name scan "]
        for step in steps:
            self.assertIn(step, yml)
        self.assertEqual([yml.index(s) for s in steps[:1] + steps[1:4]], sorted(yml.index(s) for s in steps[:4]))

    def test_the_scanned_stop_and_share_count_reach_the_phone(self):
        self.run_workflow(self.yahoo())
        self.open()
        self.risk("100")
        today = self.text("#today")
        self.assertIn("1 pre-breakouts", today)
        self.assertIn("stop 97.96", today)
        self.assertIn("51 sh", today)  # 100 / (99.92 - 97.96) = 51.02
        self.assertNotIn("incomplete", today)  # a clean run carries no warning
        self.assertNotIn("not fetched", today)
        self.tab("stocks")
        self.assertIn("99.92 97.96 51 5,096", self.text("#stocks table"))  # close, stop, shares, cost
        with open(os.path.join(self.site, "index.html"), encoding="utf-8") as f:
            paper = f.read()
        self.assertIn("pullback:start", paper)
        self.assertIn(">AAA<", paper.split("pullback:start")[1])

    def test_all_four_tabs_open_with_no_error_and_nothing_blocked_by_the_page_rule(self):
        build(self.site, self.work)
        self.open()
        for name, words in (("today", "pre-breakouts"), ("paper", "Lead story"), ("stocks", "Pre-breakout pullbacks"),
                            ("crypto", "Watchlist setups")):
            self.tab(name)
            self.assertEqual(browser("js", code="[...document.querySelectorAll('main > section')]"
                                                ".filter(s => s.offsetHeight).map(s => s.id)"), [name])
            self.assertIn(words, self.text(f"#{name}"))
        browser("sleep", ms=200)
        self.assertEqual(browser("problems"), [])
        self.assertEqual(browser("js", code="document.querySelector('link[media]').media"), "all")

    def test_the_published_paper_and_app_carry_the_same_build(self):
        build(self.site, self.work)
        with open(os.path.join(self.site, "app.json"), encoding="utf-8") as f:
            data = json.load(f)
        self.open()
        self.assertEqual(browser("js", code="JSON.parse(document.getElementById('app-data').textContent)"), data)
        self.assertEqual(data["edition"]["lead"]["title"], "Lead story")

    def test_hostile_text_in_a_feed_is_shown_as_text(self):
        bad = '</script><img src=x onerror="window.pwned=1">'
        build(self.site, self.work, rows=[stock(bad, 100.0, 95.0)])
        self.open()
        self.assertIn(bad, self.text("#today"))
        self.assertIsNone(browser("js", code="window.pwned || null"))
        self.assertEqual(browser("count", sel="main img"), 0)

    def test_a_stock_scan_that_failed_is_not_shown_as_no_setups(self):
        """Yahoo down: the stock half never ran, and the page must say so instead of reporting a quiet market."""
        self.run_workflow(None)
        self.open()
        self.assertRegex(self.text("#today section[aria-label=Pre-breakouts]"), "(?i)scan failed|incomplete|unavailable")

    def test_yahoo_alone_down_is_said_too(self):
        """The S&P list arrives but no prices do, which is the likelier failure."""
        self.run_workflow(None, sp500_down=False)
        self.open()
        section = self.text("#today section[aria-label=Pre-breakouts]")
        self.assertIn("Stock scan incomplete (1 of 1 not scanned). This list is incomplete.", section)
        self.assertNotIn("None after the one-ATR filter", section)

    def test_a_failed_scan_is_said_on_the_stocks_tab_in_search_and_aloud(self):
        self.run_workflow(None)
        self.open()
        self.tab("stocks")
        self.assertIn("Stock scan failed. This list is incomplete.", self.text("#stocks"))
        self.assertNotIn("0 pre-breakout setups", self.text("#stocks"))
        self.search("AAA")
        self.assertIn("Stock scan failed, so a list is incomplete.", self.text("#found"))
        browser("js", code="localStorage.setItem('morning-edge-pins', '[\"AAA\"]')")
        browser("reload")
        self.assertIn("Not in any list in this build. Stock scan failed", self.text("#today .pinned"))
        browser("click", sel="button.speak")
        spoken = browser("js", code="window.__spoken.join(' ')")
        self.assertIn("The pre-breakout list is incomplete.", spoken)
        self.assertNotIn("0 pre-breakouts", spoken)
        with open(os.path.join(self.site, "index.html"), encoding="utf-8") as f:
            self.assertNotIn("No pre-breakout setup today", f.read())

    def test_an_ema_scan_that_missed_a_coin_says_so(self):
        """One coin's prices cannot be fetched: "no fresh cross" must not stand as if every coin was checked."""
        self.run_workflow(self.yahoo(), coins=["XYZ"], dead_coin="XYZ")
        self.open()
        self.tab("crypto")
        ema = browser("js", code="document.getElementById('crypto').innerText.split('EMA 20/50 breakout scan')[1]")
        self.assertRegex(ema, "(?i)not fetched|not checked|unavailable|XYZ")
        self.tab("today")
        self.assertIn("1 not fetched for the EMA scan", self.text("#today"))


class ScanWarnings(unittest.TestCase):
    """When the scan must say it is incomplete. No browser: this reads what the scan writes for the app."""

    def problems(self, stocks_lost=0, too_short=0, coins_lost=0, crypto_error=False, stock_error=False):
        def crypto():
            if crypto_error:
                raise OSError("down")
            return [stock("ZZZ", 10.0, 9.0, kind="crypto", status="no", pre_breakout=False)] * (50 - coins_lost), \
                ["C"] * coins_lost

        def stocks():
            if stock_error:
                raise OSError("down")
            return [stock("AAA", 100.0, 95.0)] * (100 - stocks_lost - too_short), ["S"] * stocks_lost, 100

        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(pullback_scan, "OUT", d), \
                mock.patch.object(pullback_scan, "scan_crypto", crypto), \
                mock.patch.object(pullback_scan, "scan_stocks", stocks):
            pullback_scan.main()
            with open(os.path.join(d, "latest.json"), encoding="utf-8") as f:
                return json.load(f)["problems"]

    def test_a_full_scan_and_a_few_lost_names_carry_no_warning(self):
        self.assertEqual(self.problems(), [])
        self.assertEqual(self.problems(stocks_lost=5, coins_lost=2), [])

    def test_more_than_one_in_twenty_lost_is_said_with_the_count(self):
        self.assertEqual(self.problems(stocks_lost=6), ["Stock scan incomplete (6 of 100 not scanned)"])
        self.assertEqual(self.problems(coins_lost=3), ["Crypto scan incomplete (3 coins not fetched)"])

    def test_names_dropped_for_short_history_count_as_not_scanned(self):
        self.assertEqual(self.problems(too_short=45), ["Stock scan incomplete (45 of 100 not scanned)"])

    def test_a_scan_that_crashed_is_said(self):
        self.assertEqual(self.problems(crypto_error=True), ["Crypto scan failed"])
        self.assertEqual(self.problems(stock_error=True), ["Stock scan failed"])


class SilentHost:
    """Crypto.com hung: it takes every connection and never replies."""

    def __init__(self, case):
        self.held = []
        listener = socket.create_server(("127.0.0.1", 0), backlog=64)
        case.addCleanup(lambda: [c.close() for c in [listener, *self.held]])

        def accept():
            with contextlib.suppress(OSError):
                while True:
                    self.held.append(listener.accept()[0])

        threading.Thread(target=accept, daemon=True).start()
        self.url = "http://127.0.0.1:%d/" % listener.getsockname()[1]


class CryptoHung(Site):
    """A hung Crypto.com must cost the crypto numbers only: never the app, never the stock list."""

    def test_the_app_is_already_there_when_the_build_is_killed(self):
        host = SilentHost(self)
        build(self.site, self.work)  # lays out the scan output and jev feed the killed build reads
        os.remove(os.path.join(self.site, "app.html"))
        os.remove(os.path.join(self.site, "app.json"))
        run = ("import sys; sys.path.insert(0, sys.argv[1]); import build_app, crypto_feeds, pullback_scan; "
               "pullback_scan.CDC = crypto_feeds.CDC = sys.argv[2]; build_app.HERE = sys.argv[3]; "
               "sys.argv = ['build_app', sys.argv[4], sys.argv[5]]; build_app.main()")
        p = subprocess.Popen([sys.executable, "-c", run, SCAN, host.url, os.path.join(self.work, "scan"), self.site,
                              os.path.join(self.work, "jev")], env=dict(os.environ, no_proxy="127.0.0.1"),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.monotonic() + 30
            while not host.held and time.monotonic() < end:
                time.sleep(0.05)
            self.assertTrue(host.held, "the build never asked Crypto.com")
        finally:
            p.kill()  # what `timeout 600` does in the publish step
            p.wait()
        csp.lock(self.site)
        self.open()
        today = self.text("#today")
        self.assertIn("2 pre-breakouts", today)
        self.assertIn("setups is unavailable", today)  # said as missing, not as "no setup"
        self.tab("crypto")
        self.assertIn("breakouts is unavailable", self.text("#crypto"))
        self.tab("paper")
        self.assertIn("Lead story", self.text("#paper"))

    def test_a_hung_host_is_left_alone_after_six_unanswered_requests(self):
        host = SilentHost(self)
        with mock.patch.object(pullback_scan, "CDC", host.url), mock.patch.object(crypto_feeds, "CDC", host.url), \
                mock.patch.object(pullback_scan, "TIMEOUT", 0.2), mock.patch.object(pullback_scan, "cdc_timeouts", 0), \
                mock.patch.dict(os.environ, no_proxy="127.0.0.1"), mock.patch.object(time, "sleep"):
            rows, failed = crypto_feeds.watchlist_setups()
            with self.assertRaises(RuntimeError):
                crypto_feeds.breakout_scan()
        self.assertEqual((rows, failed), ([], crypto_feeds.WATCHLIST))
        self.assertEqual(len(host.held), 6)

    def answer(self, timeouts):
        """A urlopen where `timeouts(url, nth)` says which requests get no reply. Returns it and the URLs asked."""
        asked = []

        def urlopen(req, timeout):
            url = getattr(req, "full_url", req)
            asked.append(url)
            if timeouts(url, len(asked)):
                raise urllib.error.URLError(TimeoutError("timed out"))
            if "get-tickers" in url:
                data = [dict(i=f"C{n}_USD", vv="500000", b="1.00", k="1.001") for n in range(20)]
            else:
                data = [dict(t=i * 86_400_000, h=301 - i, l=299 - i, c=300 - i, v=10) for i in range(250)]
            return contextlib.closing(io.BytesIO(json.dumps(dict(result=dict(data=data))).encode()))

        return urlopen, asked

    def test_the_stock_list_is_still_written_when_crypto_prices_hang(self):
        urlopen, asked = self.answer(lambda url, nth: "get-candlestick" in url)
        out = os.path.join(self.work, "out")
        with mock.patch.object(pullback_scan, "OUT", out), mock.patch.object(pullback_scan, "cdc_timeouts", 0), \
                mock.patch.object(pullback_scan.urllib.request, "urlopen", urlopen), mock.patch.object(time, "sleep"), \
                mock.patch.object(pullback_scan, "scan_stocks", lambda: (ROWS, [], len(ROWS))), \
                contextlib.redirect_stdout(io.StringIO()):
            pullback_scan.main()
        with open(os.path.join(out, "latest.json"), encoding="utf-8") as f:
            latest = json.load(f)
        self.assertEqual([r["sym"] for r in latest["rows"]], ["AAA", "BBB"])
        self.assertEqual(latest["problems"], ["Crypto scan incomplete (20 coins not fetched)"])
        self.assertEqual(sum("get-candlestick" in u for u in asked), 6)

    def test_the_stock_list_is_already_saved_when_the_scan_is_killed(self):
        host = SilentHost(self)
        out = os.path.join(self.work, "out")
        run = ("import json, sys; sys.path.insert(0, sys.argv[1]); import pullback_scan as s; "
               "s.CDC, s.OUT, rows = sys.argv[2], sys.argv[3], json.loads(sys.argv[4]); "
               "s.scan_stocks = lambda: (rows, [], len(rows)); s.main()")
        p = subprocess.Popen([sys.executable, "-c", run, SCAN, host.url, out, json.dumps(ROWS)],
                             env=dict(os.environ, no_proxy="127.0.0.1"),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.monotonic() + 30
            while not host.held and time.monotonic() < end:
                time.sleep(0.05)
            self.assertTrue(host.held, "the scan never asked Crypto.com")
        finally:
            p.kill()  # what the step's 15 minute limit does
            p.wait()
        with open(os.path.join(out, "latest.json"), encoding="utf-8") as f:
            latest = json.load(f)
        self.assertEqual([r["sym"] for r in latest["rows"]], ["AAA", "BBB"])
        self.assertEqual(latest["problems"], ["Crypto scan failed"])
        with open(os.path.join(out, "section.html"), encoding="utf-8") as f:
            section = f.read()
        self.assertIn(">AAA<", section)
        self.assertIn("Crypto scan failed", section)

    def test_only_requests_to_crypto_com_with_no_reply_count_toward_the_limit(self):
        asked = []

        def urlopen(req, timeout):
            url = getattr(req, "full_url", req)
            asked.append(url)
            if url.startswith(crypto_feeds.CDC):  # a quick refusal, not a hang
                raise urllib.error.HTTPError(url, 429, "slow down", {}, None)
            raise urllib.error.URLError(TimeoutError("timed out"))

        with mock.patch.object(pullback_scan, "cdc_timeouts", 0), mock.patch.object(time, "sleep"), \
                mock.patch.object(pullback_scan.urllib.request, "urlopen", urlopen):
            crypto_feeds.watchlist_setups()
            for _ in range(10):  # Yahoo timing out is not Crypto.com going quiet
                with self.assertRaises(urllib.error.URLError):
                    pullback_scan.read_json("https://query1.finance.yahoo.com/x")
            self.assertEqual(pullback_scan.cdc_timeouts, 0)
        self.assertEqual(len(asked), 24 + 10)  # six coins, two pairs, two tries; nothing was cut off

    def test_a_few_unanswered_requests_do_not_stop_the_run(self):
        urlopen, asked = self.answer(lambda url, nth: nth <= 5)
        with mock.patch.object(pullback_scan, "cdc_timeouts", 0), mock.patch.object(time, "sleep"), \
                mock.patch.object(pullback_scan.urllib.request, "urlopen", urlopen):
            rows, failed = crypto_feeds.watchlist_setups()
        self.assertEqual(failed, ["BTC"])
        self.assertEqual(len(rows), len(crypto_feeds.WATCHLIST) - 1)


class YahooHung(Site):
    """A hung or slow Yahoo must cost only the names it did not answer for, and never the run."""

    SP500 = "data:text/plain,Symbol%0AAAA%0ABBB%0ACCC"  # stands in for the list of names

    def test_a_silent_yahoo_ends_the_stock_scan_and_the_run_goes_on(self):
        host = SilentHost(self)
        out = os.path.join(self.work, "out")
        run = ("import sys; sys.path.insert(0, sys.argv[1]); import pullback_scan as s; "
               "s.YAHOO, s.OUT, s.SP500_CSV = sys.argv[2] + '{}', sys.argv[3], sys.argv[4]; s.STOCK_SECONDS = 1; "
               "s.scan_crypto = lambda: ([], []); s.main()")
        subprocess.run([sys.executable, "-c", run, SCAN, host.url, out, self.SP500], check=True, timeout=20,
                       env=dict(os.environ, no_proxy="127.0.0.1"), capture_output=True)
        with open(os.path.join(out, "latest.json"), encoding="utf-8") as f:
            latest = json.load(f)
        self.assertIn("Stock scan incomplete (3 of 3 not scanned)", latest["problems"])

    def test_a_silent_list_of_names_ends_the_stock_scan_too(self):
        host = SilentHost(self)
        out = os.path.join(self.work, "out")
        run = ("import sys; sys.path.insert(0, sys.argv[1]); import pullback_scan as s; "
               "s.SP500_CSV, s.OUT = sys.argv[2], sys.argv[3]; s.LIST_SECONDS = 1; "
               "s.scan_crypto = lambda: ([], []); s.main()")
        subprocess.run([sys.executable, "-c", run, SCAN, host.url, out], check=True, timeout=20,
                       env=dict(os.environ, no_proxy="127.0.0.1"), capture_output=True)
        with open(os.path.join(out, "latest.json"), encoding="utf-8") as f:
            self.assertIn("Stock scan failed", json.load(f)["problems"])

    def test_the_stock_limit_leaves_the_scan_step_time_for_crypto(self):
        with open(os.path.join(os.path.dirname(SCAN), ".github", "workflows", "pages.yml"), encoding="utf-8") as f:
            step = f.read().split("- name: Run scan")[1].split("run:")[0]
        minutes = int(step.split("timeout-minutes:")[1].split()[0])
        self.assertLessEqual(pullback_scan.LIST_SECONDS + pullback_scan.STOCK_SECONDS, (minutes - 4) * 60)

    def test_names_that_answer_are_kept_in_list_order_and_the_rest_are_counted(self):
        release = threading.Event()
        self.addCleanup(release.set)
        closes = [80 + 0.08 * i for i in range(250)]
        bars = [(c + 0.5, c - 1.0, c) for c in closes]

        def yahoo_bars(sym):
            if sym == "BBB":
                release.wait(30)  # hung, or sending one byte at a time
            if sym == "AAA":
                time.sleep(0.2)  # answers after CCC does
            return bars, 1_700_000_000

        with mock.patch.object(pullback_scan, "yahoo_bars", yahoo_bars), \
                mock.patch.object(pullback_scan, "SP500_CSV", self.SP500), \
                mock.patch.object(pullback_scan, "STOCK_SECONDS", 1):
            started = time.monotonic()
            rows, failed, total = pullback_scan.scan_stocks()
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(([r["sym"] for r in rows], failed, total), (["AAA", "CCC"], ["BBB"], 3))


class StopDistance(unittest.TestCase):
    """The stop figure is how far below the close the stop is. The pick rule is the one it always was."""

    def row(self, e50):
        bars = [(101.0, 99.0, 100.0)] * 100
        lines = {20: [100.0] * 100, 50: [e50 * (0.9 + 0.1 * i / 99) for i in range(100)]}
        with mock.patch.object(pullback_scan, "ema", lambda xs, n: lines[n]), \
                mock.patch.object(pullback_scan, "rsi", lambda xs: [60.0] * 100):
            return pullback_scan.evaluate("AAA", "stock", bars)

    def test_a_stop_at_95_under_a_close_of_100_is_5_percent_below(self):
        self.assertEqual(self.row(95.0)["stop_pct"], 5.0)
        self.assertEqual(self.row(98.0)["stop_pct"], 2.0)

    def test_the_pick_rule_is_still_a_close_within_5_percent_above_the_stop(self):
        self.assertEqual((self.row(95.3)["status"], self.row(95.3)["pre_breakout"]), ("buy", True))
        # 5.15% above the stop (not picked), although the stop is only 4.9% below the close
        self.assertEqual((self.row(95.1)["status"], self.row(95.1)["pre_breakout"]), ("buy", False))


# 2 ---------------------------------------------------------------------------------------------------------
class ShareSizing(Site):
    def setUp(self):
        super().setUp()
        build(self.site, self.work)
        self.open()

    def test_an_amount_sizes_both_tabs_and_is_still_there_after_a_refresh(self):
        self.risk("99")
        for _ in ("typed", "after refresh"):
            self.assertIn("19 sh", self.text("#today"))  # 99 / (100 - 95) = 19.8
            self.assertIn("99 sh", self.text("#today"))  # 99 / (50 - 49)
            self.assertNotIn("will not save", self.text("#today"))
            self.tab("stocks")
            self.assertIn("95.00 19 1,900", self.text("#stocks table"))  # stop, shares, cost
            self.tab("today")
            self.assertEqual(self.saved("risk"), "99")
            browser("reload")
        self.assertEqual(browser("js", code="document.querySelector('#today input.riskin').value"), "99")

    def test_wrong_input_never_gives_a_share_count(self):
        for bad in ("12,5", "-5", "1e3", "50k", "US$100", "0", " "):
            self.risk(bad)
            self.assertEqual(browser("count", sel="#today i.sh"), 0, bad)
            self.tab("stocks")
            self.assertNotIn("Cost US$", self.text("#stocks"), bad)
            self.tab("today")
        self.risk("1,000")
        self.assertIn("200 sh", self.text("#today"))

    def test_clearing_the_box_takes_the_sizes_away_for_good(self):
        self.risk("100")
        self.risk("")
        browser("reload")
        self.assertEqual(browser("count", sel="#today i.sh"), 0)

    def test_old_sizes_are_hidden_while_a_new_amount_is_half_typed(self):
        self.risk("1,000")
        self.pin("AAA")  # the pinned line and the search result both carry a size
        shown = ("(() => [...document.querySelectorAll('#today i.sh, #found, .pinned p,"
                 " .sized td:nth-child(4), .sized td:nth-child(5)')]"
                 ".map(x => getComputedStyle(x).visibility))()")
        before = browser("js", code=shown)
        self.assertGreaterEqual(len(before), 8)
        self.assertEqual(set(before), {"visible"})
        browser("js", code="(() => { const b = document.querySelector('#today input.riskin'); b.focus(); b.value = '100';"
                           " b.dispatchEvent(new Event('input', {bubbles: true})); })()")
        self.assertEqual(set(browser("js", code=shown)), {"hidden"})

    def test_a_double_click_in_the_box_changes_nothing(self):
        self.risk("100")
        browser("dblclick", sel="#today input.riskin")
        self.assertEqual(self.saved("risk"), "100")
        self.assertIn("20 sh", self.text("#today"))

    def test_a_browser_that_blocks_storage_does_not_claim_the_amount_is_saved(self):
        self.open(blockStorage=True)
        self.assertNotIn("Saved on this device", self.text("#today"))
        self.assertIn("will not save", self.text("#today"))
        self.risk("100")
        self.assertIn("20 sh", self.text("#today"))
        self.assertIn("will not save", self.text("#today"))


# 3 ---------------------------------------------------------------------------------------------------------
class SearchAndPins(Site):
    def setUp(self):
        super().setUp()
        build(self.site, self.work)
        self.open()

    def test_search_finds_a_name_and_says_when_there_is_none(self):
        self.search("  aaa ")
        self.assertIn("close 100.00", self.text("#found"))
        self.search("QQQ")
        self.assertIn("QQQ is not in any list", self.text("#found"))
        self.search("<img src=x>")
        self.assertEqual(browser("count", sel="#found img"), 0)
        browser("click", sel="button.findbtn")
        self.assertEqual(self.text("#found"), "")

    def test_pins_are_still_there_after_a_refresh_and_unpin_is_too(self):
        self.pin("AAA")
        self.pin("BBB")
        browser("reload")
        self.assertEqual(self.pinned(), ["AAA", "BBB"])
        browser("click", sel="#today .pinned button.pin")
        browser("reload")
        self.assertEqual(self.pinned(), ["BBB"])

    def test_a_double_click_on_pin_leaves_the_button_telling_the_truth(self):
        self.search("AAA")
        browser("click", sel="#found button.pin")
        self.assertEqual(self.text("#found button.pin"), "Unpin")
        browser("click", sel="#found button.pin")
        browser("dblclick", sel="#found button.pin")
        self.assertEqual(self.pinned(), [])
        self.assertEqual(self.text("#found button.pin"), "Pin to top")

    def test_a_double_tap_on_unpin_does_not_also_remove_the_next_pin(self):
        self.pin("AAA")
        self.pin("BBB")
        browser("click", sel="button.findbtn")
        browser("dblclick", sel="#today .pinned button.pin")
        self.assertIn("BBB", self.pinned())

    def test_a_slower_double_tap_on_unpin_is_still_one_unpin(self):
        self.pin("AAA")
        self.pin("BBB")
        browser("click", sel="button.findbtn")
        browser("click", sel="#today .pinned button.pin")
        browser("sleep", ms=300)
        browser("click", sel="#today .pinned button.pin")
        self.assertEqual(self.pinned(), ["BBB"])

    def test_two_unpins_one_after_the_other_both_work(self):
        self.pin("AAA")
        self.pin("BBB")
        browser("click", sel="button.findbtn")
        browser("click", sel="#today .pinned button.pin")
        browser("sleep", ms=700)
        browser("click", sel="#today .pinned button.pin")
        self.assertEqual(self.pinned(), [])

    def test_a_name_that_left_every_list_stays_pinned_and_says_so(self):
        self.pin("AAA")
        build(self.site, self.work, rows=ROWS[1:])
        browser("reload")
        self.assertIn("Not in any list in this build.", self.text("#today .pinned"))


# 4 ---------------------------------------------------------------------------------------------------------
class ReadTicks(Site):
    def setUp(self):
        super().setUp()
        build(self.site, self.work)
        self.open()
        self.tab("paper")

    def pressed(self):
        return browser("js", code="[...document.querySelectorAll('#paper .tick')].map(b => b.getAttribute('aria-pressed'))")

    def test_ticks_are_counted_and_still_there_after_a_refresh(self):
        self.assertIn("0 of 3 read", self.text("#paper"))
        browser("click", sel="#paper .tick")
        browser("reload")
        self.assertIn("1 of 3 read", self.text("#paper"))
        self.assertEqual(self.pressed().count("true"), 1)
        for i in range(3):
            if self.pressed()[i] == "false":
                browser("click", sel=f"#paper .tick >> nth={i}")
        browser("reload")
        self.assertIn("All 3 read.", self.text("#paper"))

    def test_a_double_click_ticks_and_unticks_and_saves_that(self):
        browser("dblclick", sel="#paper .tick")
        self.assertEqual(self.pressed().count("true"), 0)
        browser("reload")
        self.assertIn("0 of 3 read", self.text("#paper"))

    def test_ticking_keeps_the_tab_and_the_opened_sections(self):
        browser("click", sel="#paper summary")
        browser("click", sel="#paper .tick")
        self.assertEqual(browser("count", sel="#paper details[open]"), 1)
        self.assertTrue(browser("js", code="document.getElementById('paper').offsetHeight > 0"))

    def test_a_new_edition_starts_unread(self):
        browser("click", sel="#paper .tick")
        write(os.path.join(self.site, "2027-01-02.html"), EDITION)
        build(self.site, self.work, built=LATER)
        browser("reload")
        self.assertIn("0 of 3 read", self.text("#paper"))

    def test_a_damaged_saved_list_does_not_stop_the_page(self):
        browser("js", code="localStorage.setItem('morning-edge-read', '{broken')")
        browser("reload")
        self.assertIn("0 of 3 read", self.text("#paper"))

    def test_a_tick_still_shows_when_the_browser_blocks_storage(self):
        self.open(blockStorage=True)
        self.tab("paper")
        browser("click", sel="#paper .tick")
        self.assertEqual(self.pressed().count("true"), 1)
        browser("click", sel="#paper .tick")
        self.assertEqual(self.pressed().count("true"), 0)


# 5 ---------------------------------------------------------------------------------------------------------
class RefreshOnReopen(Site):
    def setUp(self):
        super().setUp()
        build(self.site, self.work)
        self.open()

    def reopen(self):
        browser("js", code="document.dispatchEvent(new Event('visibilitychange'))")
        browser("sleep", ms=400)

    def newer(self):
        build(self.site, self.work, rows=[stock("CCC", 10.0, 9.0)], built=LATER)

    def test_a_newer_build_is_drawn_when_the_page_comes_back(self):
        self.risk("100")
        self.pin("AAA")
        browser("click", sel="button.findbtn")
        self.newer()
        self.reopen()
        today = self.text("#today")
        self.assertIn("CCC", today)
        self.assertIn("100 sh", today)  # the saved amount sizes the new names: 100 / (10 - 9)
        self.assertIn("Not in any list in this build.", today)

    def test_two_returns_at_once_draw_it_once(self):
        self.newer()
        browser("js", code="(() => { window.__draws = 0; new MutationObserver(() => window.__draws++)"
                           ".observe(document.getElementById('today'), {childList: true});"
                           " for (let i = 0; i < 2; i++) document.dispatchEvent(new Event('visibilitychange')); })()")
        browser("sleep", ms=600)
        self.assertEqual(browser("js", code="window.__draws"), 1)
        self.assertIn("1 pre-breakouts", self.text("#today"))
        self.assertEqual(browser("problems"), [])

    def test_offline_keeps_the_numbers_and_their_age(self):
        self.newer()
        browser("offline", on=True)
        self.reopen()
        self.assertIn("AAA", self.text("#today"))
        self.assertIn("data built 1 Jan 06:55", self.text("#dl"))

    def test_a_broken_reply_keeps_the_page(self):
        write(os.path.join(self.site, "app.json"), "<html>sign in</html>")
        self.reopen()
        self.assertIn("AAA", self.text("#today"))

    def test_an_older_build_never_replaces_a_newer_one(self):
        build(self.site, self.work, rows=[stock("OLD", 10.0, 9.0)], built=datetime(2026, 12, 30, tzinfo=timezone.utc))
        self.reopen()
        self.assertNotIn("OLD", self.text("#today"))


# Every button ------------------------------------------------------------------------------------------------
class NoDeadButtons(Site):
    def test_every_button_on_the_page_does_something(self):
        build(self.site, self.work)
        self.open()
        self.pin("AAA")
        state = ("JSON.stringify([document.body.innerHTML, localStorage, window.__spoken.length,"
                 " location.hash, document.querySelector('.find').hidden])")
        pressed = 0
        for name in ("today", "paper", "stocks", "crypto"):
            self.tab("today" if name != "today" else "paper")
            before = browser("js", code=state)
            self.tab(name)
            self.assertNotEqual(browser("js", code=state), before, f"the {name} tab button")
            for sel in (f"#{name} button", ".head button", "#found button"):
                for i in range(browser("count", sel=sel)):
                    one = f"{sel} >> nth={i}"
                    if not browser("js", code=f"[...document.querySelectorAll('{sel}')][{i}].offsetHeight > 0"):
                        continue
                    before = browser("js", code=state)
                    browser("click", sel=one)
                    self.assertNotEqual(browser("js", code=state), before, f"{name}: {one}")
                    pressed += 1
        self.assertGreaterEqual(pressed, 8)
        self.assertTrue(browser("js", code="window.__spoken.length"))


if __name__ == "__main__":
    unittest.main()
