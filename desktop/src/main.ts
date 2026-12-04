import "@fontsource/rajdhani/latin-400.css";
import "@fontsource/rajdhani/latin-500.css";
import "@fontsource/rajdhani/latin-600.css";
import "@fontsource/rajdhani/latin-700.css";
import "@fontsource/chakra-petch/latin-400.css";
import "@fontsource/chakra-petch/latin-500.css";
import "@fontsource/chakra-petch/latin-600.css";
import "@fontsource/jetbrains-mono/latin-400.css";
import "./styles.css";

import { h, isTauri, pad2 } from "./util";
import { core, type HudState } from "./core";
import { Stage } from "./stage";
import { Convo } from "./convo";
import { DEFAULTS, MODES, MODE_LABEL } from "./layouts";
import { ConfirmQueue } from "./views/confirm";
import { playBoot } from "./views/boot";
import { fetchSetup, needsSetup, openSetup, startSso } from "./views/setup";
import { openPair } from "./views/pair";
import { openSettings, loadSettings, saveSettings, applyLocal, type Settings } from "./views/settings";
import { press } from "./ui";
import { BriefView } from "./views/brief";

const app = document.getElementById("app")!;
const settings: Settings = loadSettings();
let state: HudState = "idle";
let visible = !isTauri();
let setupOpen = false;

// ------------------------------------------------------------------ shell
const bg = h("div", { class: "bg" });
const stage = new Stage();
const convo = new Convo();
stage.rail.append(convo.el);
const brief = new BriefView(stage.el);
/** Every layout change goes through here so the full morning brief overlays the stage in briefing mode. */
function applyLayout(l: unknown) {
  stage.setLayout(l);
  if (stage.layout.mode === "briefing") brief.show(); else brief.hide();
}
convo.onBeat = () => stage.reactor.pulse();

const icon = (d: string) => { const b = h("button", { class: "ibtn" }); b.innerHTML = `<svg viewBox="0 0 16 16"><path d="${d}"/></svg>`; return b; };
const modeBtns = new Map<string, HTMLButtonElement>();
const modes = h("nav", { class: "modes", "aria-label": "Mode" });
MODES.forEach((m) => {
  const b = h("button", { text: MODE_LABEL[m], "aria-current": String(m === "chat") }); press(b);
  b.onclick = () => selectMode(m); modeBtns.set(m, b); modes.append(b);
});
const linkLight = h("span", { class: "light off" }), linkTxt = h("span", { class: "mono", text: "Link" });
const clock = h("div", { class: "clock", text: "--:--" });
const pin = icon("M8 1.5v6M5 7.5h6M6 7.5l-1 5h6l-1-5M8 12.5v2.5");
pin.title = "Always on top"; pin.setAttribute("aria-pressed", String(settings.always_on_top)); pin.setAttribute("aria-label", "Always on top");
const gear = icon("M8 5.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6zM8 1l1 2 2.2.6 1.9-1.1 1.1 1.9-1.1 1.9.6 2.2 2 1-2 1-.6 2.2 1.1 1.9-1.1 1.9-1.9-1.1L9 15l-1 2-1-2-2.2-.6-1.9 1.1L1.8 15l1.1-1.9L2.3 11 .3 10l2-1 .6-2.2L1.8 4.9 2.9 3l1.9 1.1L7 3.5z");
gear.innerHTML = `<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="2.4"/><path d="M8 1.5v2M8 12.5v2M1.5 8h2M12.5 8h2M3.4 3.4l1.4 1.4M11.2 11.2l1.4 1.4M3.4 12.6l1.4-1.4M11.2 4.8l1.4-1.4"/></svg>`;
gear.title = "Settings"; gear.setAttribute("aria-label", "Settings");
const phone = icon("M5 1.5h6a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-11a1 1 0 0 1 1-1zM7 12.5h2");
phone.title = "Pair phone"; phone.setAttribute("aria-label", "Pair phone");
const hide = icon("M3 8h10"); hide.title = "Hide to tray"; hide.setAttribute("aria-label", "Hide to tray");
const bar = h("header", { class: "bar" },
  h("div", { class: "brand" }, h("b", { text: "JARVIS" }), h("span", { class: "mono", text: "OS 0.1" })),
  modes, h("div", { class: "spacer" }),
  h("div", { class: "stat" }, linkLight, linkTxt), clock, pin, phone, gear, hide);

const input = h("input", { type: "text", placeholder: "Speak or type a command", autocomplete: "off", spellcheck: "false", "aria-label": "Command" });
const micLight = h("div", { class: "ring" }), micTxt = h("span", { class: "mono", text: "Mic" });
const mic = h("div", { class: "mic off", title: "Microphone state" }, micLight, micTxt);
const gind = h("div", { class: "gind", text: "Gesture · —" });
const cmd = h("footer", { class: "cmd" }, h("span", { class: "pr", text: "›" }), input, mic, gind, h("span", { class: "kbd", text: "↵ SEND" }));
const toasts = h("div", { class: "toasts", "aria-live": "polite" });
app.append(bg, bar, stage.el, cmd, toasts);

// ------------------------------------------------------------------ helpers
async function tauriInvoke(cmd: string, args?: Record<string, unknown>) {
  if (!isTauri()) return;
  const { invoke } = await import("@tauri-apps/api/core"); await invoke(cmd, args);
}
const showWindow = () => { tauriInvoke("show_window"); };

function toast(level: string, text: string, action?: { type: "sso"; connector: string }) {
  const t = h("div", { class: `toast ${level}` }, h("span", { class: "mono", text: level.toUpperCase() }), h("span", { dir: "auto", text }));
  if (action?.type === "sso") {
    t.style.cursor = "pointer"; t.setAttribute("role", "button");
    t.addEventListener("click", () => { t.remove(); showWindow(); startSso(action.connector); });
  }
  toasts.append(t);
  while (toasts.children.length > 4) toasts.firstElementChild?.remove();
  setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 400); }, action ? 30000 : 5200);
}

function setState(st: HudState) {
  state = st; stage.setState(st);
  mic.classList.toggle("live", st === "listening");
  mic.classList.toggle("off", !settings.voice_enabled && !settings.wake_word_enabled && st !== "listening");
  micTxt.textContent = st === "listening" ? "Listening" : settings.wake_word_enabled ? "Wake word" : "Mic off";
}

function selectMode(m: string) {
  modeBtns.forEach((b, k) => b.setAttribute("aria-current", String(k === m)));
  applyLayout(DEFAULTS[m] ?? DEFAULTS.chat);
  core.uiEvent("_system", "mode.request", { mode: m });
}

function updateClock() { const d = new Date(); clock.textContent = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`; }

// ------------------------------------------------------------------ confirms
const confirms = new ConfirmQueue(app, showWindow, (alert) => { if (alert) setState("alert"); else if (state === "alert") setState("idle"); });

// ------------------------------------------------------------------ input
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && input.value.trim()) {
    const t = input.value.trim(); input.value = "";
    convo.userLine(t); core.say(t, "keyboard");
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && document.activeElement === document.body) { e.preventDefault(); input.focus(); }
  if (e.key === "Escape" && document.activeElement === input) input.blur();
});

// ------------------------------------------------------------------ settings
function pushSetting(k: keyof Settings, v: unknown) {
  (settings as any)[k] = v; saveSettings(settings);
  if (k === "always_on_top") { pin.setAttribute("aria-pressed", String(!!v)); }
  if (k === "always_on_top" || k === "autostart") applyLocal(k, v);
  else core.setSetting(k, v);
  if (k === "wake_word_enabled" || k === "voice_enabled") setState(state);
}
const openSettingsUI = () => openSettings(app, settings, pushSetting, { setup: () => openSetupUI(true), pair: () => openPair(app) });
gear.onclick = openSettingsUI;
phone.onclick = () => openPair(app);
hide.onclick = () => tauriInvoke("hide_window");
pin.onclick = () => pushSetting("always_on_top", !settings.always_on_top);

async function openSetupUI(force = false) {
  if (setupOpen) return;
  if (force) toast("info", "Checking connections…");
  const st = await fetchSetup();
  if (!st) { if (force) toast("warn", "Core is not responding to setup requests."); return; }
  if (!force && !needsSetup(st)) return;
  setupOpen = true;
  openSetup(app, st, () => { setupOpen = false; localStorage.setItem("jarvis.setupSeen", "1"); });
}

// ------------------------------------------------------------------ core events
core.on("online", (on) => {
  linkLight.className = "light " + (on ? "on" : "bad pulse"); linkTxt.textContent = on ? "Linked" : "Offline";
  app.classList.toggle("offline", !on);
  if (on) {
    core.api<Record<string, any>>("/settings").then((r) => { if (r.ok && r.data) applySettings(r.data); });
    openSetupUI(false);
    core.send("ui.event", { panel_id: "_system", action: "hud.ready", payload: {} });
  }
});
function applySettings(d: Record<string, any>) {
  for (const k of Object.keys(d)) if (k in settings && k !== "always_on_top" && k !== "autostart") (settings as any)[k] = d[k];
  saveSettings(settings); setState(state);
}
core.on("settings", applySettings);
core.on("state", (d) => { const v = (d as any).value as HudState; if (v) setState(confirmsActive() ? "alert" : v); });
const confirmsActive = () => !!document.querySelector(".ov.cf");
core.on("wake", (d) => { showWindow(); if ((d as any).source === "voice") setState("listening"); input.focus({ preventScroll: true }); });
core.on("hud.dismiss", () => { tauriInvoke("hide_window"); });
core.on("assistant.delta", (d) => convo.delta((d as any).text ?? ""));
core.on("assistant.done", (d) => convo.done((d as any).text ?? ""));
core.on("brief.ready", () => { if (brief.active) brief.refresh(); });
core.on("ui.layout", (l) => { applyLayout(l); const m = (l as any).mode; modeBtns.forEach((b, k) => b.setAttribute("aria-current", String(k === m))); });
core.on("confirm.request", (r) => confirms.push(r));
core.on("toast", (t) => toast(t.level || "info", t.text, t.action));
core.on("transcript", (t) => { convo.transcript(t.text, t.final); if (t.final && t.text) convo.userLine(t.text); });
core.on("gesture", (g) => {
  stage.gesture(g);
  gind.textContent = `Gesture · ${g.name} ${Math.round(g.confidence * 100)}`; gind.classList.add("hot");
  clearTimeout((gind as any)._t); (gind as any)._t = setTimeout(() => { gind.textContent = "Gesture · —"; gind.classList.remove("hot"); }, 2200);
});

// ------------------------------------------------------------------ Tauri events
async function wireTauri() {
  if (!isTauri()) return;
  const { listen } = await import("@tauri-apps/api/event");
  listen<string>("hotkey", (e) => {
    if (e.payload === "wake") { core.send("ui.event", { panel_id: "_system", action: "wake", payload: { source: "hotkey" } }); input.focus({ preventScroll: true }); }
  });
  // Kill switch and tray Arm/Disarm are performed by the Rust shell over authenticated HTTP (not the websocket);
  // it reports the outcome here.
  listen<{ ok: boolean; armed: boolean; error?: string | null }>("kill-switch", (e) => {
    const { ok, armed, error } = e.payload;
    if (!ok) { toast("error", `${armed ? "Arm" : "KILL SWITCH"} FAILED: ${error ?? "core unreachable"}. Quit JARVIS from the tray if needed.`); return; }
    localStorage.setItem("jarvis.armed", armed ? "1" : "0");
    if (!armed) pushSetting("gauntlet_armed", false);
    toast(armed ? "info" : "warn", armed ? "Armed." : "Kill switch: hands, gauntlet and phone link disarmed.");
  });
  listen<string>("tray", (e) => {
    if (e.payload === "pair") openPair(app);
    if (e.payload === "settings") openSettingsUI();
  });
  listen<boolean>("hud-visibility", (e) => setVisible(e.payload));
}

// ------------------------------------------------------------------ idle discipline
let clockTimer = 0;
function setVisible(v: boolean) {
  if (v === visible && app.classList.contains("paused") === !v) return;
  visible = v;
  app.classList.toggle("paused", !v);
  if (!v) { stage.reactor.pause(); convo.flush(); clearInterval(clockTimer); }
  else { stage.reactor.resume(); updateClock(); clockTimer = window.setInterval(updateClock, 15000); maybeBoot(); stage.place(); }
}
if (!isTauri()) document.addEventListener("visibilitychange", () => setVisible(document.visibilityState === "visible"));

// ------------------------------------------------------------------ boot sequence (first open of the day)
let booted = false;
async function maybeBoot() {
  if (booted) return; booted = true;
  const today = new Date().toDateString();
  if (localStorage.getItem("jarvis.bootDay") === today) { core.send("ui.event", { panel_id: "_system", action: "wake", payload: { source: "open" } }); return; }
  localStorage.setItem("jarvis.bootDay", today);
  await playBoot(app);
  core.send("ui.event", { panel_id: "_system", action: "wake", payload: { source: "open" } });
}

// ------------------------------------------------------------------ go
(async function start() {
  stage.setLayout(DEFAULTS.chat); setState("idle"); stage.place();
  updateClock(); wireTauri();
  const q = new URLSearchParams(location.search);
  if (q.get("noboot")) { booted = true; }
  if (isTauri()) {
    const { invoke } = await import("@tauri-apps/api/core");
    const v = await invoke<boolean>("hud_visible");
    visible = !v; setVisible(v);
  } else { clockTimer = window.setInterval(updateClock, 15000); maybeBoot(); }
  await core.start();
  if (!isTauri() && q.get("setup") === "1") openSetupUI(true);
  if (q.get("mode")) selectMode(q.get("mode")!);
})();
