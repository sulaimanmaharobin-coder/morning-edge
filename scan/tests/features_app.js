// Runs the app template's script and then presses its buttons. stdin: {data, saved, blocked, steps}.
// Prints each tab, the search results, what Listen read and what the device saved.
const fs = require("fs"), path = require("path"), vm = require("vm");
const tpl = fs.readFileSync(path.join(__dirname, "..", "app_template.html"), "utf8");
const script = tpl.match(/<script>([\s\S]*?)<\/script>/)[1];
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const node = (extra) => Object.assign({ innerHTML: "", textContent: "", value: "", hidden: true, on: {},
  addEventListener(name, fn) { this.on[name] = fn; }, setAttribute() {}, focus() {} }, extra);
const els = { "app-data": node({ textContent: JSON.stringify(input.data) }) };
const found = { ".find": node({ className: "find" }), "button.findbtn": node(), "button.speak": node({ textContent: "Listen" }) };
const listeners = {}, timers = [];
const classes = new Set();
const document = { activeElement: null, body: { classList: { toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)) } }, getElementById: (id) => (els[id] = els[id] || node()), querySelectorAll: () => [],
  querySelector: (sel) => found[sel] || null, addEventListener: (name, fn) => (listeners[name] = listeners[name] || []).push(fn) };
const saved = input.saved || {};
const blocked = () => { throw new Error("blocked"); };
const localStorage = input.blocked ? { getItem: blocked, setItem: blocked } :
  { getItem: (k) => (k in saved ? saved[k] : null), setItem: (k, v) => { saved[k] = String(v); } };
let spoken = "";
const window = { scrollY: 0, scrollTo() {}, addEventListener() {}, speechSynthesis: { cancel() {}, speak: (u) => { spoken = u.text; } },
  SpeechSynthesisUtterance: function (text) { this.text = text; } };
const fire = (name, target) => (listeners[name] || []).forEach((fn) => fn({ target }));
class Clock extends Date { constructor(...a) { super(...(a.length ? a : ["2027-01-01T23:00:00Z"])); } static now() { return Date.parse("2027-01-01T23:00:00Z"); } }
vm.runInNewContext(script, { document, window, localStorage, Date: Clock, location: { hash: "" }, setTimeout: (fn) => timers.push(fn), clearTimeout() {} });
const button = (attrs, closest) => ({ getAttribute: (a) => attrs[a] || null, closest: (sel) => (sel === closest ? { getAttribute: (a) => attrs[a] || null } : null) });
for (const [step, value] of input.steps || []) {
  // Keys pressed in the box, not yet accepted.
  if (step === "edit") fire("input", { className: "riskin", value });
  // The amount changed in another tab of the same browser.
  if (step === "elsewhere") saved["morning-edge-risk"] = value;
  if (step === "risk") fire("change", { className: "riskin", value });
  // A new amount still sitting in a focused box when something else redraws the page.
  if (step === "typing") document.activeElement = { className: "riskin", value };
  if (step === "pin") fire("click", button({ "data-pin": value }));
  if (step === "read") fire("click", button({ "data-read": value }, "button[data-read]"));
  if (step === "find") { found[".find"].value = value; fire("input", found[".find"]); }
  if (step === "toggle") found["button.findbtn"].on.click();
  if (step === "listen") found["button.speak"].on.click();
  while (timers.length) timers.shift()();
}
const html = (id) => document.getElementById(id).innerHTML;
console.log(JSON.stringify({ today: html("today"), paper: html("paper"), stocks: html("stocks"), found: html("found"),
  spoken, searchHidden: found[".find"].hidden, editing: classes.has("editing"), saved }));
