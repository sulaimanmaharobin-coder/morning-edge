// Runs the app template's script as a phone browser would (no Claude API), then brings the page back to the front.
// stdin: {data, feed (app.json text, or null when offline), hidden, nextDay}. Prints whether the page was redrawn.
const fs = require("fs"), path = require("path"), vm = require("vm");
const tpl = fs.readFileSync(path.join(__dirname, "..", "app_template.html"), "utf8");
const script = tpl.match(/<script>([\s\S]*?)<\/script>/)[1];
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const els = { "app-data": { textContent: JSON.stringify(input.data) } };
const el = (id) => (els[id] = els[id] || { innerHTML: "" });
const listeners = {}, fetches = [];
const document = { getElementById: el, querySelectorAll: () => [], visibilityState: "visible",
  addEventListener: (name, fn) => { listeners[name] = fn; } };
const window = { scrollTo() {}, scrollY: 0, addEventListener() {} };
let now = Date.parse("2026-11-25T01:00:00Z");
class Clock extends Date { static now() { return now; } }
const fetch = async (url, opts) => {
  fetches.push([url, opts && opts.cache]);
  if (input.feed === null) throw new Error("offline");
  return { ok: true, json: async () => JSON.parse(input.feed) };
};
vm.runInNewContext(script, { document, window, location: { hash: "" }, fetch, Date: Clock });
el("today").innerHTML += "<!--first-draw-->";
if (input.nextDay) now += 86400e3;
if (input.hidden) document.visibilityState = "hidden";
if (listeners.visibilitychange) listeners.visibilitychange();
setTimeout(() => console.log(JSON.stringify({ redrawn: !el("today").innerHTML.includes("first-draw"),
  today: el("today").innerHTML, date: el("dl").textContent, fetches })), 50);
