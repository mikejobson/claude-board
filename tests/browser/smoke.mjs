// Load the board in headless Chrome at the Pi's 1280x800 and check each page works, with
// no script errors. tests/test_browser.py starts a board with sample data and runs this.
//
//   node tests/browser/smoke.mjs http://127.0.0.1:PORT/ [screenshot folder]
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [, , base, shots] = process.argv;
const CHROME = process.env.CHROME || [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium", "/usr/bin/chromium-browser"].find(existsSync);
if (!CHROME) { console.log("SKIP no Chrome found"); process.exit(0); }

const port = 9400 + Math.floor(Math.random() * 400);
const chrome = spawn(CHROME, ["--headless=new", "--no-sandbox", "--no-proxy-server", "--hide-scrollbars",
  "--host-resolver-rules=MAP board.test 127.0.0.1",   // to open the board as another device would
  `--remote-debugging-port=${port}`,
  "--window-size=1280,800", "--user-data-dir=" + mkdtempSync(join(tmpdir(), "chrome-")), "about:blank"], { stdio: "ignore" });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let tabs;
for (let i = 0; i < 80 && !tabs; i++) { try { tabs = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { await sleep(250); } }
const ws = new WebSocket(tabs.find(t => t.type === "page").webSocketDebuggerUrl);
await new Promise(r => ws.onopen = r);
let id = 0; const pend = new Map(); const errors = [];
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  if (pend.has(m.id)) { pend.get(m.id)(m.result); pend.delete(m.id); }
};
const send = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async x => (await send("Runtime.evaluate", { expression: x, awaitPromise: true, returnByValue: true })).result?.value;
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });

let failed = 0;
const check = (name, ok, info = "") => { console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok || !info ? "" : "  (" + info + ")"}`); if (!ok) failed++; };
const shot = async name => { if (!shots) return; const { data } = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(join(shots, name + ".png"), Buffer.from(data, "base64")); };
const go = async (q, wait = 3000) => { await send("Page.navigate", { url: base + "?" + q }); await sleep(wait); };

await go("page=home&hold=1", 4000);
check("Five tabs", (await ev(`document.querySelectorAll(".tab").length`)) === 5);
check("Board data arrives", (await ev(`data.sessions.length`)) === 2);
const until = async (x, ms = 8000) => { for (let t = 0; t < ms; t += 250) { if (await ev(x)) return true; await sleep(250); } return false; };
check("Plan limits shown", await until(`document.querySelector("#lim-five_hour .v")?.textContent.startsWith("62%")`));
check("Needs-you alert shows", await ev(`document.getElementById("alert").classList.contains("show")`));
check("Critter in alert mood", (await ev(`document.getElementById("scene").dataset.mood`)) === "alert");
await shot("home");
for (const p of ["sessions", "usage", "status", "news", "weather"]) {
  await go(`page=${p}&hold=1`);
  check(`${p[0].toUpperCase() + p.slice(1)} page opens`, (await ev(`page`)) === p);
  await shot(p);
}
check("Session cards", (await ev(`document.querySelectorAll("#ss-grid .sc").length`)) === 2);
await go("page=settings&hold=1");
await ev(`settingsUI.open("check"); true`); await sleep(1500);
const ver = await ev(`document.querySelector(".set-ver b")?.textContent`);
check("Version shown in Settings", ver === process.env.BOARD_VERSION, ver);
await shot("settings-check");
await ev(`dismissed.add(alertKey); updateAlerts(); settingsUI.open("computers"); true`); await sleep(1200);
await ev(`document.querySelector('[data-pair="1"]')?.click(); true`);
check("Pairing shows a code and the install command", await until(`/^\\d{3} \\d{3}$/.test(document.querySelector(".set-code b")?.textContent || "")
  && (document.querySelector(".set-cmd")?.textContent || "").includes("/main/get.sh | bash -s -- --pair ")`));
await shot("settings-pair");
check("The ticker says a computer can pair", await until(`document.querySelector("#ticker .tk.in .tag")?.textContent === "Pairing"`));
await ev(`document.querySelector('[data-pair="0"]')?.click(); true`);
await go("page=home&hold=1");
await ev(`dismissed.add(alertKey); updateAlerts(); startSaver(); true`); await sleep(800);
check("Screensaver (an alert keeps it away until dismissed)", await ev(`saverOn`));
await shot("screensaver");
// Sleep, from the More menu.
const click = async (x, y) => { for (const type of ["mousePressed", "mouseReleased"]) await send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 }); await sleep(200); };
const sleepTap = async () => { await ev(`if (saverOn) stopSaver(); openMore(); true`); await sleep(400);
  const [x, y] = await ev(`(() => { const b = document.querySelector("[data-sleep]").getBoundingClientRect(); return [b.x + 40, b.y + b.height / 2]; })()`);
  await click(x, y); };
const screenOn = () => ev(`fetch("api/board?v=0").then(r => r.json()).then(b => b.screen.on)`);
await ev(`openMore(); true`); await sleep(300); await shot("more"); await ev(`closeMore(); true`);
await sleepTap();
check("Sleep turns the screen off", await until(`screenOff && saverOn`) && (await screenOn()) === false);
await ev(`data.usage.active_sessions = 1; checkSaver(); data.sessions = [{ id: "d", machine_id: "m", project: "p", state: "done", since: Date.now() / 1000, turn_secs: 9999 }]; updateAlerts(); true`);
check("Busy or finished sessions don't wake it", await ev(`screenOff && saverOn`));
await send("Page.reload"); await sleep(2500);
await ev(`dismissed.add(alertKey); updateAlerts(); true`);
await sleepTap(); await sleep(1000);
await click(640, 400);
check("A tap wakes it, on Home", await until(`!screenOff && !saverOn && page === "home"`) && (await until(`!document.body.classList.contains("dark")`)) && (await screenOn()) === true);
await sleepTap();
await ev(`data.sessions = [{ id: "n", machine_id: "m", project: "p", state: "needs_you", kind: "question", since: Date.now() / 1000 - 60 }]; updateAlerts(); window.woke = !screenOff && !saverOn && document.getElementById("alert").classList.contains("show"); true`);
check("Claude needing you wakes it", await ev(`window.woke`));   // looked at straight away: the board's next update replaces the sessions
await ev(`dismissed.add(alertKey); updateAlerts(); data.sessions = []; sleepNow(); true`); await sleep(300);
await send("Page.reload"); await sleep(1200);
check("It's still asleep after a reload, unless Claude needs you", await ev(`!!asleep || !!alertKey`));
await ev(`if (saverOn) stopSaver(); true`);
// A window bigger than the screen, as a monitor that reconnects can leave it: everything stays on the screen.
await send("Emulation.setDeviceMetricsOverride", { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false });
await ev(`openMore(); showUsage(); document.getElementById("alert").className = "alert show"; BoardKeys.open({ key() {} }); true`); await sleep(500);
const out = await ev(`["#moremenu", "#sheet", "#overlay", "#alert", "#night", ".osk"].filter(q => { const b = document.querySelector(q).getBoundingClientRect(); return !b.width || b.left < 0 || b.top < 0 || b.right > 1280 || b.bottom > 800; }).join(" ")`);
check("Menus, dialogs and alerts stay on the screen in a bigger window", out === "", out);
await ev(`BoardKeys.close(); closeMore(); closeSheet(); updateAlerts(); true`);
// The settings from another computer, with the PIN, in a desktop-sized window.
const remote = base.replace("127.0.0.1", "board.test") + "settings";
await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
await send("Page.navigate", { url: remote }); await sleep(1500);
await ev(`document.getElementById("pin").value = ${JSON.stringify(process.env.BOARD_PIN)}; document.querySelector("#gate button").click(); true`);
check("Remote settings open with the PIN, laid out for a desktop", await until(`!!document.querySelector("#ui.set-paged .set-nav")`));
await ev(`document.querySelector('[data-nav="computers"]').click(); true`); await sleep(800);
await ev(`document.querySelector('[data-pair="1"]').click(); true`);
check("Pairing from another computer gives a command with the code in it",
  await until(`/--pair \\S+ --code \\d{6}$/.test(document.querySelector("[data-copy]")?.dataset.copy || "")`));
await shot("remote-pairing");
const code = (await ev(`document.querySelector("[data-copy]").dataset.copy`)).split(" ").pop();
await fetch(base + "api/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code, name: "Desk" }) });
check("The page notices the computer has paired", await until(`/Paired Desk/.test(document.querySelector("#ui .set-msg")?.textContent || "")`, 10000));
check("No script errors", errors.length === 0, errors.slice(0, 3).join(" | "));
chrome.kill();
process.exit(failed ? 1 : 0);
