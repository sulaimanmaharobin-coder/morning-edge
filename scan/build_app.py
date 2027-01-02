"""Build app.html: the Morning Edge app, one page with every morning feed.

Usage: python scan/build_app.py <site_dir> [jev_dir]
  site_dir  the built site (reads the newest edition, writes app.html)
  jev_dir   optional checkout of jev-trader's scan-reports branch
Feeds: the newest edition, scan/out/latest.json (pullback scan), crypto
watchlist setups and breakout labels (Crypto.com), and jev-trader's breakout
and watch levels. Holdings and paper balances are never read: this page is
public. A feed that fails is shown as unavailable, never guessed.
"""
import html
import json
import math
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import crypto_feeds  # noqa: E402
import pullback_scan  # noqa: E402

CONFIG = os.path.join(HERE, "app_config.json")


def text(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def edition(site):
    names = sorted(f for f in os.listdir(site) if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.html", f))
    if not names:
        return None
    page = open(os.path.join(site, names[-1]), encoding="utf-8").read()
    page = re.sub(r"<!-- pullback:start -->.*?<!-- pullback:end -->", "", page, flags=re.S)

    def first(pat, src=page):
        m = re.search(pat, src, re.S)
        return m.groups() if m else None

    lead = first(r'<h1><a href="([^"]+)"[^>]*>(.*?)</a></h1>')
    briefs = []
    for art in re.findall(r'<article class="brief">(.*?)</article>', page, re.S):
        h = first(r'<h3><a href="([^"]+)"[^>]*>(.*?)</a></h3>', art)
        if h:
            briefs.append(dict(url=h[0], title=text(h[1]),
                               src=text((first(r'<p class="src">(.*?)</p>', art) or [""])[0]).replace("Read the original \u2197", "").strip(" \u00b7"),
                               body=text((first(r"<h3>.*?</h3>\s*<p>(.*?)</p>", art) or [""])[0]),
                               why=text((first(r'<p class="why">(.*?)</p>', art) or [""])[0]).replace("Why it matters", "", 1).strip()))
    reads = []
    for art in re.findall(r'<article class="read">(.*?)</article>', page, re.S):
        h = first(r'<h4><a href="([^"]+)"[^>]*>(.*?)</a></h4>', art)
        if h:
            reads.append(dict(url=h[0], title=text(h[1]), src=text((first(r'<p class="src">(.*?)</p>', art) or [""])[0]),
                              why=text((first(r'<p class="why">(.*?)</p>', art) or [""])[0])))
    return dict(
        date=names[-1][:10], file=names[-1],
        lead=dict(url=lead[0], title=text(lead[1])) if lead else None,
        dek=text((first(r'<p class="dek">(.*?)</p>') or [""])[0]),
        byline=text((first(r'<div class="byline">(.*?)</div>') or [""])[0]),
        why=text(re.sub(r"^\s*<b>.*?</b>", "", (first(r'<div class="why-box">(.*?)</div>') or [""])[0], flags=re.S)),
        story=[text(x) for x in re.findall(r"<p>(.*?)</p>", (first(r'<div class="story">(.*?)(?:<div class="why-box">|</div>\s*<p class="editor-note"|</section>)') or [""])[0], re.S)],
        note=text((first(r'<p class="editor-note">(.*?)</p>') or [""])[0]),
        editions=[n[:10] for n in names[::-1][:10]],
        briefs=briefs, reads=reads)


def jev(jev_dir):
    if not jev_dir or not os.path.isdir(os.path.join(jev_dir, "state")):
        return None

    def load(name, parse):
        """parse(file contents), or None (unavailable) when the file is missing, corrupt or the wrong shape."""
        try:
            with open(os.path.join(jev_dir, "state", name), encoding="utf-8") as f:
                return parse(json.load(f))
        except Exception as e:
            print(f"jev feed {name} unavailable: {type(e).__name__}")
            return None

    def day(n):
        return (date(1970, 1, 1) + timedelta(days=n)).isoformat() if isinstance(n, int) else None

    def breakouts(b):
        return dict(
            scanned=(datetime.fromtimestamp(b["made_ms"] / 1000, timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M SGT") if b.get("made_ms") else None,
            bar_day=day(b.get("bar_day")),
            breakouts=[dict(ticker=x["ticker"], close=x["close"], level=x["level"], vol_ratio=x.get("vol_ratio"),
                            rev_yoy=x.get("rev_yoy"), day=day(x.get("day"))) for x in b["breakouts"]])

    def watch(w):
        return [dict(ticker=k, level=v.get("level"), rev_yoy=v.get("rev_yoy")) for k, v in sorted(w["names"].items())]

    out = {}
    for sleeve in ("prebreak", "growth"):
        b = load(f"{sleeve}-breakouts.json", breakouts) or dict(scanned=None, bar_day=None, breakouts=None)
        out[sleeve] = dict(b, watch=load(f"{sleeve}-watch.json", watch))
    reports = sorted(f for f in os.listdir(os.path.join(jev_dir, "stock-scan")) if f.endswith(".md")) if os.path.isdir(
        os.path.join(jev_dir, "stock-scan")) else []
    out["report_date"] = reports[-1][:10] if reports else None
    return out


def buy_zone(rows, ranked):
    """Every buy-zone name, crypto and stocks: ranked pre-breakouts first, then the rest
    by distance to the 20-day high. Compact fields only."""
    order = {r["sym"]: i for i, r in enumerate(ranked)}
    keep = ("sym", "kind", "close", "d20", "rsi", "e50", "stop_pct", "stop_atr", "to_hi", "pre_breakout")
    buys = [r for r in rows if r["status"] == "buy"]
    buys.sort(key=lambda r: (r["sym"] not in order, order.get(r["sym"], 0), r["to_hi"]))
    out = []
    for r in buys:
        row = {k: r.get(k) for k in keep}
        row["ranked"] = r["sym"] in order
        out.append(row)
    return out


def finite(o):
    """NaN and Infinity are not JSON: one of them in any feed would blank the whole app in the browser."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: finite(v) for k, v in o.items()}
    return [finite(v) for v in o] if isinstance(o, (list, tuple)) else o


def publish(site, data):
    """Write app.html and app.json. Each is swapped in whole, so a build killed half way leaves the last full copy."""
    with open(os.path.join(HERE, "app_template.html"), encoding="utf-8") as f:
        tpl = f.read()
    safe = finite(data)
    blob = json.dumps(safe, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    # app.json is the same data as plain JSON, for the installed desktop app's live refresh.
    for name, body in (("app.html", tpl.replace("__APP_DATA__", blob)),
                       ("app.json", json.dumps(safe, separators=(",", ":"), allow_nan=False))):
        part = f"{os.path.abspath(site)}.{name}.part"  # beside the site, so it is never published
        with open(part, "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(part, os.path.join(site, name))


def main():
    site = sys.argv[1]
    jev_dir = sys.argv[2] if len(sys.argv) > 2 else None
    cfg = json.load(open(CONFIG)) if os.path.exists(CONFIG) else {}
    sgt = datetime.now(timezone.utc) + timedelta(hours=8)
    data = dict(built=sgt.strftime("%Y-%m-%d %H:%M"), work_url=cfg.get("work_url"), errors={})
    try:
        data["edition"] = edition(site)
    except Exception as e:
        data["edition"], data["errors"]["edition"] = None, type(e).__name__
    try:
        pb = json.load(open(os.path.join(HERE, "out", "latest.json")))
        pre = [r for r in pb["rows"] if r.get("pre_breakout")]
        ranked = sorted((r for r in pre if (r.get("stop_atr") or 0) >= pullback_scan.MIN_STOP_ATR),
                        key=lambda r: r["stop_atr"])
        data["pullback"] = dict(scanned=pb.get("scanned_sgt"), notes=pb.get("notes", []), problems=pb.get("problems", []), total=len(pre),
                                noise=len(pre) - len(ranked), buy_zone=sum(r["status"] == "buy" for r in pb["rows"]),
                                rows=ranked[:pullback_scan.TOP_N], all=buy_zone(pb["rows"], ranked))
    except Exception as e:
        data["pullback"], data["errors"]["pullback"] = None, type(e).__name__
    try:
        data["jev"] = jev(jev_dir)
    except Exception as e:
        data["jev"], data["errors"]["jev"] = None, type(e).__name__
    data["setups"] = data["breakouts"] = None
    publish(site, data)  # from here on the app exists, even if the job is stopped while waiting on Crypto.com
    try:
        rows, failed = crypto_feeds.watchlist_setups()
        data["setups"] = dict(rows=rows, failed=failed)
    except Exception as e:
        data["setups"], data["errors"]["setups"] = None, type(e).__name__
    publish(site, data)  # keeps the watchlist if the job is stopped during the longer EMA scan
    try:
        rows, skipped = crypto_feeds.breakout_scan()
        data["breakouts"] = dict(rows=rows, skipped=skipped)
    except Exception as e:
        data["breakouts"], data["errors"]["breakouts"] = None, type(e).__name__
    publish(site, data)
    print("app.html built;", "errors:", data["errors"] or "none")
    for r in (data.get("pullback") or {}).get("all", []):  # readable in the Actions log
        print(f"buy-zone {r['kind']:6} {r['sym']:8} d20 {r['d20']:+5.1f}% rsi {r['rsi']:4.1f} "
              f"stop {r['stop_pct']:4.1f}% atr {r['stop_atr'] if r['stop_atr'] is not None else 'n/a'} "
              f"to-high {r['to_hi']:5.1f}%{' PRE' if r['pre_breakout'] else ''}")


if __name__ == "__main__":
    main()
