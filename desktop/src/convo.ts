import { h, renderMarkdown, reducedMotion } from "./util";

/** Conversation rail: live transcript, echo of the user's line, streaming answer with typewriter feel. */
export class Convo {
  el = h("div", { class: "convo", "aria-live": "polite" });
  private xs = h("div", { class: "xscript", style: "display:none" });
  private you = h("div", { class: "you", dir: "auto", style: "display:none" });
  private ans = h("div", { class: "ans", dir: "auto" });
  private caret = h("span", { class: "caret" });
  private target = "";
  private shown = 0;
  private raf = 0;
  private finalText: string | null = null;
  onBeat: () => void = () => {};

  constructor() {
    this.el.append(this.xs, this.you, this.ans);
    this.greeting();
  }

  greeting() {
    this.ans.replaceChildren(h("div", { class: "greet", text: "At your service" }));
  }

  transcript(text: string, final: boolean) {
    this.xs.style.display = text ? "" : "none";
    this.xs.textContent = text; this.xs.classList.toggle("live", !final);
    if (final && text) setTimeout(() => { if (this.xs.textContent === text) this.xs.style.display = "none"; }, 6000);
  }

  userLine(text: string) {
    this.you.textContent = text; this.you.style.display = "";
    this.target = ""; this.shown = 0; this.finalText = null; this.ans.replaceChildren(this.caret);
  }

  delta(t: string) {
    if (this.finalText !== null) { this.target = ""; this.shown = 0; this.finalText = null; }
    this.target += t; this.onBeat();
    if (!this.ans.contains(this.caret)) this.ans.replaceChildren(this.caret);
    this.kick();
  }

  done(text: string) {
    this.finalText = text || this.target;
    if (!this.target || this.target !== this.finalText) { this.target = this.finalText; }
    this.kick();
  }

  private kick() {
    if (document.hidden || reducedMotion()) { this.flush(); return; }
    if (!this.raf) this.raf = requestAnimationFrame(this.tick);
  }

  private tick = () => {
    this.raf = 0;
    const backlog = this.target.length - this.shown;
    if (backlog > 0) {
      this.shown += Math.max(1, Math.ceil(backlog / 38));
      this.paint(this.target.slice(0, this.shown), true);
      this.el.scrollTop = this.el.scrollHeight;
    }
    if (this.shown < this.target.length) this.raf = requestAnimationFrame(this.tick);
    else if (this.finalText !== null) this.paint(this.finalText, false);
  };

  /** Called when the window is hidden: finish instantly, no frames. */
  flush() {
    cancelAnimationFrame(this.raf); this.raf = 0;
    this.shown = this.target.length;
    this.paint(this.target, this.finalText === null);
  }

  private paint(txt: string, streaming: boolean) {
    if (streaming) {
      const p = h("p", { dir: "auto", text: txt }); p.style.whiteSpace = "pre-wrap";
      p.append(this.caret); this.ans.replaceChildren(p);
    } else {
      const f = renderMarkdown(txt); this.ans.replaceChildren(f);
    }
  }
}
