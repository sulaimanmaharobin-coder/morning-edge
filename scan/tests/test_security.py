"""Attacks on the public page that must stay blocked. Run: python -m unittest discover -s scan/tests"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCAN = os.path.dirname(HERE)
ROOT = os.path.dirname(SCAN)
sys.path.insert(0, SCAN)
import build_app  # noqa: E402

EVIL = '<script>localStorage.setItem("me-app", "evil")</script>'


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class BadNumber(unittest.TestCase):
    def test_a_nan_in_a_feed_still_gives_valid_json(self):
        with tempfile.TemporaryDirectory() as d:
            _write(os.path.join(d, "jev", "state", "growth-breakouts.json"),
                   '{"breakouts": [{"ticker": "X", "close": NaN, "level": Infinity}]}')  # fmt: skip
            off = mock.Mock(side_effect=OSError("offline"))
            with mock.patch.object(build_app.crypto_feeds, "watchlist_setups", off), \
                    mock.patch.object(build_app.crypto_feeds, "breakout_scan", off), \
                    mock.patch.object(sys, "argv", ["build_app", d, os.path.join(d, "jev")]), \
                    contextlib.redirect_stdout(io.StringIO()):  # fmt: skip
                build_app.main()

            def refuse(name):
                raise AssertionError(f"{name} is not JSON: the browser would show a blank app")

            data = json.loads(_read(os.path.join(d, "app.json")), parse_constant=refuse)
            self.assertIsNone(data["jev"]["growth"]["breakouts"][0]["close"])
            self.assertNotIn("NaN", _read(os.path.join(d, "app.html")).split('id="app-data"')[1].split("</script>")[0])


class EditionScripts(unittest.TestCase):
    def lock(self, page):
        import csp

        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            path = os.path.join(d, "2027-01-01.html")
            _write(path, page)
            csp.lock(d)
            return _read(path)

    def allowed(self, page):
        meta = re.search(r'Content-Security-Policy" content="([^"]+)"', page)
        return set(re.findall(r"'sha256-[^']+'", meta.group(1)))

    def test_the_papers_own_scripts_are_allowed_and_an_injected_one_is_not(self):
        import csp

        newest = sorted(f for f in os.listdir(ROOT) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.html", f))[-1]
        real = _read(os.path.join(ROOT, newest))
        own = [m.group(1) for m in csp.SCRIPT.finditer(real)]
        self.assertTrue(own)
        out = self.lock(real.replace("</body>", EVIL + "</body>"))
        self.assertEqual(self.allowed(out), {csp.source(s) for s in own})
        self.assertNotIn(csp.source(csp.SCRIPT.search(EVIL).group(1)), self.allowed(out))

    def test_every_page_gets_a_rule_and_the_app_allows_only_the_templates_code(self):
        import csp

        template = _read(csp.TEMPLATE).replace("__APP_DATA__", "{}")
        own = [csp.source(m.group(1)) for m in csp.SCRIPT.finditer(csp.DATA_BLOCK.sub("", template))]
        handler = csp.source("this.media='all'")
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            os.mkdir(os.path.join(d, "sub"))
            app = os.path.join(d, "app.html")
            _write(app, template.replace("</body>", EVIL + "</body>"))
            others = [os.path.join("sub", "app.html"), "PAGE.HTML", "old.htm"]
            for name in others:
                _write(os.path.join(d, name), "<!doctype html>" + EVIL)
            csp.lock(d)
            csp.lock(d)  # a second run must not stack a second rule
            built = _read(app)
            for name in others:
                self.assertIn("script-src 'none'", _read(os.path.join(d, name)), name)
        self.assertEqual(built.count("Content-Security-Policy"), 1)
        self.assertEqual(self.allowed(built), set(own) | {handler})
        self.assertTrue(own)
        self.assertNotIn(csp.source(csp.SCRIPT.search(EVIL).group(1)), self.allowed(built))
        self.assertLess(built.index("Content-Security-Policy"), built.index("<script"))

    def test_the_rule_comes_before_anything_the_page_can_run(self):
        for page in (EVIL + "<!doctype html><p>", "<!doctype html>" + EVIL, EVIL):
            out = self.lock(page)
            self.assertLess(out.index("Content-Security-Policy"), out.index("<script"), page)
            self.assertIn("script-src 'none'", out)
            self.assertIn("frame-src 'none'", out)


class Workflow(unittest.TestCase):
    def test_the_token_clone_keeps_no_token_and_no_link_is_published(self):
        yml = _read(os.path.join(ROOT, ".github", "workflows", "pages.yml"))
        self.assertIn("rm -rf /tmp/jev/.git", yml)
        self.assertIn("find _site -type l -delete", yml)
        for name in (".claude", ".impeccable", "PRODUCT.md", "DESIGN.md"):
            self.assertIn("! -name %s " % name, yml)
        self.assertIn("python scan/csp.py _site", yml)


if __name__ == "__main__":
    unittest.main()
