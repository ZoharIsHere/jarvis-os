// Renders HUD states against mock-core into screenshots/*.png (needs: mock core on :47800, vite on :5173).
import { chromium } from "playwright-core";
const BASE = "http://127.0.0.1:5173/", API = "http://127.0.0.1:47800";
const exe = process.env.CHROME || "/usr/bin/google-chrome";
const H = { "X-Jarvis-Token": "mock-token", "Content-Type": "application/json" };
const emit = (type, data = {}) => fetch(API + "/__mock/emit", { method: "POST", body: JSON.stringify({ type, data }) });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const only = process.argv.slice(2);
const want = (n) => !only.length || only.includes(n);

const browser = await chromium.launch({ executablePath: exe, args: ["--no-sandbox", "--force-device-scale-factor=2"] });
const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
page.on("pageerror", (e) => console.log("PAGEERROR", e.message));
page.on("console", (m) => m.type() === "error" && console.log("CONSOLE", m.text()));
const shot = async (n) => { await page.screenshot({ path: `screenshots/${n}.png` }); console.log("shot", n); };

if (want("boot")) { const p2 = await ctx.newPage(); await p2.goto(BASE); await sleep(1500); await p2.screenshot({ path: "screenshots/boot.png" }); console.log("shot boot"); await p2.close(); }
await page.goto(BASE + "?noboot=1"); await sleep(1800);
if (want("setup")) { await shot("setup"); }
for (const s of ["GEMINI_API_KEY", "NOTION_TOKEN"]) await fetch(API + "/setup/secret", { method: "POST", headers: H, body: JSON.stringify({ name: s, value: "x" }) });
await page.goto(BASE + "?noboot=1"); await sleep(1500);

if (want("idle")) await shot("idle");
if (want("chat")) {
  await page.fill("input", "Good morning, Jarvis"); await page.keyboard.press("Enter");
  await sleep(1500); await shot("thinking"); await sleep(3200); await shot("chat");
}
if (want("planner")) { await emit("ui.layout", { mode: "planner" }); await sleep(100); await page.click('.modes button:has-text("Plan")'); await sleep(2200); await shot("planner"); }
if (want("health")) { await page.click('.modes button:has-text("Health")'); await sleep(2200); await shot("health"); }
if (want("study")) { await page.click('.modes button:has-text("Study")'); await sleep(2200); await shot("study"); }
if (want("control")) { await page.click('.modes button:has-text("Control")'); await sleep(2000); await emit("gesture", { name: "PEACE", confidence: 0.92 }); await sleep(500); await shot("control"); }
if (want("focus")) { await page.click('.modes button:has-text("Focus")'); await sleep(2000); await shot("focus"); }
if (want("confirm")) {
  await page.click('.modes button:has-text("Plan")'); await sleep(1500);
  await emit("confirm.request", { id: "c1", tool: "files_delete", summary: "Delete 3 files from Downloads/old-installers?", risk: "high", args_preview: { path: "C:\\Users\\Zohar\\Downloads\\old-installers", count: 3, recycle_bin: true } });
  await sleep(2600); await shot("confirm");
}
if (want("brief")) {
  await page.reload(); await sleep(1200); await page.click('.modes button:has-text("Brief")'); await sleep(2800); await shot("brief");
  await page.evaluate(() => { document.querySelector(".brief").scrollTop = 1500; }); await sleep(400); await shot("brief-mid");
  await page.evaluate(() => { document.querySelector(".brief").scrollTop = 99999; }); await sleep(400); await shot("brief-end");
  await page.evaluate(() => { document.querySelector(".brief").scrollTop = 0; });
  await page.click('.brief .b-readbtn'); await sleep(600); await shot("article");
  await page.evaluate(() => { document.querySelector(".brief").scrollTop = 1400; }); await sleep(300); await shot("article-mid");
}
if (want("settings")) { await page.reload(); await sleep(1200); await page.click('button[aria-label="Settings"]'); await sleep(600); await shot("settings"); }
if (want("pair")) { await page.reload(); await sleep(1200); await page.click('button[aria-label="Pair phone"]'); await sleep(900); await shot("pair"); }
await browser.close();
