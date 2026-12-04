import "../brief.css";
import { h, s, reducedMotion, minutesOf, pad2 } from "../util";
import { core } from "../core";
import { openExternal } from "./setup";

type Act = { label?: string; url?: string } | null | undefined;
interface Brief {
  v?: number; issue?: number; generated_at?: string; school_synced_at?: string | null; name?: string; read_minutes?: number; opening?: string;
  lead?: { title?: string; due_iso?: string | null; due_label?: string; progress?: { done: number; total: number } | null; context?: string; why?: string; action?: Act } | null;
  replies?: { id: string; from?: string; summary?: string; when_label?: string; action?: Act }[];
  today?: { start: string; end?: string; title?: string; detail?: string }[];
  dial?: { sleep?: { start?: string; end?: string } | null; daylight?: { sunrise?: string; sunset?: string } | null } | null;
  school?: { id: string; kind?: string; title?: string; detail?: string; grade?: number | null; due_iso?: string | null }[];
  checklist?: { id: string; kind?: string; label: string; done: boolean }[];
  body?: { sleep_minutes?: number; sleep_score?: number; sleep_target_minutes?: number; body_battery?: number;
    weather?: { now_c?: number; max_c?: number; summary?: string } | null; screen_limit_minutes?: number; screen_minutes_yesterday?: number } | null;
  world?: WorldItem[];
  hidden?: string[]; next_issue_label?: string;
}
interface WorldItem {
  id: string; field?: string; tag?: string; title?: string; why?: string | null;
  briefing?: { title?: string; summary?: string; points?: string[]; basis?: string } | null;
  article?: { title?: string; dek?: string; minutes?: number; by?: string; tldr?: string[]; blocks?: any[]; you?: string; sources?: { title?: string; url?: string }[] } | null;
}

const HIDDEN_NAMES: Record<string, string> = {
  mitgaysim: "מתגייסים", gmail: "Gmail", lemida: "למדה", inbar: "ענבר", mashov: "משוב", realit: "גימנסיה", garmin: "Garmin", notion: "Notion", calendar: "היומן", weather: "מזג האוויר", news: "חדשות",
};
const has = (a: unknown): a is any[] => Array.isArray(a) && a.length > 0;
const str = (v: unknown) => (typeof v === "string" ? v : "");
const hm = (min: number) => `${Math.floor(min / 60)}:${pad2(Math.round(min % 60))}`;

function isoParts(iso?: string | null) {
  const m = /(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(str(iso));
  return m ? { y: m[1], mo: m[2], d: m[3], h: m[4], mi: m[5] } : null;
}
function countdown(iso?: string | null): string {
  const t = Date.parse(str(iso));
  if (!isFinite(t)) return "";
  const ms = t - Date.now();
  if (ms <= 0) return "OVERDUE";
  const d = Math.floor(ms / 864e5);
  return d >= 1 ? `T−${d}D` : `T−${Math.max(1, Math.floor(ms / 36e5))}H`;
}
function link(a: Act, cls: string): HTMLAnchorElement | null {
  const url = str(a?.url);
  if (!/^https?:\/\//i.test(url)) return null;
  const el = h("a", { class: cls, href: url, text: str(a?.label) || "פתיחה" });
  el.addEventListener("click", (e) => { e.preventDefault(); openExternal(url); });
  return el;
}
function brackets(): HTMLElement[] { return [h("i", { "aria-hidden": "true" }), h("i", { "aria-hidden": "true" }), h("i", { "aria-hidden": "true" }), h("i", { "aria-hidden": "true" })]; }
function chevron() {
  return s("svg", { width: 12, height: 12, viewBox: "0 0 12 12", "aria-hidden": "true" }, s("path", { d: "M2 4.5l4 4 4-4", fill: "none", stroke: "currentColor", "stroke-width": 1.6, "stroke-linecap": "round" }));
}
function secHead(n: string, title: string, count?: string, id?: string) {
  return h("div", { class: "b-sh" }, h("span", { class: "b-n", text: n }), h("h2", { text: title, id }), h("span", { class: "b-rule" }), count ? h("span", { class: "b-cnt", text: count }) : null);
}

// ------------------------------------------------------------------ dial
function buildDial(b: Brief, nowMin: number): SVGSVGElement {
  const C = (r: number) => 2 * Math.PI * r;
  const arc = (r: number, w: number, color: string, startMin: number, durMin: number) =>
    s("circle", { cx: 180, cy: 180, r, fill: "none", stroke: color, "stroke-width": w,
      "stroke-dasharray": `${Math.max(1.5, durMin / 1440 * C(r)).toFixed(1)} ${C(r).toFixed(1)}`, transform: `rotate(${(startMin / 4 - 90).toFixed(2)} 180 180)` });
  const span = (a: number, z: number) => ((z - a) % 1440 + 1440) % 1440;
  const svg = s("svg", { width: 500, height: 500, viewBox: "0 0 360 360", role: "img" });
  const parts: string[] = [];
  const dl = b.dial?.daylight;
  if (dl?.sunrise && dl?.sunset) svg.append(arc(112, 22, "#10151C", minutesOf(dl.sunrise), span(minutesOf(dl.sunrise), minutesOf(dl.sunset))));
  svg.append(s("circle", { cx: 180, cy: 180, r: 150, fill: "none", stroke: "#26303B", "stroke-width": 8, "stroke-dasharray": `1 ${(C(150) / 24 - 1).toFixed(2)}`, transform: "rotate(-90 180 180)" }));
  svg.append(s("circle", { cx: 180, cy: 180, r: 150, fill: "none", stroke: "#8B96A1", "stroke-width": 16, "stroke-dasharray": `2 ${(C(150) / 4 - 2).toFixed(1)}`, transform: "rotate(-90.4 180 180)" }));
  svg.append(s("circle", { cx: 180, cy: 180, r: 132, fill: "none", stroke: "#1A212A", "stroke-width": 1 }));
  const sl = b.dial?.sleep;
  if (sl?.start && sl?.end) { svg.append(arc(132, 10, "#33404D", minutesOf(sl.start), span(minutesOf(sl.start), minutesOf(sl.end)))); parts.push(`שינה עד ${sl.end}`); }
  for (const e of b.today ?? []) {
    if (!e?.start) continue;
    const a = minutesOf(e.start), z = e.end ? minutesOf(e.end) : a + 30;
    svg.append(arc(132, 10, "#A9B4BE", a, span(a, z)));
    parts.push(`${str(e.title) || "אירוע"} ב-${e.start}`);
  }
  const needle = s("g", { class: "b-needle", style: `--na:${(nowMin / 4).toFixed(2)}deg` },
    s("line", { x1: 180, y1: 180, x2: 180, y2: 26, stroke: "#45D0F5", "stroke-width": 2.5, "stroke-linecap": "round" }),
    s("circle", { cx: 180, cy: 26, r: 5, fill: "#45D0F5" }));
  needle.addEventListener("animationend", () => needle.classList.add("b-done"));
  if (reducedMotion()) needle.classList.add("b-done");
  svg.append(needle, s("circle", { cx: 180, cy: 180, r: 6, fill: "#07090C", stroke: "#45D0F5", "stroke-width": 2 }));
  const g = s("g", { "font-family": "Tomorrow", "font-size": 13, fill: "#8B96A1", "text-anchor": "middle" });
  ([["00", 180, 13], ["06", 350, 185], ["12", 180, 357], ["18", 10, 185]] as [string, number, number][]).forEach(([t, x, y]) => g.append(s("text", { x, y }, t)));
  svg.append(g);
  parts.push(`עכשיו ${pad2(Math.floor(nowMin / 60))}:${pad2(nowMin % 60)}`);
  svg.setAttribute("aria-label", `היום שלך על שעון 24 שעות: ${parts.join(", ")}`);
  return svg;
}

// ------------------------------------------------------------------ view
export class BriefView {
  el: HTMLElement;
  active = false;
  private body = h("div", { class: "b-wrap" });
  private readerEl = h("div", { class: "b-reader", hidden: true });
  private brief: Brief | null = null;
  private sig = "";
  private token = 0;
  private reading: string | null = null;
  private savedScroll = 0;
  private opener: HTMLElement | null = null;
  private shownGrades = new Set<string>();
  private speaking = false;
  private speakBtn: HTMLButtonElement | null = null;
  private speakLabel: HTMLElement | null = null;
  private localEl: HTMLElement | null = null;
  private clock = 0;

  constructor(parent: HTMLElement) {
    this.el = h("div", { class: "brief", hidden: true, lang: "he", dir: "rtl", role: "region", "aria-label": "התדריך היומי" }, this.body, this.readerEl);
    parent.append(this.el);
    if ("speechSynthesis" in window) window.speechSynthesis.addEventListener?.("voiceschanged", () => this.updateSpeak());
    document.addEventListener("keydown", (e) => {
      if (!this.active || !this.reading || e.key !== "Escape") return;
      if ((document.activeElement as HTMLElement | null)?.tagName === "INPUT") return;
      this.closeReader();
    });
  }

  async show(): Promise<void> {
    this.active = true;
    const tk = ++this.token;
    const r = await core.api<Brief>("/brief/latest");
    if (tk !== this.token || !this.active) return;
    if (!r.ok || !r.data || typeof r.data !== "object") { this.el.hidden = true; return; }
    this.load(r.data);
  }

  async refresh() { if (this.active) await this.show(); }

  hide() {
    this.active = false; this.token++;
    this.el.hidden = true;
    this.stopSpeak();
    clearInterval(this.clock);
  }

  private load(b: Brief) {
    const sig = JSON.stringify(b);
    if (sig === this.sig && !this.el.hidden) return;
    this.sig = sig; this.brief = b;
    this.reading = null; this.readerEl.hidden = true; this.body.hidden = false;
    this.render(b);
    this.el.hidden = false;
    clearInterval(this.clock);
    this.clock = window.setInterval(() => this.tick(), 30000);
  }

  private tick() {
    if (document.hidden || document.getElementById("app")?.classList.contains("paused") || !this.localEl) return;
    const d = new Date(); this.localEl.textContent = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  }

  private scrollTo(el: HTMLElement) {
    el.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
  }

  // ---------------------------------------------------------------- speech
  private voice() {
    try { return window.speechSynthesis?.getVoices().find((v) => /^he/i.test(v.lang)) ?? null; } catch { return null; }
  }
  private updateSpeak() { if (this.speakBtn) this.speakBtn.hidden = !("speechSynthesis" in window) || !this.voice(); }
  private setSpeaking(on: boolean) {
    this.speaking = on;
    this.speakBtn?.classList.toggle("b-on", on);
    this.speakBtn?.setAttribute("aria-pressed", String(on));
    if (this.speakLabel) this.speakLabel.textContent = on ? "משמיע" : this.speakIdle;
  }
  private speakIdle = "להאזין";
  private stopSpeak() { try { window.speechSynthesis?.cancel(); } catch { /* */ } this.setSpeaking(false); }
  private toggleSpeak(text: string) {
    if (this.speaking) { this.stopSpeak(); return; }
    const v = this.voice(); if (!v) return;
    const u = new SpeechSynthesisUtterance(text);
    u.voice = v; u.lang = v.lang || "he-IL";
    u.onend = u.onerror = () => this.setSpeaking(false);
    window.speechSynthesis.cancel(); window.speechSynthesis.speak(u);
    this.setSpeaking(true);
  }

  // ---------------------------------------------------------------- render
  private render(b: Brief) {
    const now = new Date(), nowMin = now.getHours() * 60 + now.getMinutes();
    const w = this.body; w.replaceChildren();
    const gp = isoParts(b.generated_at);

    // masthead
    this.localEl = h("em", { class: "b-now", text: `${pad2(now.getHours())}:${pad2(now.getMinutes())}` });
    const cell = (k: string, v: HTMLElement | string) => h("div", {}, h("small", { text: k }), typeof v === "string" ? h("em", { text: v }) : v);
    w.append(h("header", {},
      h("div", { class: "b-mast" }, h("b", { text: "J.A.R.V.I.S" }), h("span", { text: "DAILY BRIEF" })),
      h("div", { class: "b-tagline", text: "התדריך של הבוקר, ערוך במיוחד בשבילך." }),
      h("div", { class: "b-strip" },
        cell("ISSUE", b.issue != null ? String(b.issue) : "—"),
        cell("DATE", gp ? `${gp.d}.${gp.mo}` : "—"),
        cell("LOCAL", this.localEl),
        cell("READ", `${b.read_minutes ?? "—"} MIN`))));

    if (b.dial || has(b.today)) w.append(h("figure", { class: "b-dial" }, buildDial(b, nowMin)));

    // opening
    const open = h("section", { class: "b-open" });
    const nm = str(b.name);
    open.append(h("h1", { text: nm ? `בוקר טוב, ${nm}.` : "בוקר טוב." }));
    if (b.opening) {
      open.append(h("p", { text: b.opening }));
      const words = b.opening.trim().split(/\s+/).length, sec = Math.max(5, Math.round(words / 2.4));
      this.speakIdle = `להאזין, ${Math.floor(sec / 60)}:${pad2(sec % 60)}`;
      const play = s("svg", { width: 11, height: 13, viewBox: "0 0 14 16", "aria-hidden": "true" }, s("path", { d: "M13 8L1 15V1z", fill: "#45D0F5" }));
      this.speakLabel = h("span", { text: this.speakIdle });
      const wave = h("span", { class: "b-wave", "aria-hidden": "true" });
      [4, 8, 12, 6, 13, 9, 5, 11, 13, 7, 10, 12, 6, 9].forEach((px, i) => { const bar = h("i"); bar.style.height = px + "px"; bar.style.animationDelay = (i * 0.07).toFixed(2) + "s"; wave.append(bar); });
      const btn = h("button", { type: "button", class: "b-btn b-listen", "aria-pressed": "false" });
      btn.append(play, this.speakLabel, wave);
      btn.addEventListener("click", () => this.toggleSpeak(b.opening!));
      this.speakBtn = btn; this.updateSpeak();
      open.append(btn);
    } else this.speakBtn = null;
    w.append(open);

    // sections (numbers are assigned in order of the visible ones)
    type S = { title: string; el: HTMLElement };
    const secs: S[] = [];
    const add = (title: string, el: HTMLElement | null) => { if (el) secs.push({ title, el }); };

    add("הדבר האחד", this.secLead(b));
    add("מחכים לתשובה", this.secReplies(b));
    add("לימודים", this.secSchool(b));
    add("הרגלים ומשימות", this.secChecklist(b));
    add("מהעולם", this.secWorld(b));
    add("מערכות גוף", this.secBody(b));

    const nav = h("nav", { "aria-label": "בגיליון" });
    secs.forEach((x, i) => {
      const n = pad2(i + 1), id = `brief-s${i + 1}`;
      x.el.id = id;
      const num = x.el.querySelector<HTMLElement>(".b-sh .b-n"); if (num) num.textContent = n;
      const a = h("a", { href: `#${id}` }, h("b", { text: n }), x.title);
      a.addEventListener("click", (e) => { e.preventDefault(); this.scrollTo(x.el); });
      nav.append(a);
    });
    if (secs.length) w.append(h("div", { class: "b-index" }, h("div", { class: "b-cap", text: "INDEX" }), nav));
    secs.forEach((x) => w.append(x.el));

    // footer
    const foot = h("footer", {}, h("p", { class: "b-end", text: "סוף שידור. אם משהו כאן לא מדויק, תגיד לי ואתקן עד הגיליון הבא." }));
    const sp = isoParts(b.school_synced_at);
    foot.append(h("div", { class: "b-meta" }, h("span", { text: b.next_issue_label ? `NEXT ISSUE ${b.next_issue_label}` : "" }), h("span", { text: sp ? `SYNC ${sp.h}:${sp.mi}` : "" })));
    if (has(b.hidden)) {
      const names = b.hidden.map((k) => HIDDEN_NAMES[String(k)] ?? String(k));
      foot.append(h("p", { class: "b-hid", text: `${names.join(", ")} ${names.length > 1 ? "לא מופיעים" : "לא מופיע"} הבוקר.` }));
    }
    w.append(foot);
  }

  private secLead(b: Brief): HTMLElement | null {
    const l = b.lead; if (!l || !l.title) return null;
    const sec = h("article", { class: "b-sec", "aria-labelledby": "brief-lead-t" });
    sec.append(h("div", { class: "b-sh b-tall" }, h("span", { class: "b-n", text: "01" }), h("span", { class: "b-lbl", text: "הדבר האחד של היום" }), h("span", { class: "b-rule" })));
    const box = h("div", { class: "b-lock b-brk" }, ...brackets());
    box.addEventListener("animationend", () => box.classList.add("b-done"));
    if (reducedMotion()) box.classList.add("b-done");
    box.append(h("h2", { id: "brief-lead-t", text: l.title }));
    const cd = countdown(l.due_iso);
    const due = [str(l.due_label), cd].filter(Boolean).join(" · ");
    if (due) box.append(h("div", { class: "b-due b-lat", text: due }));
    const p = l.progress;
    if (p && p.total > 0) {
      const bar = h("div", { class: "b-prog", role: "progressbar", "aria-label": "התקדמות", "aria-valuemin": 0, "aria-valuemax": p.total, "aria-valuenow": p.done });
      const fill = h("div"); fill.style.width = `${Math.min(100, Math.round(p.done / p.total * 100))}%`; bar.append(fill);
      box.append(bar, h("div", { class: "b-prog-t", text: `${p.done} מתוך ${p.total} הושלמו` }));
    }
    if (l.context) box.append(h("p", { text: l.context }));
    if (l.why) box.append(h("p", { class: "b-why" }, h("b", { text: "למה זה חשוב: " }), l.why));
    const a = link(l.action, "b-btn b-cta"); if (a) box.append(a);
    sec.append(box);
    return sec;
  }

  private secReplies(b: Brief): HTMLElement | null {
    if (!has(b.replies)) return null;
    const sec = h("section", { class: "b-sec", "aria-label": "מחכים לתשובה" });
    sec.append(secHead("02", "מחכים לתשובה", String(b.replies.length)));
    for (const r of b.replies) {
      const p = h("p", {}, str(r.summary), " ");
      if (r.when_label) p.append(h("span", { class: "b-when", text: r.when_label + " " }));
      const a = link(r.action, "b-lnk"); if (a) p.append(a);
      sec.append(h("div", { class: "b-row" }, h("h3", { text: str(r.from) }), p));
    }
    return sec;
  }

  private secSchool(b: Brief): HTMLElement | null {
    if (!has(b.school)) return null;
    const sec = h("section", { class: "b-sec", "aria-label": "לימודים" });
    sec.append(secHead("03", "לימודים", String(b.school.length)));
    for (const it of b.school) {
      const info = h("div", {}, h("h3", { text: str(it.title) }));
      const cd = it.due_iso ? countdown(it.due_iso) : "";
      if (it.detail) info.append(h("p", { class: "b-sub", text: it.detail }));
      if (cd) info.append(h("p", { class: "b-sub b-t", text: cd }));
      if (it.kind === "grade" && typeof it.grade === "number") {
        const key = it.id, shown = () => this.shownGrades.has(key);
        const btn = h("button", { type: "button", class: "b-btn b-grade", "aria-pressed": String(shown()), "aria-label": "הצגת הציון" });
        const paint = () => { btn.textContent = shown() ? String(Math.round(it.grade!)) : "להציג"; btn.setAttribute("aria-pressed", String(shown())); };
        paint();
        btn.addEventListener("click", () => { shown() ? this.shownGrades.delete(key) : this.shownGrades.add(key); paint(); });
        sec.append(h("div", { class: "b-row b-flex" }, info, btn));
      } else sec.append(h("div", { class: "b-row" }, info));
    }
    return sec;
  }

  private secChecklist(b: Brief): HTMLElement | null {
    if (!has(b.checklist)) return null;
    const items = b.checklist.map((x) => ({ ...x }));
    const sec = h("section", { class: "b-sec", "aria-label": "הרגלים ומשימות" });
    const cnt = h("span", { class: "b-cnt" });
    const upd = () => { cnt.textContent = `${items.filter((x) => x.done).length}/${items.length}`; };
    sec.append(h("div", { class: "b-sh" }, h("span", { class: "b-n", text: "04" }), h("h2", { text: "הרגלים ומשימות" }), h("span", { class: "b-rule" }), cnt));
    upd();
    for (const it of items) {
      const btn = h("button", { type: "button", class: "b-btn b-chk", "aria-pressed": String(!!it.done) }, h("span", { class: "b-box", "aria-hidden": "true" }), it.label);
      btn.addEventListener("click", () => {
        it.done = !it.done; btn.setAttribute("aria-pressed", String(it.done)); upd();
        core.uiEvent("brief", "check", { item_id: it.id, done: it.done });
      });
      sec.append(btn);
    }
    return sec;
  }

  private secWorld(b: Brief): HTMLElement | null {
    if (!has(b.world)) return null;
    const sec = h("section", { class: "b-sec", "aria-label": "מהעולם" });
    sec.append(secHead("05", "מהעולם", String(b.world.length)));
    let first = true;
    for (const it of b.world) {
      const box = h("div", { class: "b-news" });
      box.append(h("div", { class: "b-tag", text: str(it.tag) }), h("h3", { text: str(it.title) }));
      if (it.why) box.append(h("p", { class: "b-whyl" }, h("b", { text: "למה זה חשוב לך: " }), it.why));
      const br = it.briefing;
      if (br && (br.summary || has(br.points))) {
        const startOpen = first; first = false;
        const btn = h("button", { type: "button", class: "b-btn b-more-btn", "aria-expanded": String(startOpen) });
        const lab = h("span", { text: startOpen ? "סגור" : "קרא עוד על התחום" });
        btn.append(lab, chevron());
        const more = h("div", { class: "b-more", hidden: !startOpen });
        if (br.title) more.append(h("div", { class: "b-mt", text: br.title }));
        if (br.summary) more.append(h("p", { text: br.summary }));
        if (has(br.points)) more.append(h("div", { class: "b-pts" }, ...br.points.map((t) => h("div", { class: "b-pt" }, h("i", { "aria-hidden": "true" }), h("span", { text: String(t) })))));
        if (br.basis) more.append(h("div", { class: "b-basis", text: br.basis }));
        if (it.article) {
          const rb = h("button", { type: "button", class: "b-btn b-readbtn" }, h("span", { text: "להמשיך לקרוא את הכתבה המלאה" }), h("span", { class: "b-m", text: `${it.article.minutes ?? ""} MIN` }));
          rb.addEventListener("click", () => this.openReader(it.id, rb));
          more.append(rb);
        }
        btn.addEventListener("click", () => {
          const o = btn.getAttribute("aria-expanded") !== "true";
          btn.setAttribute("aria-expanded", String(o)); lab.textContent = o ? "סגור" : "קרא עוד על התחום"; more.hidden = !o;
        });
        box.append(btn, more);
      } else if (it.article) {
        const rb = h("button", { type: "button", class: "b-btn b-more-btn" }, h("span", { text: "לקרוא את הכתבה" }), chevron());
        rb.addEventListener("click", () => this.openReader(it.id, rb));
        box.append(rb);
      }
      sec.append(box);
    }
    return sec;
  }

  private secBody(b: Brief): HTMLElement | null {
    const bd = b.body; if (!bd) return null;
    const rows: [string, string, number][] = [];
    if (typeof bd.sleep_minutes === "number") {
      const t = bd.sleep_target_minutes;
      rows.push([t ? `שינה, מתוך יעד של ${Math.round(t / 60 * 10) / 10} שעות` : "שינה", hm(bd.sleep_minutes), t ? bd.sleep_minutes / t * 100 : 100]);
    }
    if (typeof bd.sleep_score === "number") rows.push(["ציון שינה", String(Math.round(bd.sleep_score)), bd.sleep_score]);
    if (typeof bd.body_battery === "number") rows.push(["Body Battery", String(Math.round(bd.body_battery)), bd.body_battery]);
    if (typeof bd.screen_minutes_yesterday === "number") {
      const l = bd.screen_limit_minutes;
      rows.push([l ? `זמן מסך אתמול, מתוך מגבלה של ${Math.round(l / 60 * 10) / 10} שעות` : "זמן מסך אתמול", hm(bd.screen_minutes_yesterday), l ? bd.screen_minutes_yesterday / l * 100 : 100]);
    }
    const wx = bd.weather;
    if (!rows.length && !wx) return null;
    const sec = h("section", { class: "b-sec", "aria-label": "מערכות גוף" });
    sec.append(h("div", { class: "b-sh b-tall" }, h("span", { class: "b-n", text: "06" }), h("h2", { text: "מערכות גוף" }), h("span", { class: "b-rule" })));
    const g = h("div", { class: "b-gauges" });
    for (const [label, val, pct] of rows) {
      const fill = h("div"); fill.style.width = `${Math.max(0, Math.min(100, Math.round(pct)))}%`;
      g.append(h("div", {}, h("div", { class: "b-top" }, h("span", { text: label }), h("b", { text: val })), h("div", { class: "b-trk" }, fill)));
    }
    sec.append(g);
    if (wx && typeof wx.now_c === "number") {
      sec.append(h("div", { class: "b-wx" }, "בחוץ ", h("span", { text: `${Math.round(wx.now_c)}°` }), wx.summary ? `, ${wx.summary}` : "", typeof wx.max_c === "number" ? ", עד " : "", typeof wx.max_c === "number" ? h("span", { text: `${Math.round(wx.max_c)}°` }) : null));
    }
    return sec;
  }

  // ---------------------------------------------------------------- reader (level 2)
  private openReader(id: string, from?: HTMLElement) {
    const b = this.brief; const it = b?.world?.find((x) => x.id === id);
    if (!b || !it?.article) return;
    if (!this.reading) this.savedScroll = this.el.scrollTop;
    if (from) this.opener = from;
    this.reading = id;
    this.stopSpeak();
    this.buildReader(b, it);
    this.body.hidden = true; this.readerEl.hidden = false;
    this.el.scrollTop = 0;
    this.readerEl.querySelector<HTMLElement>("h1")?.focus({ preventScroll: true });
  }

  private closeReader() {
    this.reading = null;
    this.readerEl.hidden = true; this.body.hidden = false;
    this.el.scrollTop = this.savedScroll;
    if (this.opener?.isConnected) this.opener.focus({ preventScroll: true });
  }

  private buildReader(b: Brief, it: WorldItem) {
    const a = it.article!;
    const r = this.readerEl; r.replaceChildren();
    r.setAttribute("aria-labelledby", "brief-art-title");
    const back = h("button", { type: "button", class: "b-btn b-back" });
    back.append(s("svg", { width: 14, height: 14, viewBox: "0 0 14 14", "aria-hidden": "true" }, s("path", { d: "M5 2l5 5-5 5", fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round" })), "חזרה לתדריך");
    back.addEventListener("click", () => this.closeReader());
    r.append(h("div", { class: "b-rbar" }, back, h("span", { class: "b-meta", text: `${str(it.tag)} · ${a.minutes ?? ""} MIN` })));
    r.append(h("h1", { id: "brief-art-title", tabindex: "-1", text: str(a.title) }));
    if (a.dek) r.append(h("p", { class: "b-dek", text: a.dek }));
    const gp = isoParts(b.generated_at);
    r.append(h("div", { class: "b-by" }, str(a.by), gp ? ", " : "", gp ? h("span", { text: `${gp.d}.${gp.mo}.${gp.y} ${gp.h}:${gp.mi}` }) : null));
    if (has(a.tldr)) r.append(h("aside", { class: "b-tldr", "aria-label": "בקצרה" }, h("h2", { text: "בקצרה" }), ...a.tldr.map((t) => h("div", { class: "b-pt" }, h("i", { "aria-hidden": "true" }), h("span", { text: String(t) })))));

    for (const blk of a.blocks ?? []) {
      if (!Array.isArray(blk)) continue;
      const k = blk[0];
      if (k === "p") r.append(h("p", { class: "b-bp", text: str(blk[1]) }));
      else if (k === "h") r.append(h("h2", { class: "b-bh", text: str(blk[1]) }));
      else if (k === "q") r.append(h("blockquote", { text: str(blk[1]) }));
      else if (k === "steps" && has(blk[2])) {
        const ol = h("ol");
        blk[2].forEach((t: string, i: number) => ol.append(h("li", {}, h("b", { text: pad2(i + 1) }), h("span", { text: String(t) }))));
        r.append(h("figure", {}, h("figcaption", { text: str(blk[1]) }), ol));
      } else if (k === "bars" && has(blk[2])) {
        const log = !!blk[3], val = (x: any) => { const n = Number(x[1]) || 0; return log ? Math.log10(Math.max(n, 1)) : n; };
        const mx = Math.max(...blk[2].map(val), 1e-9);
        const fig = h("figure", {}, h("figcaption", { text: str(blk[1]) }));
        for (const x of blk[2]) {
          const fill = h("div"); fill.style.width = `${Math.max(2, Math.round(val(x) / mx * 100))}%`;
          fig.append(h("div", { class: "b-bar-row" + (x[3] ? " b-acc" : "") }, h("div", { class: "b-top" }, h("span", { text: str(x[0]) }), h("b", { text: str(x[2]) || String(x[1]) })), h("div", { class: "b-trk" }, fill)));
        }
        r.append(fig);
      }
    }
    if (a.you) r.append(h("section", { class: "b-you b-brk" }, ...brackets(), h("h2", { text: "מה זה אומר בשבילך" }), h("p", { text: a.you })));

    const srcs = (a.sources ?? []).filter((x) => /^https?:\/\//i.test(str(x?.url)));
    if (srcs.length || a.by) {
      const box = h("div", { class: "b-srcs" }, "מקורות");
      if (srcs.length) {
        const ul = h("ul");
        for (const x of srcs) {
          const l = link({ label: str(x.title) || str(x.url), url: x.url }, "");
          if (l) ul.append(h("li", {}, l));
        }
        box.append(ul);
      } else box.append(`: ${str(a.by)}`);
      r.append(box);
    }
    const list = (b.world ?? []).filter((x) => x.article);
    const idx = list.findIndex((x) => x.id === it.id);
    const nx = list.length > 1 ? list[(idx + 1) % list.length] : null;
    const nav = h("div", { class: "b-nav" });
    if (nx) {
      const nb = h("button", { type: "button", class: "b-btn b-next" }, h("small", { text: "הבא בתור" }), h("span", { text: str(nx.article!.title) }));
      nb.addEventListener("click", () => this.openReader(nx.id));
      nav.append(nb);
    }
    const done = h("button", { type: "button", class: "b-btn b-done-btn", text: "חזרה לתדריך" });
    done.addEventListener("click", () => this.closeReader());
    nav.append(done);
    r.append(nav);
  }
}
