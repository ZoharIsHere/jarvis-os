import { h, s, reducedMotion } from "./util";
import type { HudState } from "./core";

const rad = (d: number) => (d * Math.PI) / 180;
const pt = (r: number, deg: number): [number, number] => [r * Math.sin(rad(deg)), -r * Math.cos(rad(deg))];
const f = (n: number) => n.toFixed(2);
function arc(r: number, a0: number, a1: number) {
  const [x0, y0] = pt(r, a0), [x1, y1] = pt(r, a1);
  return `M${f(x0)} ${f(y0)}A${r} ${r} 0 ${a1 - a0 > 180 ? 1 : 0} 1 ${f(x1)} ${f(y1)}`;
}
function ticks(r: number, n: number, len: number, every = 0, longLen = len * 2): string {
  let d = "";
  for (let i = 0; i < n; i++) {
    const a = (360 / n) * i, L = every && i % every === 0 ? longLen : len;
    const [x0, y0] = pt(r, a), [x1, y1] = pt(r - L, a);
    d += `M${f(x0)} ${f(y0)}L${f(x1)} ${f(y1)}`;
  }
  return d;
}
function ringSvg(): SVGSVGElement {
  return s("svg", { class: "ring", viewBox: "-200 -200 400 400" });
}

interface RingDef { dir: 1 | -1; dur: number; build: (g: SVGSVGElement) => void; think: number; }

const RINGS: RingDef[] = [
  { dir: 1, dur: 260, think: -2.2, build: (g) => {
      g.append(s("circle", { r: 197, opacity: .5 }), s("path", { d: ticks(197, 180, 3, 5, 8), opacity: .7 }));
      for (const [a, t] of [[0, "000"], [90, "090"], [180, "180"], [270, "270"]] as const) {
        const [x, y] = pt(184, a);
        const tx = s("text", { x: f(x), y: f(y), "text-anchor": "middle", "dominant-baseline": "middle", fill: "currentColor", stroke: "none", "font-size": 6.5, "font-family": "JetBrains Mono, monospace", opacity: .7, transform: `rotate(${a} ${f(x)} ${f(y)})` });
        tx.textContent = t; g.append(tx);
      }
  } },
  { dir: 1, dur: 95, think: 3.4, build: (g) => {
      g.append(s("path", { d: arc(176, 4, 78), "stroke-width": 1.6 }), s("path", { d: arc(176, 94, 118), opacity: .8 }), s("path", { d: arc(176, 130, 250), opacity: .55 }),
               s("path", { d: arc(176, 262, 332), "stroke-width": 1.6 }), s("path", { d: arc(176, 340, 356), opacity: .8 }));
  } },
  { dir: -1, dur: 58, think: -3.1, build: (g) => {
      g.append(s("path", { d: arc(160, 10, 70), "stroke-width": 2.4 }), s("path", { d: arc(160, 125, 190), opacity: .7 }), s("path", { d: arc(160, 215, 335), "stroke-width": 1.4 }));
      for (const a of [10, 70, 125, 190, 215, 335]) { const [x, y] = pt(160, a); const [x2, y2] = pt(153, a); g.append(s("path", { d: `M${f(x)} ${f(y)}L${f(x2)} ${f(y2)}` })); }
      for (const a of [40, 160, 275]) { const [x, y] = pt(168, a); g.append(s("path", { d: `M${f(x)} ${f(y)}l-3 -5h6z`, transform: `rotate(${a} ${f(x)} ${f(y)})`, fill: "currentColor", opacity: .8 })); }
  } },
  { dir: 1, dur: 140, think: -4.0, build: (g) => { g.append(s("path", { d: ticks(146, 96, 4, 4, 9), opacity: .8 }), s("circle", { r: 146, opacity: .35 })); } },
  { dir: -1, dur: 46, think: 2.6, build: (g) => { g.append(s("circle", { r: 127.324, "stroke-dasharray": "2 6", opacity: .9 }), s("circle", { r: 119, opacity: .3 })); } },
  { dir: 1, dur: 34, think: -5.2, build: (g) => {
      for (let i = 0; i < 10; i++) {
        const a0 = i * 36 + 3, a1 = i * 36 + 33;
        const [ax, ay] = pt(106, a0), [bx, by] = pt(106, a1), [cx, cy] = pt(84, a1 - 4), [dx, dy] = pt(84, a0 + 4);
        g.append(s("path", { d: `M${f(ax)} ${f(ay)}A106 106 0 0 1 ${f(bx)} ${f(by)}L${f(cx)} ${f(cy)}A84 84 0 0 0 ${f(dx)} ${f(dy)}Z`, opacity: i % 5 === 0 ? 1 : .75 }));
      }
  } },
  { dir: -1, dur: 22, think: 6.5, build: (g) => {
      g.append(s("circle", { r: 70, opacity: .8 }));
      const v = [0, 120, 240].map((a) => pt(60, a));
      g.append(s("path", { d: `M${v.map((p) => `${f(p[0])} ${f(p[1])}`).join("L")}Z`, opacity: .7 }));
      v.forEach((p) => g.append(s("circle", { cx: f(p[0]), cy: f(p[1]), r: 3.2, fill: "currentColor" })));
      g.append(s("path", { d: ticks(70, 36, 3, 3, 6), opacity: .6 }));
  } },
];

const RATE: Record<HudState, (i: number) => number> = {
  idle: () => 0.35,
  listening: () => 0.85,
  thinking: (i) => RINGS[i].think,
  speaking: () => 1.15,
  alert: () => 1.8,
};

export class Reactor {
  el: HTMLElement;
  private core: HTMLElement;
  private glow: HTMLElement;
  private anims: Animation[] = [];
  private sweep: Animation | null = null;
  private rates: number[] = RINGS.map(() => 0.35);
  private tween = 0;
  private lastPulse = 0;
  state: HudState = "idle";

  constructor() {
    const tight = h("div", { class: "tight" });
    RINGS.forEach((d) => { const g = ringSvg(); d.build(g); tight.append(g); });

    const sweepDisc = h("div", { class: "sweep" });
    Object.assign(sweepDisc.style, {
      position: "absolute", inset: "14px", borderRadius: "50%",
      background: "conic-gradient(from 0deg, transparent 0deg 282deg, rgba(var(--c-rgb),.0) 282deg, rgba(var(--c-rgb),.16) 340deg, rgba(var(--c-rgb),.62) 359.4deg, rgba(var(--c-rgb),.95) 360deg)",
      webkitMask: "radial-gradient(circle, transparent 0 24%, #000 25% 99%, transparent 100%)",
      mask: "radial-gradient(circle, transparent 0 24%, #000 25% 99%, transparent 100%)",
    } as Partial<CSSStyleDeclaration>);

    const coreSvg = s("svg", { class: "core", viewBox: "-200 -200 400 400" });
    coreSvg.style.cssText = "position:absolute;inset:0;width:100%;height:100%;overflow:visible";
    coreSvg.append(
      s("circle", { r: 40, "stroke-width": 1.4 }), s("circle", { r: 31, opacity: .6 }),
      s("path", { d: ticks(40, 8, 8), opacity: .9 }), s("path", { d: ticks(31, 24, 3), opacity: .5 }),
      s("circle", { r: 9, fill: "currentColor", stroke: "none", opacity: .95 }),
    );
    this.core = h("div", { class: "corewrap" });
    this.core.style.cssText = "position:absolute;inset:0;will-change:transform";
    this.core.append(coreSvg);

    const ripples = h("div", { class: "ripples" }, h("i"), h("i"), h("i"));
    this.glow = h("div", { class: "glow" });
    const breath = h("div", { class: "breath" }, tight, sweepDisc, ripples, this.core);
    const rx = h("div", { class: "rx" }, this.glow, breath);
    this.el = h("div", { id: "reactor", class: "s-idle" }, rx);

    if (!reducedMotion()) {
      tight.querySelectorAll<SVGSVGElement>(".ring").forEach((el, i) => {
        const d = RINGS[i];
        const a = el.animate([{ transform: "rotate(0deg)" }, { transform: `rotate(${360 * d.dir}deg)` }], { duration: d.dur * 1000, iterations: Infinity, easing: "linear" });
        a.playbackRate = this.rates[i];
        this.anims.push(a);
      });
      this.sweep = sweepDisc.animate([{ transform: "rotate(0deg)" }, { transform: "rotate(360deg)" }], { duration: 2100, iterations: Infinity, easing: "linear" });
      this.sweep.pause();
    }
  }

  setAccent(red: boolean) { this.el.classList.toggle("red", red); }

  setState(st: HudState) {
    if (st === this.state) return;
    this.state = st;
    this.el.classList.remove("s-idle", "s-listening", "s-thinking", "s-speaking", "s-alert");
    this.el.classList.add("s-" + st);
    const target = RINGS.map((_, i) => RATE[st](i));
    if (st === "thinking") this.sweep?.play(); else if (this.sweep && this.sweep.playState === "running") window.setTimeout(() => { if (this.state !== "thinking") this.sweep?.pause(); }, 500);
    this.retarget(target);
  }

  /** Eased playbackRate change: rings accelerate / reverse smoothly. Short-lived rAF only. */
  private retarget(target: number[]) {
    cancelAnimationFrame(this.tween);
    if (!this.anims.length) return;
    const from = [...this.rates], t0 = performance.now(), D = 700;
    const step = (now: number) => {
      const k = Math.min(1, (now - t0) / D), e = 1 - Math.pow(1 - k, 3);
      target.forEach((t, i) => { this.rates[i] = from[i] + (t - from[i]) * e; this.anims[i].playbackRate = this.rates[i] || 0.0001; });
      if (k < 1 && !document.hidden) this.tween = requestAnimationFrame(step);
      else target.forEach((t, i) => { this.rates[i] = t; this.anims[i].playbackRate = t; });
    };
    this.tween = requestAnimationFrame(step);
  }

  /** One speech beat (called per assistant.delta). */
  pulse() {
    const now = performance.now();
    if (reducedMotion() || now - this.lastPulse < 90 || document.hidden) return;
    this.lastPulse = now;
    this.core.animate([{ transform: "scale(1)" }, { transform: "scale(1.09)" }, { transform: "scale(1)" }], { duration: 280, easing: "cubic-bezier(.2,.8,.2,1)" });
    this.glow.animate([{ opacity: 1 }, { opacity: .55 }, { opacity: 1 }], { duration: 280 });
  }

  pause() { this.anims.forEach((a) => a.pause()); this.sweep?.pause(); cancelAnimationFrame(this.tween); }
  resume() { this.anims.forEach((a) => a.play()); if (this.state === "thinking") this.sweep?.play(); }
}
