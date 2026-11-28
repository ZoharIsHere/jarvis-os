export const SVGNS = "http://www.w3.org/2000/svg";

type Attrs = Record<string, string | number | boolean | undefined | null>;

export function h<K extends keyof HTMLElementTagNameMap>(
  tag: K, attrs: Attrs = {}, ...kids: (Node | string | null | undefined | false)[]
): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") e.className = String(v);
    else if (k === "text") e.textContent = String(v);
    else e.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of kids) if (c !== null && c !== undefined && c !== false) e.append(c as Node | string);
  return e;
}

export function s<K extends keyof SVGElementTagNameMap>(
  tag: K, attrs: Attrs = {}, ...kids: (Node | string)[]
): SVGElementTagNameMap[K] {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) e.setAttribute(k, String(v));
  for (const c of kids) e.append(c as Node | string);
  return e;
}

export const $ = <T extends HTMLElement = HTMLElement>(sel: string, root: ParentNode = document) =>
  root.querySelector(sel) as T | null;

export const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));
export const pad2 = (n: number) => String(n).padStart(2, "0");
export const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

export function reducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export function isTauri(): boolean {
  return typeof (window as any).__TAURI_INTERNALS__ !== "undefined";
}

/** Parse "HH:MM" or ISO string into minutes since midnight. */
export function minutesOf(v: unknown): number {
  if (typeof v === "number") return v;
  const str = String(v ?? "");
  const m = /(\d{1,2}):(\d{2})/.exec(str);
  return m ? parseInt(m[1], 10) * 60 + parseInt(m[2], 10) : 0;
}

export function fmtNum(v: unknown): string {
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(1);
  return String(v ?? "—");
}

/** Small typed event emitter. */
export class Emitter<T extends Record<string, any>> {
  private m = new Map<keyof T, Set<(d: any) => void>>();
  on<K extends keyof T>(k: K, f: (d: T[K]) => void): () => void {
    if (!this.m.has(k)) this.m.set(k, new Set());
    this.m.get(k)!.add(f);
    return () => this.m.get(k)!.delete(f);
  }
  emit<K extends keyof T>(k: K, d: T[K]) {
    this.m.get(k)?.forEach((f) => { try { f(d); } catch (e) { console.error(e); } });
  }
}

/** Tiny safe markdown: headings, bold, italic, code, lists, quotes, hr. Never emits raw HTML. */
export function renderMarkdown(src: string): DocumentFragment {
  const frag = document.createDocumentFragment();
  const lines = String(src ?? "").replace(/\r/g, "").split("\n");
  let i = 0;
  const inline = (text: string, into: HTMLElement) => {
    const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|(_[^_\s][^_]*_)/g;
    let last = 0, m: RegExpExecArray | null;
    while ((m = re.exec(text))) {
      if (m.index > last) into.append(text.slice(last, m.index));
      const t = m[0];
      if (m[1]) into.append(h("code", { text: t.slice(1, -1) }));
      else if (m[2]) into.append(h("strong", { text: t.slice(2, -2) }));
      else into.append(h("em", { text: t.slice(1, -1) }));
      last = m.index + t.length;
    }
    if (last < text.length) into.append(text.slice(last));
  };
  while (i < lines.length) {
    const ln = lines[i];
    if (/^\s*$/.test(ln)) { i++; continue; }
    if (/^```/.test(ln)) {
      const buf: string[] = []; i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      frag.append(h("pre", { dir: "ltr" }, h("code", { text: buf.join("\n") })));
      continue;
    }
    const hm = /^(#{1,3})\s+(.*)$/.exec(ln);
    if (hm) { const e = h("h" + (hm[1].length + 2) as "h3", { dir: "auto" }); inline(hm[2], e); frag.append(e); i++; continue; }
    if (/^\s*([-*_])\1{2,}\s*$/.test(ln)) { frag.append(h("hr")); i++; continue; }
    if (/^\s*>\s?/.test(ln)) {
      const e = h("blockquote", { dir: "auto" }); const buf: string[] = [];
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
      inline(buf.join(" "), e); frag.append(e); continue;
    }
    const lm = /^\s*([-*•]|\d+[.)])\s+(.*)$/.exec(ln);
    if (lm) {
      const ordered = /\d/.test(lm[1]);
      const list = h(ordered ? "ol" : "ul", { dir: "auto" });
      while (i < lines.length) {
        const m2 = /^\s*([-*•]|\d+[.)])\s+(.*)$/.exec(lines[i]);
        if (!m2) break;
        const li = h("li", { dir: "auto" }); inline(m2[2], li); list.append(li); i++;
      }
      frag.append(list); continue;
    }
    const buf: string[] = [];
    while (i < lines.length && !/^\s*$/.test(lines[i]) && !/^(#{1,3}\s|```|\s*>|\s*([-*•]|\d+[.)])\s)/.test(lines[i])) buf.push(lines[i++]);
    const p = h("p", { dir: "auto" }); inline(buf.join(" "), p); frag.append(p);
  }
  return frag;
}
