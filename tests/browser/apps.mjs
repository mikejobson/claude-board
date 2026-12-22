// Your own web apps on the board, in Chromium with the extension from pi/extension, by touch.
// The stand-in apps refuse to be embedded, as Home Assistant does. tests/test_apps.py runs this.
//
//   node tests/browser/apps.mjs http://127.0.0.1:PORT/ [screenshot folder]
//
// Needs Chromium or Chrome for Testing (CHROMIUM=path): Chrome itself no longer takes --load-extension.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, writeFileSync } from "node:fs";
import http from "node:http";
import { homedir, tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const [, , base, shots] = process.argv;
const EXT = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "pi", "extension");
function find() {
  if (process.env.CHROMIUM) return process.env.CHROMIUM;
  const out = ["/usr/bin/chromium", "/usr/bin/chromium-browser"];
  for (const cache of [join(homedir(), "Library/Caches/ms-playwright"), join(homedir(), ".cache/ms-playwright")])
    if (existsSync(cache)) for (const d of readdirSync(cache).filter(d => /^chromium-\d+$/.test(d)).sort().reverse())
      out.push(join(cache, d, "chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"), join(cache, d, "chrome-linux64/chrome"), join(cache, d, "chrome-linux/chrome"));
  return out.find(existsSync);
}
const CHROME = find();
if (!CHROME) { console.log("SKIP no Chromium found"); process.exit(0); }

// ---- the stand-in apps, with a scrollbar at the right edge, as on Linux
const page = name => `<!DOCTYPE html><title>${name}</title><style>::-webkit-scrollbar { width: 15px; background: #999; } html { overflow-y: scroll; }</style><body style="margin:0;height:100vh;background:#cde;font:40px sans-serif">
<button id="edge" style="position:absolute;left:0;top:300px;width:60px;height:60px" onclick="clicks++">≡</button><h1 style="margin-left:90px">${name}</h1><login-box></login-box>
<script>var clicks = 0, moves = 0, sent = null; addEventListener("touchmove", () => moves++);
customElements.define("login-box", class extends HTMLElement { connectedCallback() { this.attachShadow({ mode: "open" }).innerHTML =
  '<form><input type="password" style="position:absolute;left:300px;top:600px;width:300px;height:50px"></form>';
  this.shadowRoot.querySelector("form").onsubmit = e => { e.preventDefault(); sent = this.shadowRoot.querySelector("input").value; }; } });
if (navigator.serviceWorker) navigator.serviceWorker.register("/sw.js").then(() => navigator.serviceWorker.ready).then(() => { window.sw = true; });
</script>`;
const SW = `addEventListener("install", e => { skipWaiting(); e.waitUntil(caches.open("a").then(c => c.add("/"))); }); addEventListener("activate", e => e.waitUntil(clients.claim()));
addEventListener("fetch", e => { if (e.request.mode === "navigate") e.respondWith(caches.match("/").then(r => r || fetch(e.request))); });`;
const app = http.createServer((q, r) => {
  const js = q.url === "/sw.js";
  r.writeHead(200, { "Content-Type": js ? "text/javascript" : "text/html; charset=utf-8", "X-Frame-Options": "SAMEORIGIN" });
  r.end(js ? SW : page(q.headers.host.split(":")[0]));
});
await new Promise(r => app.listen(0, "127.0.0.1", r));
const P = app.address().port;

// ---- the browser
const port = 9800 + Math.floor(Math.random() * 150);
const chrome = spawn(CHROME, ["--headless=new", "--no-sandbox", "--no-proxy-server", "--no-first-run", "--touch-events=enabled",
  "--host-resolver-rules=MAP *.test 127.0.0.1", `--load-extension=${EXT}`, `--remote-debugging-port=${port}`,
  "--window-size=1280,800", "--user-data-dir=" + mkdtempSync(join(tmpdir(), "chrome-")), "about:blank"], { stdio: "ignore" });
const done = code => { chrome.kill(); process.exit(code); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
let tab;
for (let i = 0; i < 80 && !tab; i++) { try { tab = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === "page"); } catch { } if (!tab) await sleep(250); }
if (!tab) { console.log("FAIL  Chromium didn't start"); done(1); }
const ws = new WebSocket(tab.webSocketDebuggerUrl);
await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map(), errors = [], inner = new Map();   // inner: sessions of the frames in other processes
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.method === "Runtime.exceptionThrown" && !m.sessionId) errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  if (m.method === "Target.attachedToTarget") inner.set(m.params.sessionId, m.params.targetInfo);
  if (m.method === "Target.targetInfoChanged") for (const [s, t] of inner) if (t.targetId === m.params.targetInfo.targetId) inner.set(s, m.params.targetInfo);
  if (m.method === "Target.detachedFromTarget") inner.delete(m.params.sessionId);
  if (pend.has(m.id)) { pend.get(m.id)(m.result); pend.delete(m.id); }
};
const send = (method, params = {}, sessionId) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params, sessionId })); });
const ev = async (x, s) => (await send("Runtime.evaluate", { expression: x, awaitPromise: true, returnByValue: true }, s))?.result?.value;
const inApp = async (host, x) => { for (const [s, t] of inner) if (t.type === "iframe" && t.url.includes(host)) return ev(x, s); };
const until = async (f, ms = 8000) => { for (let t = 0; t < ms; t += 100) { if (await f()) return true; await sleep(100); } return false; };
const touch = (type, x, y) => send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
const swipe = async (x1, y1, x2, y2) => { await touch("touchStart", x1, y1); for (let i = 1; i <= 8; i++) { await touch("touchMove", x1 + (x2 - x1) * i / 8, y1 + (y2 - y1) * i / 8); await sleep(16); } await touch("touchEnd"); await sleep(900); };
const tap = async (x, y) => { await touch("touchStart", x, y); await sleep(40); await touch("touchEnd"); await sleep(250); };
const mouse = (type, x, y, buttons = 1) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", buttons, clickCount: 1 });
const drag = async (x1, y1, x2, y2) => { await mouse("mousePressed", x1, y1); for (let i = 1; i <= 8; i++) { await mouse("mouseMoved", x1 + (x2 - x1) * i / 8, y1 + (y2 - y1) * i / 8); await sleep(16); } await mouse("mouseReleased", x2, y2, 0); await sleep(900); };
const key = async k => { const r = await ev(`(() => { const b = document.querySelector('.osk [data-k="${k}"]')?.getBoundingClientRect(); return b && [b.x + b.width / 2, b.y + b.height / 2]; })()`); if (!r) throw new Error("no key " + k); await tap(...r); };
let failed = 0;
const check = (name, ok, info = "") => { console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok || !info ? "" : "  (" + info + ")"}`); if (!ok) failed++; };
const shot = async name => { if (!shots) return; const { data } = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(join(shots, name + ".png"), Buffer.from(data, "base64")); };
const ready = () => ev(`document.querySelector(".app.in")?.classList.contains("ready") || false`);

try {
  await send("Runtime.enable");
  await send("Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: false, flatten: true });
  await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
  await send("Emulation.setTouchEmulationEnabled", { enabled: true });

  // Added on the board's own screen, with its keyboard.
  await send("Page.navigate", { url: base + "?page=settings" }); await sleep(2500);
  await ev(`settingsUI.open("apps"); true`); await sleep(300);
  const at = async q => ev(`(() => { const b = document.querySelector(${JSON.stringify(q)}).getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()`);
  await tap(...await at('[data-draft="name"]'));
  await shot("apps-settings-keyboard");
  for (const k of ["H", "a", "go"]) await key(k);
  for (const k of `app.test:${P}`) await key(k);
  await key("go");
  check("An app is added with the on-screen keyboard", await until(() => ev(`cfg.apps[0]?.name === "Ha" && cfg.apps[0].url === "http://app.test:${P}"`)), JSON.stringify(await ev(`cfg.apps`)));
  await ev(`fetch("api/settings", { method: "POST", headers: { "X-Board": "1" }, body: JSON.stringify({ apps: [...cfg.apps, { name: "Worker", url: "http://localhost:${P}" , icon: "chart" }, { name: "Gone", url: "http://gone.test:1" }] }) }).then(() => settingsUI.reload())`);
  await sleep(500);
  await shot("apps-settings");
  check("The extension answers", await until(() => ev(`embed.ok === true`)));

  // Swiping
  await ev(`goPage("weather", true); true`); await sleep(900);
  await swipe(900, 400, 500, 400);
  check("Swiping past Weather opens the first app", await ev(`appOf(page)?.name === "Ha"`), await ev(`page`));
  check("An app that refuses embedding loads", await until(ready));
  check("It's the app itself", (await inApp("app.test", `document.title`)) === "app.test");
  await shot("app");
  await tap(20, 330);
  check("A tap at the edge still reaches the app", (await inApp("app.test", `clicks`)) === 1);
  await swipe(640, 400, 300, 400);
  check("A swipe in the middle belongs to the app", await ev(`appOf(page)?.name === "Ha"`) && (await inApp("app.test", `moves`)) > 0);
  await swipe(1270, 400, 900, 400);
  check("A swipe from the right edge goes on to the next app", await ev(`appOf(page)?.name === "Worker"`), await ev(`page`));
  check("An app with a service worker loads", await until(ready) && await until(() => inApp("localhost", `window.sw`)));
  await ev(`dropApp(appOf(page).id); loadApp(appOf(page)); document.querySelector(".app[data-app='" + appOf(page).id + "']").classList.add("in"); true`);
  check("And again, answered by its service worker", await until(ready) && await until(() => inApp("localhost", `!!navigator.serviceWorker.controller`)));
  await swipe(10, 330, 400, 330);
  check("A swipe from the left edge goes back", await ev(`appOf(page)?.name === "Ha"`), await ev(`page`));
  check("A swipe isn't also a tap", (await inApp("app.test", `clicks`)) === 1);
  check("The app was kept loaded", await ready() && (await inApp("app.test", `moves`)) > 0);

  // The same with a touchscreen that acts as a mouse
  await mouse("mousePressed", 20, 330); await mouse("mouseReleased", 20, 330, 0); await sleep(200);
  check("As a mouse: a tap at the edge reaches the app", (await inApp("app.test", `clicks`)) === 2);
  await drag(1270, 400, 900, 400);
  check("As a mouse: a swipe from the right edge goes on", await ev(`appOf(page)?.name === "Worker"`), await ev(`page`)); await until(ready);
  await drag(10, 330, 40, 330); await sleep(200);
  check("As a mouse: a short drag does nothing", await ev(`appOf(page)?.name === "Worker"`) && (await inApp("localhost", `clicks`)) === 0);
  await drag(10, 330, 400, 330);
  check("As a mouse: a swipe from the left edge goes back", await ev(`appOf(page)?.name === "Ha"`), await ev(`page`));
  await drag(1255, 400, 900, 400);
  check("As a mouse: and from beside the scrollbar", await ev(`appOf(page)?.name === "Worker"`), await ev(`page`)); await until(ready);
  await drag(10, 330, 400, 330);
  await drag(1272, 200, 1275, 500);
  check("As a mouse: using the scrollbar isn't a swipe", await ev(`appOf(page)?.name === "Ha"`), await ev(`page`));
  await inApp("app.test", `scrollTo(0, 0)`);
  await drag(640, 795, 640, 400);
  check("As a mouse: a swipe up goes home", await ev(`page === "home"`), await ev(`page`));
  await ev(`goPage("app:" + cfg.apps[0].id, true); true`); await sleep(900);

  // Typing
  await tap(450, 625);
  check("A text box in the app brings up the keyboard", await until(() => ev(`!!document.querySelector(".osk")`)));
  await sleep(300); await shot("app-keyboard");
  for (const k of ["shift", "P", "a", "layer", "$", "layer", "z", "back", "1"]) await key(k);
  await key("go");
  check("Capitals, symbols and Enter get there", (await inApp("app.test", `sent`)) === "Pa$1", await inApp("app.test", `sent + "|" + document.querySelector("login-box").shadowRoot.querySelector("input").value`));
  await key("close");
  check("The keyboard goes away", await ev(`!document.querySelector(".osk") && !document.querySelector(".app.typing")`));

  // The board stays in charge
  await ev(`data.sessions = [{ id: "z", machine_id: "m", project: "p", state: "needs_you", kind: "question", since: Date.now() / 1000 - 60 }]; updateAlerts(); true`); await sleep(500);
  check("An alert shows over the app", await ev(`document.elementFromPoint(640, 140)?.closest("#alert") != null`));
  await shot("app-alert");
  await ev(`dismissed.add(alertKey); updateAlerts(); true`);
  await ev(`startSaver(); true`); await sleep(400);
  check("The screensaver covers the app", await ev(`document.elementFromPoint(640, 400)?.closest("#saver") != null`));
  await tap(640, 400); await sleep(800);
  check("Touching it goes back to the board", await ev(`page === "home" && !saverOn && !!document.elementFromPoint(640, 300)?.closest(".p-home")`));
  await swipe(400, 400, 900, 400);
  check("Swiping right from Home opens the last app", await ev(`appOf(page)?.name === "Gone"`), await ev(`page`));
  check("An app that isn't there says so", await until(() => ev(`/didn't open/.test(document.querySelector(".app.in .wait b")?.textContent || "")`), 12000));
  await shot("app-gone");
  check("At most two apps stay loaded", (await ev(`frames.size`)) <= 2, String(await ev(`frames.size`)));
  await swipe(400, 400, 900, 400);
  check("And can be swiped away", await ev(`appOf(page)?.name === "Worker"`), await ev(`page`)); await until(ready);
  await swipe(640, 795, 640, 400);
  check("A swipe up from the bottom edge goes home", await ev(`page === "home"`), await ev(`page`));
  await ev(`cfg.app_return = 0.02; goPage("app:" + cfg.apps[0].id, true); true`);
  check("An app nobody touches gives way to the board", await until(() => ev(`!isApp(page)`), 5000));
  await ev(`openMore(); true`); await sleep(200); await shot("apps-more");
  check("Apps are under More", (await ev(`document.querySelectorAll('[data-more^="app:"]').length`)) === 3);
  check("No script errors", errors.length === 0, errors.slice(0, 3).join(" | "));
} catch (e) { check("The test ran to the end", false, e.stack); }
done(failed ? 1 : 0);
