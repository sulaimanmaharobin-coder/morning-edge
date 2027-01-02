// A real Chromium, driven one command per line by test_flows.py: {"op": ..., ...} in, {"ok": ...} or {"error": ...} out.
// The page is the built site served from this machine; requests to any other address are blocked.
const { chromium, devices } = require("playwright");

let browser, context, page;
let problems = [];

const ops = {
  async open({ url, now, blockStorage }) {
    if (context) await context.close();
    problems = [];
    context = await browser.newContext({ ...devices["Pixel 7"] });
    await context.clock.setFixedTime(new Date(now));
    await context.route((u) => u.hostname !== "127.0.0.1", (route) => {
      const u = route.request().url();
      // An empty stylesheet lets the page's one onload handler run, so the page's script rule is tried on it too.
      return u.startsWith("https://fonts.googleapis.com/") ? route.fulfill({ contentType: "text/css", body: "" }) : route.abort();
    });
    await context.addInitScript((block) => {
      window.__spoken = [];
      Object.defineProperty(window, "speechSynthesis", { value: { cancel() {}, speak: (u) => window.__spoken.push(u.text) } });
      window.SpeechSynthesisUtterance = function (text) { this.text = text; };
      document.addEventListener("securitypolicyviolation", (e) => console.error("blocked by page rule: " + e.violatedDirective));
      if (block) Storage.prototype.getItem = Storage.prototype.setItem = () => { throw new Error("blocked"); };
    }, !!blockStorage);
    page = await context.newPage();
    page.on("pageerror", (e) => problems.push(String(e)));
    page.on("console", (m) => { if (m.type() === "error") problems.push(m.text()); });
    await page.goto(url);
  },
  async reload() { await page.reload(); },
  async click({ sel }) { await page.locator(sel).first().click({ timeout: 3000 }); await page.waitForTimeout(50); },
  // Two clicks at one spot, as a finger does: the second lands on whatever is there by then.
  async dblclick({ sel }) { await page.locator(sel).first().dblclick({ timeout: 3000 }); await page.waitForTimeout(50); },
  // Type into a box and leave it, which is what tapping Done does. The page redraws 250 ms later.
  async type({ sel, text }) {
    const box = page.locator(sel).first();
    await box.fill(text, { timeout: 3000 });
    await box.blur();
    await page.waitForTimeout(450);
  },
  // Only what the reader can see: text hidden by the page is left out.
  async text({ sel }) { return (await page.locator(sel).allInnerTexts()).join(" ").replace(/\s+/g, " ").trim(); },
  async count({ sel }) { return page.locator(sel).count(); },
  async js({ code }) { return page.evaluate(code); },
  async wait({ code }) { await page.waitForFunction(code, null, { timeout: 8000 }); },
  async offline({ on }) { await context.setOffline(on); },
  async sleep({ ms }) { await page.waitForTimeout(ms); },
  async problems() { return problems; },
};

(async () => {
  browser = await chromium.launch();
  process.stdout.write('{"ok":"ready"}\n');
  for await (const line of require("readline").createInterface({ input: process.stdin })) {
    const { op, ...args } = JSON.parse(line);
    let reply;
    try { reply = { ok: await ops[op](args) }; } catch (e) { reply = { error: String(e.message || e).split("\n")[0] }; }
    process.stdout.write(JSON.stringify(reply) + "\n");
  }
  await browser.close();
})().catch((e) => { process.stdout.write(JSON.stringify({ error: String(e.message || e).split("\n")[0] }) + "\n"); process.exit(1); });
