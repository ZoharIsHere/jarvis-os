import { Emitter, isTauri, sleep } from "./util";

export type CoreInfo = { port: number; token: string };
export type HudState = "idle" | "listening" | "thinking" | "speaking" | "alert";

export interface Panel {
  id: string; type: string; title?: string; span?: 1 | 2 | 3; rows?: number;
  data?: any; actions?: { id: string; label: string }[];
}
export interface Layout { mode: string; accent?: "cyan" | "amber" | "red"; panels: Panel[]; }
export interface ConfirmReq { id: string; tool: string; summary: string; risk: "medium" | "high"; args_preview?: any; }

export interface SecretStatus { name: string; label: string; help_url: string; set: boolean; required: boolean; kind?: string; }
export interface ConnectorStatus {
  id: string; name: string; ok: boolean; error?: string | null;
  kind?: string; fields?: { name: string; label: string; secret?: boolean }[];
}
export interface SetupStatus { secrets: SecretStatus[]; connectors: ConnectorStatus[]; }

type Events = {
  online: boolean;
  state: HudState;
  wake: { source: string };
  "assistant.delta": { text: string };
  "assistant.done": { text: string };
  "ui.layout": Layout;
  "confirm.request": ConfirmReq;
  toast: { level: string; text: string; action?: { type: "sso"; connector: string } };
  gesture: { name: string; confidence: number };
  transcript: { text: string; final: boolean };
  settings: Record<string, any>;
  "hud.dismiss": Record<string, never>;
  "user.echo": { text: string };
  "brief.ready": { issue?: number };
};

class Core extends Emitter<Events> {
  info: CoreInfo | null = null;
  online = false;
  private ws: WebSocket | null = null;
  private backoff = 500;
  private timer: number | undefined;
  private running = false;

  async resolveInfo(): Promise<CoreInfo> {
    if (isTauri()) {
      const { invoke } = await import("@tauri-apps/api/core");
      const { listen } = await import("@tauri-apps/api/event");
      const got = await invoke<CoreInfo | null>("get_core_info");
      if (!this.running) {
        this.running = true;
        // The sidecar can be restarted by the shell with a fresh token.
        listen<CoreInfo>("core-ready", (e) => { this.info = e.payload; this.reconnectNow(); });
        listen("core-exit", () => this.setOnline(false));
      }
      if (got) return got;
      return await new Promise<CoreInfo>((res) => {
        listen<CoreInfo>("core-ready", (e) => res(e.payload));
      });
    }
    const q = new URLSearchParams(location.search);
    this.running = true;
    return { port: Number(q.get("port") || 47800), token: q.get("token") || "mock-token" };
  }

  base() { return `http://127.0.0.1:${this.info!.port}`; }

  async api<T = any>(path: string, init: { method?: string; body?: unknown } = {}): Promise<{ ok: boolean; status: number; data: T | null }> {
    if (!this.info) return { ok: false, status: 0, data: null };
    try {
      const r = await fetch(this.base() + path, {
        method: init.method || (init.body !== undefined ? "POST" : "GET"),
        headers: { "X-Jarvis-Token": this.info.token, ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}) },
        body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
      });
      let data: any = null;
      try { data = await r.json(); } catch { /* empty body */ }
      return { ok: r.ok, status: r.status, data };
    } catch {
      return { ok: false, status: 0, data: null };
    }
  }

  async start() {
    this.info = await this.resolveInfo();
    this.connect();
  }

  private setOnline(v: boolean) {
    if (this.online === v) return;
    this.online = v;
    this.emit("online", v);
  }

  private reconnectNow() {
    this.backoff = 500;
    clearTimeout(this.timer);
    try { this.ws?.close(); } catch { /* */ }
    this.connect();
  }

  private connect() {
    if (!this.info) return;
    const ws = new WebSocket(`ws://127.0.0.1:${this.info.port}/ws`);
    this.ws = ws;
    ws.onopen = () => {
      ws.send(JSON.stringify({ type: "auth", token: this.info!.token }));
      this.backoff = 500;
      this.setOnline(true);
    };
    ws.onmessage = (ev) => {
      let m: { type: string; data?: any };
      try { m = JSON.parse(String(ev.data)); } catch { return; }
      if (m && typeof m.type === "string") this.emit(m.type as keyof Events, (m.data ?? {}) as never);
    };
    const lost = () => {
      if (this.ws !== ws) return;
      this.setOnline(false);
      this.ws = null;
      clearTimeout(this.timer);
      this.timer = window.setTimeout(() => this.connect(), this.backoff);
      this.backoff = Math.min(10_000, Math.round(this.backoff * 1.7));
    };
    ws.onclose = lost;
    ws.onerror = () => { try { ws.close(); } catch { /* */ } };
  }

  send(type: string, data: Record<string, unknown> = {}) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type, data }));
      return true;
    }
    return false;
  }

  say(text: string, source = "keyboard") { return this.send("user.say", { text, source }); }
  confirm(id: string, approved: boolean) { return this.send("confirm.response", { id, approved }); }
  uiEvent(panel_id: string, action: string, payload: Record<string, unknown> = {}) {
    return this.send("ui.event", { panel_id, action, payload });
  }
  setSetting(key: string, value: unknown) { return this.send("settings.set", { key, value }); }
}

export const core = new Core();
export { sleep };
