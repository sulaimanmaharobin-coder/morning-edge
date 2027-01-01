"""Let each published page run only the paper's own scripts.

Usage: python scan/csp.py <site_dir>
An edition is written from web news, so a script could slip into it. Every page gets a browser rule
(Content-Security-Policy) that runs a script only when it is one of the paper's own, matched by content with
dates ignored. Anything else, and every on...= handler, is blocked by the browser.
app.html carries news text too, so it gets the same kind of rule: it may run only the scripts and handlers
written in scan/app_template.html, whatever ends up in the built page.

If the paper gains or changes a script, add its fingerprint to KNOWN (the build log names each blocked one).
"""
import base64
import hashlib
import os
import re
import sys

KNOWN = {
    "5fd006dceecc40907c4c25c5651b4b3b8762e2051c69dc882130246a6d6256f0",  # load the fonts
    "79e2419243da80692b5ac086736e22af15de89e6a5715cc551b82c2710ca88d6",  # "today's paper has not arrived"
    "95474a15160f5a6231eaa37d3f0f1c85cb4acb28c4442bab820f7cfb314bae8f",  # in-page jumps
    "5c69eb0542f98d21bda01eec48e5608c1137e4ee238995c662d28c2e90811ed9",  # 404 page: the address asked for
}
SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script[\s/>]", re.S | re.I)
DOCTYPE = re.compile(r"\ufeff?\s*<!doctype[^>]*>", re.I)
HANDLER = re.compile(r'\son[a-z]+="([^"]*)"')
DATA_BLOCK = re.compile(r'<script\b[^>]*type="application/json"[^>]*>.*?</script>', re.S)
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_template.html")
OURS = re.compile(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">')


def fingerprint(body):
    return hashlib.sha256(re.sub(r"\d{4}-\d{2}-\d{2}", "D", body).strip().encode()).hexdigest()


def source(body):
    """How the policy names one exact script."""
    return "'sha256-%s'" % base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()


def protect(page, name=""):
    page = OURS.sub("", page)
    allowed = []
    for body in SCRIPT.findall(page):
        if fingerprint(body) in KNOWN:
            allowed.append(source(body))
        else:
            print(f"{name}: blocked a script that is not one of the paper's own: {fingerprint(body)}")
    return add_rule(page, allowed)


def protect_app(page):
    """The app's rule comes from the template, never from the built page."""
    with open(TEMPLATE, encoding="utf-8") as f:
        template = DATA_BLOCK.sub("", f.read())
    allowed = [source(body) for body in SCRIPT.findall(template)]
    handlers = [source(code) for code in HANDLER.findall(template)]
    if handlers:
        allowed += ["'unsafe-hashes'", *handlers]
    return add_rule(OURS.sub("", page), allowed)


def add_rule(page, allowed):
    rule = "script-src %s; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'" % (" ".join(allowed) or "'none'")
    meta = f'<meta http-equiv="Content-Security-Policy" content="{rule}">'
    # it must come before anything the page could run, so right after the doctype and nowhere later
    head = DOCTYPE.match(page)
    return page[: head.end()] + meta + page[head.end() :] if head else "<!doctype html>" + meta + page


def lock(site):
    for folder, _, names in os.walk(site):
        for name in names:
            path = os.path.join(folder, name)
            if not name.lower().endswith((".html", ".htm")):
                continue
            with open(path, encoding="utf-8") as f:
                page = f.read()
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(protect_app(page) if path == os.path.join(site, "app.html") else protect(page, name))


if __name__ == "__main__":
    lock(sys.argv[1])
