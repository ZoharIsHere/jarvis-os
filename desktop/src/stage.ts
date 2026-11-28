import { h, reducedMotion } from "./util";
import { Reactor } from "./reactor";
import type { HudState, Layout, Panel } from "./core";
import { buildPanel, type PanelCtx } from "./panels";
import { normalizeLayout } from "./layouts";

const STATE_LABEL: Record<HudState, string> = { idle: "Standing by", listening: "Listening", thinking: "Processing", speaking: "Responding", alert: "Alert" };

export class Stage {
  el: HTMLElement; reactor = new Reactor(); grid = h("div", { class: "grid" }); rail = h("div", { class: "rail" });
  label = h("div", { class: "rlabel" }); layout: Layout = { mode: "chat", panels: [] };
  private gestureFns: ((g: { name: string; confidence: number }) => void)[] = [];
  private lastGesture: { name: string; confidence: number } | null = null;
  private current = new Map<string, { el: HTMLElement; sig: string }>();
  private resizeT = 0;

  constructor() {
    this.el = h("main", { class: "stage", "data-view": "hero" });
    const big = h("span", { class: "big", text: "J.A.R.V.I.S" });
    this.label.append(big, h("span", { class: "mono", id: "rstate", text: STATE_LABEL.idle }));
    this.el.append(
      h("div", { class: "ruler l" }), h("div", { class: "ruler r" }),
      h("div", { class: "corner tl" }), h("div", { class: "corner tr" }), h("div", { class: "corner bl" }), h("div", { class: "corner br" }),
      this.reactor.el, this.label, this.rail, this.grid,
    );
    const set = (sel: string, t: string) => ((this.el.querySelector(sel) as HTMLElement).innerHTML = t);
    set(".corner.tl", "SYS · 0x7F3A<br>NET · LOOPBACK 127.0.0.1");
    set(".corner.tr", "CORE · LINKED<br>CHANNEL · ENCRYPTED");
    set(".corner.bl", "LAT 31.97 · LON 34.77<br>RISHON LEZION");
    set(".corner.br", "BUILD · 0.1.0<br>HUD · MARK I");
    window.addEventListener("resize", () => { this.el.classList.add("noanim"); this.place(); clearTimeout(this.resizeT); this.resizeT = window.setTimeout(() => this.el.classList.remove("noanim"), 120); });
  }

  get view(): "hero" | "docked" { return this.el.dataset.view as "hero" | "docked"; }

  /** Centre of reactor in stage coordinates. */
  center(): { x: number; y: number; size: number } {
    const W = this.el.clientWidth, H = this.el.clientHeight;
    if (this.view === "hero") { const size = Math.max(240, Math.min(410, H * 0.58, W * 0.6)); return { x: W / 2, y: 18 + size / 2, size }; }
    return { x: (352 - 20) / 2, y: 18 + 118, size: 236 };
  }

  place() {
    const c = this.center(), sc = c.size / 440;
    this.reactor.el.style.transform = `translate3d(${c.x - c.size / 2}px, ${c.y - c.size / 2}px, 0) scale(${sc})`;
    this.label.style.cssText = `position:absolute;left:0;top:0;z-index:1;transform:translate3d(${c.x}px, ${c.y + c.size / 2 + 6}px, 0) translateX(-50%);`;
    const rail = this.rail;
    if (this.view === "hero") rail.style.top = `${c.y + c.size / 2 + 46}px`;
    else rail.style.top = "";
    (this.rail.style as any).height = "";
  }

  setState(st: HudState) {
    this.reactor.setState(st);
    (this.label.querySelector("#rstate") as HTMLElement).textContent = STATE_LABEL[st];
  }

  setLayout(raw: unknown) {
    const lay = normalizeLayout(raw);
    this.layout = lay;
    document.documentElement.removeAttribute("data-accent");
    if (lay.accent && lay.accent !== "cyan") document.documentElement.dataset.accent = lay.accent;
    this.reactor.setAccent(lay.accent === "red");
    const wasView = this.view;
    this.el.dataset.view = lay.panels.length ? "docked" : "hero";
    this.place();
    this.renderPanels(lay.panels, wasView !== this.view);
  }

  gesture(g: { name: string; confidence: number }) { this.lastGesture = g; this.gestureFns.forEach((f) => f(g)); }

  private renderPanels(panels: Panel[], viewChanged: boolean) {
    this.gestureFns = [];
    const ctx: PanelCtx = { onGesture: (fn) => this.gestureFns.push(fn), lastGesture: this.lastGesture };
    const next = new Map<string, { el: HTMLElement; sig: string }>();
    const fresh: HTMLElement[] = [];
    panels.forEach((p, i) => {
      const sig = JSON.stringify([p.type, p.title, p.span, p.rows, p.data, p.actions]);
      const old = this.current.get(p.id);
      if (old && old.sig === sig && !viewChanged) {
        // keep node, but refresh its index label
        (old.el.querySelector(".idx") as HTMLElement).textContent = "P" + (i + 1);
        next.set(p.id, old); return;
      }
      const el = buildPanel(p, i, ctx);
      next.set(p.id, { el, sig });
      if (old && !viewChanged) { el.dataset.updated = "1"; } else fresh.push(el);
    });
    this.grid.replaceChildren(...[...next.values()].map((v) => v.el));
    this.current = next;
    // Animate: new panels erupt from the reactor core, staggered.
    const c = this.center(); const sr = this.el.getBoundingClientRect();
    const rcx = sr.left + c.x, rcy = sr.top + c.y;
    if (reducedMotion()) return;
    fresh.forEach((el, i) => {
      const r = el.getBoundingClientRect();
      const dx = rcx - (r.left + r.width / 2), dy = rcy - (r.top + r.height / 2);
      el.animate([
        { transform: `translate3d(${dx}px,${dy}px,0) scale(.12)`, opacity: 0 },
        { transform: "translate3d(0,0,0) scale(1)", opacity: 1 },
      ], { duration: 760, delay: 90 + i * 85, easing: "cubic-bezier(.16,.84,.24,1)", fill: "backwards" });
    });
    this.grid.querySelectorAll<HTMLElement>("[data-updated]").forEach((el) => {
      el.removeAttribute("data-updated");
      el.animate([{ opacity: 0.2 }, { opacity: 1 }], { duration: 420, easing: "ease-out" });
    });
  }
}
