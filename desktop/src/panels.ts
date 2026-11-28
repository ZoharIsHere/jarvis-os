import { h, s, clamp, fmtNum, minutesOf, renderMarkdown, pad2 } from "./util";
import { core, type Panel } from "./core";
import { press } from "./ui";

export interface PanelCtx {
  /** Register a callback invoked on live gesture events (cleared on every re-render). */
  onGesture(fn: (g: { name: string; confidence: number }) => void): void;
  lastGesture: { name: string; confidence: number } | null;
}

type Renderer = (p: Panel, ctx: PanelCtx) => HTMLElement;
const d = (p: Panel) => (p.data && typeof p.data === "object" ? p.data : {}) as Record<string, any>;
const empty = (msg = "Awaiting data") => h("div", { class: "empty", text: msg });
const level = (st?: string) => (st === "alert" || st === "red" || st === "bad" ? "alert" : st === "warn" || st === "amber" ? "warn" : "");

// ---------------------------------------------------------------------- text
const text: Renderer = (p) => {
  const x = d(p);
  const src = x.markdown ?? x.text ?? (typeof p.data === "string" ? p.data : "");
  if (!src) return empty(x.empty);
  const e = h("div", { class: "md", dir: "auto" });
  e.append(renderMarkdown(String(src)));
  return e;
};

// ---------------------------------------------------------------------- list
const list: Renderer = (p) => {
  const x = d(p); const items: any[] = Array.isArray(x.items) ? x.items : [];
  if (!items.length) return empty(x.empty);
  const ul = h("ul", { class: "lst" });
  items.forEach((it, i) => {
    const o = typeof it === "string" ? { label: it } : it;
    const li = h("li", { style: o.level ? `padding-inline-start:${Number(o.level) * 14}px` : undefined });
    li.append(h("span", { class: "n", text: x.ordered ? pad2(i + 1) : "▸" }));
    const lb = h("span", { class: "lb", dir: "auto", text: String(o.label ?? "") });
    if (o.tag) lb.append(h("span", { class: "tag " + level(o.state), text: String(o.tag) }));
    li.append(lb);
    li.append(h("span", { class: "vl", text: o.value !== undefined ? String(o.value) : "" }));
    if (o.detail) li.append(h("span", { class: "dt", dir: "auto", text: String(o.detail) }));
    ul.append(li);
  });
  return ul;
};

// ---------------------------------------------------------------------- timeline
const timeline: Renderer = (p) => {
  const x = d(p); const evs: any[] = Array.isArray(x.events) ? x.events : [];
  if (!evs.length && !x.start) return empty(x.empty ?? "No events scheduled");
  let a = x.start !== undefined ? minutesOf(x.start) : Math.min(...evs.map((e) => minutesOf(e.start)));
  let b = x.end !== undefined ? minutesOf(x.end) : Math.max(...evs.map((e) => minutesOf(e.end)));
  a = Math.floor(a / 60) * 60; b = Math.ceil(b / 60) * 60; if (b <= a) b = a + 60;
  const span = b - a; const pct = (m: number) => ((clamp(m, a, b) - a) / span) * 100;
  const wrap = h("div", { class: "tl" });
  wrap.style.minHeight = Math.max(300, ((b - a) / 60) * 38) + "px";
  for (let m = a; m <= b; m += 60) {
    const hr = h("div", { class: "hr" }); hr.style.top = pct(m) + "%";
    hr.append(h("span", { text: pad2(m / 60 % 24) + ":00" })); wrap.append(hr);
  }
  const now = x.now !== undefined ? minutesOf(x.now) : -1;
  for (const e of evs) {
    const st = minutesOf(e.start), en = Math.max(minutesOf(e.end), st + 20);
    const ev = h("div", { class: `ev ${e.kind ?? ""} ${now > 0 && en < now ? "past" : ""}` });
    ev.style.top = `calc(${pct(st)}% + 1px)`; ev.style.height = `calc(${pct(en) - pct(st)}% - 2px)`;
    ev.append(h("b", { dir: "auto", text: String(e.title ?? "") }));
    ev.append(h("small", { text: `${pad2(Math.floor(st / 60))}:${pad2(st % 60)}–${pad2(Math.floor(en / 60) % 24)}:${pad2(en % 60)}${e.location ? " · " + e.location : ""}` }));
    wrap.append(ev);
  }
  if (now >= a && now <= b) { const n = h("div", { class: "now", "data-t": `${pad2(Math.floor(now / 60))}:${pad2(now % 60)}` }); n.style.top = pct(now) + "%"; wrap.append(n); }
  return wrap;
};

// ---------------------------------------------------------------------- metric
const metric: Renderer = (p) => {
  const x = d(p);
  if (x.value === undefined) return empty(x.empty);
  const m = h("div", { class: `metric ${level(x.state)}` });
  const v = h("div", { class: "v" }, h("span", { dir: "auto", text: fmtNum(x.value) }));
  if (x.unit) v.append(h("small", { text: String(x.unit) }));
  m.append(v);
  if (x.label) m.append(h("div", { class: "lb", dir: "auto", text: String(x.label) }));
  if (x.delta !== undefined) m.append(h("div", { class: `dl ${x.trend ?? "flat"}`, text: String(x.delta) }));
  if (x.sub) m.append(h("div", { class: "sub", dir: "auto", text: String(x.sub) }));
  return m;
};

// ---------------------------------------------------------------------- gauge (ring)
const gauge: Renderer = (p) => {
  const x = d(p);
  if (x.value === undefined) return empty(x.empty);
  const min = Number(x.min ?? 0), max = Number(x.max ?? 100), val = Number(x.value);
  const k = clamp((val - min) / (max - min || 1), 0, 1);
  let st = x.state as string | undefined;
  if (!st && Array.isArray(x.thresholds)) { const t = [...x.thresholds].sort((a, b) => a.upto - b.upto).find((t: any) => val <= t.upto); st = t?.level; }
  const box = h("div", { class: `gauge ${level(st)}` });
  const N = 60, A0 = 135, SWEEP = 270;
  const svg = s("svg", { viewBox: "-100 -100 200 200" });
  const col = level(st) === "alert" ? "var(--red)" : level(st) === "warn" ? "var(--amber)" : "var(--c)";
  const pt = (r: number, a: number) => { const t = (a * Math.PI) / 180; return [r * Math.cos(t), r * Math.sin(t)]; };
  let lit = "", dim = "";
  for (let i = 0; i <= N; i++) {
    const a = A0 + (SWEEP / N) * i, [x0, y0] = pt(86, a), [x1, y1] = pt(i % 5 === 0 ? 74 : 79, a);
    const seg = `M${x0.toFixed(2)} ${y0.toFixed(2)}L${x1.toFixed(2)} ${y1.toFixed(2)}`;
    if (i / N <= k + 1e-6) lit += seg; else dim += seg;
  }
  const arcP = (r: number, k0: number, k1: number) => { const [ax, ay] = pt(r, A0 + SWEEP * k0), [bx, by] = pt(r, A0 + SWEEP * k1); return `M${ax} ${ay}A${r} ${r} 0 ${(k1 - k0) * SWEEP > 180 ? 1 : 0} 1 ${bx} ${by}`; };
  svg.append(s("path", { d: arcP(92, 0, 1), stroke: "rgba(var(--c-rgb),.2)", "stroke-width": .6 }));
  if (k > 0) svg.append(s("path", { d: arcP(92, 0, k), stroke: col, "stroke-width": 1, style: `filter:drop-shadow(0 0 3px ${col})` }));
  svg.append(s("path", { d: dim, stroke: "rgba(var(--c-rgb),.22)", "stroke-width": .8 }), s("path", { d: lit, stroke: col, "stroke-width": 1.2 }));
  if (x.target !== undefined) { const tk = clamp((Number(x.target) - min) / (max - min || 1), 0, 1); const [tx, ty] = pt(96, A0 + SWEEP * tk), [ux, uy] = pt(66, A0 + SWEEP * tk); svg.append(s("path", { d: `M${tx} ${ty}L${ux} ${uy}`, stroke: "var(--amber)", "stroke-width": 1.2 })); }
  box.append(svg, h("div", { class: "gv" }, h("b", { text: fmtNum(x.value) }), h("span", { dir: "auto", text: String(x.unit ?? x.label ?? "") })));
  if (x.unit && x.label) box.append(h("div", { class: "mono", style: "position:absolute;bottom:-2px;left:0;right:0;text-align:center", dir: "auto", text: String(x.label) }));
  return box;
};

// ---------------------------------------------------------------------- chart
const chart: Renderer = (p) => {
  const x = d(p);
  let series: { name?: string; points: number[] }[] = [];
  if (Array.isArray(x.series)) series = x.series.map((sr: any) => ({ name: sr.name, points: (sr.points ?? sr.values ?? []).map((q: any) => (typeof q === "number" ? q : Number(q?.y))) }));
  else if (Array.isArray(x.points)) series = [{ points: x.points.map((q: any) => (typeof q === "number" ? q : Number(q?.y))) }];
  series = series.filter((sr) => sr.points.length > 1);
  if (!series.length) return empty(x.empty);
  const all = series.flatMap((sr) => sr.points);
  let lo = x.min ?? Math.min(...all), hi = x.max ?? Math.max(...all); if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.12; if (x.min === undefined) lo -= pad; if (x.max === undefined) hi += pad;
  const W = 400, H = 150, L = 30, B = 14, T = 6, R = 8;
  const px = (i: number, n: number) => L + (i / (n - 1)) * (W - L - R);
  const py = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const wrap = h("div", { class: "chart" });
  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none" });
  for (let i = 0; i <= 3; i++) {
    const yy = T + ((H - T - B) / 3) * i, v = hi - ((hi - lo) / 3) * i;
    svg.append(s("path", { d: `M${L} ${yy}H${W - R}`, stroke: "rgba(var(--c-rgb),.1)", "stroke-width": .6, "vector-effect": "non-scaling-stroke" }));
    const t = s("text", { x: L - 5, y: yy + 2.5, "text-anchor": "end", fill: "rgba(var(--c-rgb),.45)", "font-size": 7, "font-family": "JetBrains Mono, monospace" }); t.textContent = fmtNum(Math.round(v * 10) / 10); svg.append(t);
  }
  if (Array.isArray(x.x_labels)) {
    const n = x.x_labels.length;
    x.x_labels.forEach((lb: any, i: number) => { if (n > 8 && i % Math.ceil(n / 7)) return; const t = s("text", { x: px(i, n), y: H - 2, "text-anchor": "middle", fill: "rgba(var(--c-rgb),.45)", "font-size": 7, "font-family": "JetBrains Mono, monospace" }); t.textContent = String(lb); svg.append(t); });
  }
  if (x.target !== undefined) svg.append(s("path", { d: `M${L} ${py(x.target)}H${W - R}`, stroke: "var(--amber)", "stroke-width": .8, "stroke-dasharray": "3 4", "vector-effect": "non-scaling-stroke", opacity: .8 }));
  const colors = ["var(--c)", "var(--amber)", "#9fb4bd"];
  series.forEach((sr, si) => {
    const n = sr.points.length, col = colors[si % colors.length];
    const dpath = sr.points.map((v, i) => `${i ? "L" : "M"}${px(i, n).toFixed(1)} ${py(v).toFixed(1)}`).join("");
    svg.append(s("path", { d: dpath, stroke: col, "stroke-width": 1.2, "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round", style: `filter:drop-shadow(0 0 2px ${col})` }));
    sr.points.forEach((v, i) => { if (n <= 14 || i === n - 1) svg.append(s("rect", { x: px(i, n) - 1.6, y: py(v) - 1.6, width: 3.2, height: 3.2, fill: i === n - 1 ? col : "var(--void)", stroke: col, "stroke-width": .8, "vector-effect": "non-scaling-stroke" })); });
  });
  wrap.append(svg);
  if (series.some((sr) => sr.name)) {
    const lg = h("div", { class: "leg" });
    series.forEach((sr, i) => lg.append(h("span", { class: "mono", style: `color:${colors[i % colors.length]}` }, h("i"), sr.name ?? "")));
    wrap.append(lg);
  }
  return wrap;
};

// ---------------------------------------------------------------------- table
const table: Renderer = (p) => {
  const x = d(p); const rows: any[] = Array.isArray(x.rows) ? x.rows : [];
  if (!rows.length) return empty(x.empty);
  const cols: { key: string; label: string; align?: string }[] = (Array.isArray(x.columns) ? x.columns : []).map((c: any, i: number) => typeof c === "string" ? { key: String(i), label: c } : { key: c.key ?? String(i), label: c.label ?? c.key ?? "", align: c.align });
  const t = h("table", { class: "tbl" });
  t.append(h("thead", {}, h("tr", {}, ...cols.map((c) => h("th", { dir: "auto", class: c.align === "right" ? "r" : "", style: c.align === "right" ? "text-align:right" : undefined, text: c.label })))));
  const tb = h("tbody");
  for (const r of rows) {
    tb.append(h("tr", {}, ...cols.map((c, i) => {
      const v = Array.isArray(r) ? r[i] : r[c.key];
      const td = h("td", { dir: "auto", text: v === undefined || v === null ? "" : String(v) });
      if (c.align === "right" || typeof v === "number") td.classList.add("r");
      return td;
    })));
  }
  t.append(tb); return t;
};

// ---------------------------------------------------------------------- checklist
const checklist: Renderer = (p) => {
  const x = d(p); const items: any[] = Array.isArray(x.items) ? x.items : [];
  if (!items.length) return empty(x.empty);
  const ul = h("ul", { class: "chk", role: "group" });
  items.forEach((it, i) => {
    const id = String(it.id ?? i);
    const li = h("li", { role: "checkbox", tabindex: 0, "aria-checked": it.done ? "true" : "false" },
      h("span", { class: "box" }), h("span", { class: "lb", dir: "auto", text: String(it.label ?? "") }));
    if (it.due) li.append(h("span", { class: `due ${it.late ? "late" : ""}`, text: String(it.due) }));
    const toggle = () => {
      const done = li.getAttribute("aria-checked") !== "true";
      li.setAttribute("aria-checked", String(done));
      core.uiEvent(p.id, "toggle", { item_id: id, done });
    };
    li.addEventListener("click", toggle);
    li.addEventListener("keydown", (e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); toggle(); } });
    ul.append(li);
  });
  return ul;
};

// ---------------------------------------------------------------------- code
const code: Renderer = (p) => {
  const x = d(p); const src = String(x.code ?? x.text ?? "");
  if (!src) return empty(x.empty);
  const wrap = h("div", { class: "code", dir: "ltr" });
  if (x.filename) wrap.append(h("div", { class: "mono", style: "margin-bottom:8px", text: String(x.filename) + (x.language ? " · " + x.language : "") }));
  src.split("\n").forEach((l, i) => wrap.append(h("div", { class: "ln" }, h("i", { text: String(i + 1) }), h("span", { text: l }))));
  return wrap;
};

// ---------------------------------------------------------------------- confirm (inline panel)
const confirmPanel: Renderer = (p) => {
  const x = d(p);
  const w = h("div", { class: "cfm" });
  w.append(h("div", { class: "sum", dir: "auto", text: String(x.summary ?? "Authorization required") }));
  if (x.args_preview) w.append(h("div", { class: "kv", text: typeof x.args_preview === "string" ? x.args_preview : JSON.stringify(x.args_preview, null, 1) }));
  const row = h("div", { style: "display:flex;gap:12px;margin-top:6px" });
  const id = String(x.id ?? x.confirm_id ?? p.id);
  const ok = h("button", { class: "btn go", text: "Approve" }), no = h("button", { class: "btn red", text: "Deny" });
  press(ok); press(no);
  const done = (a: boolean) => { core.confirm(id, a); w.replaceChildren(h("div", { class: "empty", text: a ? "Approved" : "Denied" })); };
  ok.onclick = () => done(true); no.onclick = () => done(false);
  row.append(ok, no); w.append(row);
  return w;
};

// ---------------------------------------------------------------------- gesture
const gesture: Renderer = (p, ctx) => {
  const x = d(p); const maps: any[] = Array.isArray(x.mappings) ? x.mappings : [];
  const w = h("div", { class: "gst" });
  const svg = s("svg", { class: "conf", viewBox: "-50 -50 100 100", fill: "none", stroke: "currentColor" });
  svg.append(s("circle", { r: 44, opacity: .25, "stroke-width": .8 }));
  const arc = s("circle", { r: 44, "stroke-width": 1.4, "stroke-dasharray": "276.5", "stroke-dashoffset": "276.5", transform: "rotate(-90)", style: "transition:stroke-dashoffset .35s" });
  svg.append(arc, s("circle", { r: 4, fill: "currentColor", stroke: "none" }));
  const now = h("div", { class: "now", text: "—" });
  const sub = h("div", { class: "mono", text: x.armed === false ? "DISARMED" : "LISTENING FOR HAND SIGNALS" });
  w.append(svg, now, sub);
  const mp = h("div", { class: "maps" });
  const rows = new Map<string, HTMLElement>();
  maps.forEach((m) => { const r = h("div", {}, h("span", { text: String(m.label ?? m.action ?? "") }), h("span", { class: "mono", text: String(m.gesture ?? m.name ?? "") })); rows.set(String(m.gesture ?? m.name), r); mp.append(r); });
  w.append(mp);
  let t = 0;
  const show = (g: { name: string; confidence: number }) => {
    now.textContent = g.name; arc.setAttribute("stroke-dashoffset", String(276.5 * (1 - clamp(g.confidence, 0, 1))));
    rows.forEach((r) => r.classList.remove("hit")); rows.get(g.name)?.classList.add("hit");
    clearTimeout(t); t = window.setTimeout(() => { now.textContent = "—"; arc.setAttribute("stroke-dashoffset", "276.5"); rows.forEach((r) => r.classList.remove("hit")); }, 2200);
  };
  ctx.onGesture(show); if (ctx.lastGesture) show(ctx.lastGesture);
  return w;
};

// ---------------------------------------------------------------------- media
const SAFE_SRC = /^(data:(image|video|audio)\/|blob:|http:\/\/127\.0\.0\.1[:/])/;
const media: Renderer = (p) => {
  const x = d(p); const w = h("div", { class: "media" });
  const np = x.now_playing;
  if (np) {
    w.append(h("div", { class: "np", dir: "auto", text: String(np.title ?? "") }), h("div", { class: "cap", dir: "auto", text: String(np.artist ?? "") }));
    if (np.duration) { const k = clamp((np.position ?? 0) / np.duration, 0, 1); const bar = h("div", { style: `height:0;border-top:1px solid var(--line-2);position:relative;margin:10px 0` }); bar.append(h("div", { style: `position:absolute;left:${k * 100}%;top:-4px;width:1px;height:9px;background:var(--c);box-shadow:0 0 8px var(--c)` })); w.append(bar); }
  }
  const src = String(x.src ?? "");
  if (src) {
    if (!SAFE_SRC.test(src)) w.append(empty("External media blocked"));
    else if (x.kind === "video") w.append(h("video", { src, controls: true }));
    else if (x.kind === "audio") w.append(h("audio", { src, controls: true }));
    else w.append(h("img", { src, alt: String(x.caption ?? "") }));
  }
  if (x.caption) w.append(h("div", { class: "cap", dir: "auto", text: String(x.caption) }));
  if (!np && !src) return empty(x.empty);
  return w;
};

export const RENDERERS: Record<string, Renderer> = { text, list, timeline, metric, gauge, chart, table, checklist, code, confirm: confirmPanel, gesture, media };
export const TALL: Record<string, number> = { timeline: 2 };

export function buildPanel(p: Panel, index: number, ctx: PanelCtx): HTMLElement {
  const r = RENDERERS[p.type] ?? ((q: Panel) => {
    // unknown type: fall back to text
    const src = typeof q.data === "string" ? q.data : (q.data?.markdown ?? q.data?.text ?? "```\n" + JSON.stringify(q.data ?? {}, null, 1) + "\n```");
    return text({ ...q, data: { markdown: src } }, ctx);
  });
  const span = clamp(Number(p.span) || 1, 1, 3);
  const el = h("section", { class: `panel p-${RENDERERS[p.type] ? p.type : "text"} span-${span}`, "data-id": p.id, role: "region", "aria-label": p.title ?? p.type });
  const rows = p.rows ?? TALL[p.type] ?? 1;
  if (rows > 1) el.style.gridRow = `span ${rows}`;
  const coord = `${pad2((index * 37 + 12) % 100)}·${pad2((index * 53 + 40) % 100)}`;
  el.append(h("header", { class: "ph" }, h("span", { class: "idx", text: "P" + (index + 1) }), h("span", { class: "ttl", dir: "auto", text: p.title ?? p.type }), h("span", { class: "crd", text: coord })));
  const body = h("div", { class: "pb" });
  try { body.append(r(p, ctx)); } catch (e) { console.error(e); body.append(empty("Render fault")); }
  el.append(body);
  if (p.actions?.length) {
    const foot = h("div", { class: "pf" });
    for (const a of p.actions) { const b = h("button", { class: "btn sm", text: a.label }); press(b); b.onclick = () => core.uiEvent(p.id, a.id, {}); foot.append(b); }
    el.append(foot);
  }
  return el;
}
