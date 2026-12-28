// Takes the README's pictures from the test Home Assistant with the made-up house (see CONTRIBUTING.md). Nothing is saved there.
// Needs Chromium, and ffmpeg for the .webp files.
//   node tests/screenshots.mjs [address] [folder]        CHROMIUM=/path/to/browser to pick one
import { execFileSync, spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const site = process.argv[2] ?? "http://127.0.0.1:18123", here = new URL(".", import.meta.url).pathname;
const out = process.argv[3] ?? join(here, "../docs/images"), port = 9334;
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const token = process.env.HT_TOKEN ?? execFileSync("python3", ["-c", `import sys; sys.path.insert(0, ${JSON.stringify(here)}); import setup; print(setup.token(${JSON.stringify(site)}))`], { encoding: "utf8" }).trim();
const profile = mkdtempSync(join(tmpdir(), "history-tiers-shots-"));
const browser = spawn(process.env.CHROMIUM ?? "chromium-browser", ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--no-first-run", "--hide-scrollbars", "about:blank"], { stdio: "ignore" });

try {
  let page;
  for (let i = 0; i < 50 && !page; i++) { await sleep(200); page = await fetch(`http://127.0.0.1:${port}/json`).then((r) => r.json()).then((l) => l.find((t) => t.type === "page")).catch(() => undefined); }
  if (!page) throw new Error("The browser didn't start");
  const socket = new WebSocket(page.webSocketDebuggerUrl); await new Promise((done) => (socket.onopen = done));
  let id = 0; const waiting = new Map(); socket.onmessage = ({ data }) => { const a = JSON.parse(data); waiting.get(a.id)?.(a); };
  const send = (method, params = {}) => new Promise((done, fail) => { waiting.set(++id, (a) => (a.error ? fail(new Error(`${method}: ${a.error.message}`)) : done(a.result))); socket.send(JSON.stringify({ id, method, params })); });
  const run = async (expression) => { const { result, exceptionDetails } = await send("Runtime.evaluate", { expression, awaitPromise: true }); if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text); return result.value; };
  const until = async (what, test) => { for (let i = 0; i < 60; i++) { if (await run(test).catch(() => false)) return; await sleep(500); } throw new Error(`Never saw ${what}. On screen: ${await run("location.href + ' ' + (window.HT?.() ? text().replace(/\\s+/g, ' ').slice(-600) : document.title)").catch((e) => e.message)}`); };
  // The page sits a few shadow roots deep
  const helpers = `window.HT = () => { const walk = (n) => { if (n.localName === "history-tiers-panel") return n; for (const c of n.children ?? []) { const f = walk(c) ?? (c.shadowRoot && walk(c.shadowRoot)); if (f) return f; } return null; }; return walk(document.body); };
    window.at = (q) => HT().shadowRoot.querySelector(q); window.text = () => HT().shadowRoot.textContent;
    window.pick = (q, v) => { const e = at(q); if (!e) throw new Error("no " + q); if (![...e.options].some((o) => o.value === v)) throw new Error(q + " has no " + v + ": " + [...e.options].map((o) => o.value)); e.value = v; e.dispatchEvent(new Event("change", { bubbles: true, composed: true })); };
    window.press = (q) => { const e = at(q); if (!e) throw new Error("no " + q); e.click(); };`;
  const open = async ({ width = 1280, height = 900, dark = false, mode = "simple" } = {}) => {
    await send("Emulation.setDeviceMetricsOverride", { mobile: false, width, height, deviceScaleFactor: 2 });
    await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: dark ? "dark" : "light" }] });
    await send("Page.navigate", { url: `${site}/manifest.json` }); await sleep(400);
    await run(`localStorage.setItem("hassTokens", JSON.stringify({ access_token: ${JSON.stringify(token)}, token_type: "Bearer", expires_in: 1800, hassUrl: ${JSON.stringify(site)}, clientId: ${JSON.stringify(site + "/")}, expires: Date.now() + 1.7e6, refresh_token: "" })); localStorage.setItem("history-tiers-mode", "${mode}"); localStorage.setItem("dockedSidebar", '"docked"')`);
    await send("Page.navigate", { url: `${site}/history-tiers` }); await sleep(1500); await run(helpers);
    await until("the page", "!!HT()?.shadowRoot && !/Loading|Counting/.test(text()) && !!at('[data-a=save]')");
  };
  const shoot = async (name) => {
    await sleep(700); const { data } = await send("Page.captureScreenshot", { format: "png" }), png = join(profile, `${name}.png`); writeFileSync(png, Buffer.from(data, "base64"));
    mkdirSync(out, { recursive: true }); execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", png, "-c:v", "libwebp", "-quality", "88", join(out, `${name}.webp`)]); console.log(name);
  };
  const choose = async () => { for (const [kind, days] of Object.entries(CHOICES)) { await run(`pick('[data-a=bucket][data-v="${kind}"]', "${days}")`); await sleep(150); } };
  const CHOICES = { noise: "90", cameras: "180", location: "3650", doors: "1095", climate: "1095", energy: "3650" };

  await send("Emulation.setTimezoneOverride", { timezoneId: "Etc/UTC" });
  await open({ mode: "advanced" }); await run("press('[data-a=refresh]')"); await sleep(1000); await until("the count", "!/Counting/.test(text()) && !at('[data-a=refresh]').disabled");
  await open(); await choose(); await shoot("page");
  await run("press('[data-a=save]')"); await until("the question", "!!at('[data-a=enable]')"); await shoot("preview");
  await open({ dark: true }); await choose(); await shoot("page-dark");
  await open(); await choose(); await run("press('[data-a=peek][data-v=cameras]')"); await sleep(500); await run("at('[data-a=peek][data-v=cameras]').scrollIntoView({ block: 'start' }); HT().shadowRoot.querySelector('main, .main, .content')?.scrollBy?.(0, -80)"); await shoot("category");
  await open(); await choose(); await run("press('[data-a=mode][data-v=advanced]')"); await sleep(500); await run("[...HT().shadowRoot.querySelectorAll('h2')].find((h) => h.textContent === 'Groups').parentElement.style.scrollMarginTop = '72px'"); await run("[...HT().shadowRoot.querySelectorAll('h2')].find((h) => h.textContent === 'Groups').parentElement.scrollIntoView({ block: 'start' })"); await shoot("advanced");
  socket.close();
} finally {
  browser.kill(); await sleep(1500);
  rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 });  // its helpers take a moment to let go of the folder
}
