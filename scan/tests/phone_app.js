// Runs the app template's script as a phone browser would, then brings the page back to the front.
// stdin: {data, feeds (one app.json text per fetch; null = offline, "hang" = no answer), status, events, open,
// claude, hidden, nextDay, expire}. Prints the Today tab, the date line, fetches, open sections and scrolling.
const fs = require("fs"), path = require("path"), vm = require("vm");
const tpl = fs.readFileSync(path.join(__dirname, "..", "app_template.html"), "utf8");
const script = tpl.match(/<script>([\s\S]*?)<\/script>/)[1];
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const els = { "app-data": { textContent: JSON.stringify(input.data) } };
// Every write of innerHTML is counted: a real browser then has new, closed <details>.
const el = (id) => (els[id] = els[id] || { id, writes: 0, html: "",
  get innerHTML() { return this.html; }, set innerHTML(v) { this.html = v; this.writes++; } });

// Just enough DOM: the <details> and scrolling tables of each tab, rebuilt whenever its HTML is replaced.
const parsed = {};
function nodes(id) {
  const { html, writes } = el(id);
  if (parsed[id] && parsed[id].writes === writes) return parsed[id];
  const details = [...html.matchAll(/<details[^>]*><summary>(.*?)<\/summary>/g)].map((m) => {
    const before = html.slice(0, m.index);
    const inLi = before.lastIndexOf("<li ") > before.lastIndexOf("</li>");
    const head = [...before.matchAll(/<(h[123])[^>]*>(.*?)<\/\1>/g)].pop();
    const h = head && { tagName: head[1].toUpperCase(), textContent: head[2], previousElementSibling: null };
    return { open: false, previousElementSibling: h || null, querySelector: () => ({ textContent: m[1] }),
      closest: (sel) => (sel === "li" ? (inLi ? { querySelector: () => h } : null) : { id }) };
  });
  const wraps = [...html.matchAll(/<div class="wrap">/g)].map(() => ({ scrollLeft: 0 }));
  return (parsed[id] = { writes, details, wraps });
}
const all = (kind) => ["today", "paper", "stocks", "crypto"].flatMap((id) => nodes(id)[kind]);

const listeners = {}, fetches = [], scrolls = [], timers = [];
const document = { getElementById: el, visibilityState: "visible",
  querySelectorAll: (sel) => sel === "main details" ? all("details") : sel === "main details[open]" ?
    all("details").filter((d) => d.open) : sel === "main .wrap" ? all("wraps") : [],
  addEventListener: (name, fn) => { listeners[name] = fn; } };
const window = { scrollY: 700, scrollTo: (x, y) => scrolls.push([x, y]),
  addEventListener: (name, fn) => { listeners[name] = fn; } };
if (input.claude) window.claude = { use: async () => null };
let now = Date.parse("2026-11-25T01:00:00Z");
class Clock extends Date { static now() { return now; } }
let aborted = 0;
const fetch = async (url, opts) => {
  fetches.push([url, opts && opts.cache]);
  const feed = input.feeds[Math.min(fetches.length - 1, input.feeds.length - 1)];
  if (feed === "hang") return new Promise((_, fail) => {
    if (opts.signal) opts.signal.addEventListener("abort", () => { aborted++; fail(new Error("aborted")); });
  });
  if (feed === null) throw new Error("offline");
  return { ok: (input.status || 200) === 200, status: input.status || 200, json: async () => JSON.parse(feed) };
};
vm.runInNewContext(script, { document, window, location: { hash: "" }, fetch, Date: Clock, clearTimeout() {}, AbortController,
  setTimeout: (fn, ms) => timers.push({ fn, ms }) });

const label = (d) => (d.previousElementSibling ? d.previousElementSibling.textContent.replace(/<[^>]+>/g, "") : "") +
  "|" + d.querySelector().textContent;
for (const want of input.open || []) all("details").filter((d) => label(d).includes(want)).forEach((d) => { d.open = true; });
all("wraps").forEach((w) => { w.scrollLeft = 84; });
const firstDraw = el("today").writes;
if (input.nextDay) now += 86400e3;
if (input.hidden) document.visibilityState = "hidden";

const settle = () => new Promise((done) => setImmediate(done));
(async () => {
  let redraws = 0;
  for (const [name, event] of input.events || [["visibilitychange"]]) {
    const before = el("today").writes;
    if (listeners[name]) listeners[name](event || {});
    await settle();
    // Run the retries (5 s); the 15 s time limit is left alone.
    for (let t; (t = timers.find((x) => x.ms === 5000 && !x.ran));) { t.ran = true; t.fn(); await settle(); }
    // The 15 s time limit runs out, then the retry it leads to.
    if (input.expire) {
      for (const t of timers.filter((x) => x.ms === 15000)) t.fn();
      await settle();
    }
    if (el("today").writes > before) redraws++;
  }
  console.log(JSON.stringify({ redrawn: el("today").writes > firstDraw, redraws, aborted,
    today: el("today").innerHTML, date: el("dl").textContent, fetches, scrolls,
    open: all("details").filter((d) => d.open).map(label), scrollLefts: all("wraps").map((w) => w.scrollLeft) }));
})();
