import { h, s } from "../util";
import { core, type ConfirmReq } from "../core";
import { press } from "../ui";

const TIMEOUT = 60;

/** Queue of confirmation requests; shows one prominent frame at a time. Auto-deny at 60 s. */
export class ConfirmQueue {
  private q: ConfirmReq[] = [];
  private active: { id: string; el: HTMLElement; timer: number } | null = null;
  constructor(private root: HTMLElement, private onShow: () => void, private onState: (alert: boolean) => void) {}

  push(r: ConfirmReq) {
    if (this.active?.id === r.id || this.q.some((x) => x.id === r.id)) return;
    this.q.push(r); this.onShow(); this.next();
  }

  /** Core has already decided (timeout/cancel on its side). */
  dropById(id: string) { if (this.active?.id === id) this.finish(false, false); }

  private next() {
    if (this.active || !this.q.length) { this.onState(!!this.active); return; }
    const r = this.q.shift()!;
    const high = r.risk === "high";
    const ov = h("div", { class: "ov cf", role: "alertdialog", "aria-label": "Authorization required" });
    const sheet = h("div", { class: `sheet cfs ${high ? "high" : ""}`, style: "max-width:600px" });
    sheet.append(h("div", { class: "sh" }, h("h2", { text: "Authorization required" }), h("span", { class: "mono x", text: `RISK · ${high ? "HIGH" : "MEDIUM"}${this.q.length ? ` · +${this.q.length} QUEUED` : ""}` })));
    sheet.append(h("div", { class: "stripe" }));
    sheet.append(h("div", { class: "mono tool", text: `TOOL · ${r.tool}` }));
    sheet.append(h("div", { class: "sum", dir: "auto", text: r.summary }));
    const prev = r.args_preview;
    if (prev !== undefined && prev !== null && prev !== "") {
      const args = h("div", { class: "args kv" });
      if (typeof prev === "object") for (const [k, v] of Object.entries(prev)) args.append(h("div", {}, h("b", { text: k + " " }), String(typeof v === "object" ? JSON.stringify(v) : v).slice(0, 400)));
      else args.append(String(prev).slice(0, 1200));
      sheet.append(args);
    }
    // 60 tick countdown ring
    const cd = h("div", { class: "cdown" });
    const svg = s("svg", { viewBox: "-40 -40 80 80", stroke: "currentColor", style: "color:var(--c)" });
    const ticks: SVGElement[] = [];
    for (let i = 0; i < 60; i++) {
      const a = (i / 60) * Math.PI * 2, r1 = 38, r2 = i % 5 === 0 ? 31 : 34;
      const t = s("path", { d: `M${(Math.sin(a) * r1).toFixed(2)} ${(-Math.cos(a) * r1).toFixed(2)}L${(Math.sin(a) * r2).toFixed(2)} ${(-Math.cos(a) * r2).toFixed(2)}`, "stroke-width": 1.4 });
      ticks.push(t); svg.append(t);
    }
    const num = h("b", { text: String(TIMEOUT) });
    cd.append(svg, num);
    const deny = h("button", { class: "btn big go", text: "Deny" }), ok = h("button", { class: "btn big", text: "Approve" });
    press(deny); press(ok);
    const acts = h("div", { class: "acts" }, cd, ok, deny);
    sheet.append(acts); ov.append(sheet); this.root.append(ov);
    deny.focus();

    let left = TIMEOUT;
    const timer = window.setInterval(() => {
      left -= 1; num.textContent = String(Math.max(0, left));
      const lit = Math.max(0, left);
      ticks.forEach((t, i) => (t.style.opacity = i < lit ? "1" : ".15"));
      if (left <= 10) num.style.color = "var(--red)";
      if (left <= 0) this.finish(false, true);
    }, 1000);
    this.active = { id: r.id, el: ov, timer };
    deny.onclick = () => this.finish(false, true);
    ok.onclick = () => this.finish(true, true);
    ov.addEventListener("keydown", (e) => { if (e.key === "Escape") this.finish(false, true); });
    this.onState(true);
  }

  private finish(approved: boolean, send: boolean) {
    const a = this.active; if (!a) return;
    clearInterval(a.timer); if (send) core.confirm(a.id, approved);
    a.el.style.transition = "opacity .25s"; a.el.style.opacity = "0";
    setTimeout(() => a.el.remove(), 250);
    this.active = null; this.next();
  }
}
