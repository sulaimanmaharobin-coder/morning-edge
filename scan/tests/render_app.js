// Runs the app template's script on JSON from stdin with a minimal DOM; prints each tab's HTML as JSON.
const fs = require("fs"), path = require("path"), vm = require("vm");
const tpl = fs.readFileSync(path.join(__dirname, "..", "app_template.html"), "utf8");
const script = tpl.match(/<script>([\s\S]*?)<\/script>/)[1];
const els = { "app-data": { textContent: fs.readFileSync(0, "utf8") } };
const document = {
  getElementById: (id) => (els[id] = els[id] || {}),
  querySelectorAll: () => [],
};
// "_storage" in the input stands for what the reader's device has saved; "_now" fixes the clock.
const input = JSON.parse(els["app-data"].textContent), saved = input._storage;
const localStorage = saved && { getItem: (k) => (k in saved ? saved[k] : null), setItem: (k, v) => { saved[k] = String(v); } };
const globals = { document, window: { scrollTo() {} }, localStorage };
if (input._now) globals.Date = class extends Date { constructor(...a) { super(...(a.length ? a : [input._now])); } static now() { return Date.parse(input._now); } };
vm.runInNewContext(script, globals);
console.log(JSON.stringify(Object.fromEntries(["today", "paper", "stocks", "crypto"].map((id) => [id, els[id].innerHTML]))));
