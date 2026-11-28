import { h, isTauri } from "../util";
import { core } from "../core";
import { press } from "../ui";

export interface Settings { local_model: string; voice_enabled: boolean; gauntlet_armed: boolean; wake_word_enabled: boolean; always_on_top: boolean; autostart: boolean; }
export const DEFAULT_SETTINGS: Settings = { local_model: "qwen3:4b", voice_enabled: true, gauntlet_armed: false, wake_word_enabled: true, always_on_top: false, autostart: true };

export function loadSettings(): Settings {
  try { return { ...DEFAULT_SETTINGS, ...JSON.parse(localStorage.getItem("jarvis.settings") || "{}") }; } catch { return { ...DEFAULT_SETTINGS }; }
}
export function saveSettings(s: Settings) { localStorage.setItem("jarvis.settings", JSON.stringify(s)); }

export async function applyLocal(key: keyof Settings, value: unknown) {
  if (!isTauri()) return;
  if (key === "always_on_top") { const { invoke } = await import("@tauri-apps/api/core"); await invoke("set_always_on_top", { on: !!value }); }
  if (key === "autostart") {
    const m = await import("@tauri-apps/plugin-autostart");
    try { if (value) await m.enable(); else await m.disable(); } catch { /* ignore */ }
  }
}

export function openSettings(root: HTMLElement, st: Settings, onChange: (k: keyof Settings, v: any) => void, actions: { setup: () => void; pair: () => void }) {
  const ov = h("div", { class: "ov", role: "dialog", "aria-label": "Settings" });
  const sheet = h("div", { class: "sheet" });
  const close = h("button", { class: "btn sm x", text: "Close" }); press(close);
  sheet.append(h("div", { class: "sh" }, h("h2", { text: "Settings" }), close));
  const shut = () => { ov.remove(); window.removeEventListener("keydown", esc); };
  const esc = (e: KeyboardEvent) => { if (e.key === "Escape") shut(); };
  window.addEventListener("keydown", esc); close.onclick = shut; ov.addEventListener("pointerdown", (e) => { if (e.target === ov) shut(); });

  const sw = (key: keyof Settings, title: string, sub: string) => {
    const b = h("button", { class: "sw", role: "switch", "aria-checked": String(!!st[key]), "aria-label": title });
    b.onclick = () => { const v = b.getAttribute("aria-checked") !== "true"; b.setAttribute("aria-checked", String(v)); (st as any)[key] = v; onChange(key, v); };
    return h("div", { class: "row" }, h("div", { class: "lbl" }, h("b", { text: title }), h("span", { text: sub })), b);
  };
  const model = h("input", { value: st.local_model, spellcheck: "false", "aria-label": "Local model" });
  model.addEventListener("change", () => { const v = model.value.trim(); if (v) { st.local_model = v; onChange("local_model", v); } });
  sheet.append(
    h("div", { class: "row" }, h("div", { class: "lbl" }, h("b", { text: "Local model" }), h("span", { text: "Ollama model used for private and offline turns" })), h("label", { class: "field model" }, model)),
    sw("voice_enabled", "Voice", "Speak answers aloud"),
    sw("wake_word_enabled", "Wake word", "Listen for “Jarvis” (microphone active while on)"),
    sw("gauntlet_armed", "Gauntlet armed", "Camera on and finger gestures active; off by default"),
    sw("always_on_top", "Always on top", "Keep the HUD above other windows"),
    sw("autostart", "Start with Windows", "Launch hidden in the tray at sign-in"),
  );
  const a = h("button", { class: "btn", text: "Connections" }), b = h("button", { class: "btn", text: "Pair phone" });
  press(a); press(b); a.onclick = () => { shut(); actions.setup(); }; b.onclick = () => { shut(); actions.pair(); };
  sheet.append(h("div", { style: "display:flex;gap:12px;margin-top:22px" }, a, b));
  ov.append(sheet); root.append(ov);
}
void core;
