import { h, s, pad2, reducedMotion } from "../util";

const LINES = ["Core link established", "Keyring sealed", "Reactor online", "Connectors indexed", "Gauntlet standing by", "All systems nominal"];

export function playBoot(root: HTMLElement): Promise<void> {
  return new Promise((resolve) => {
    const boot = h("div", { class: "boot", role: "presentation" });
    const svg = s("svg", { width: 420, height: 420, viewBox: "-210 -210 420 420" });
    const circ = (r: number, d: number, t = 1.4) => { const c = s("circle", { r, class: "dr", style: `--len:${2 * Math.PI * r};--d:${d}s;--t:${t}s`, "stroke-dasharray": `${2 * Math.PI * r}`, "stroke-dashoffset": `${2 * Math.PI * r}` }); return c; };
    svg.append(circ(196, 0, 1.6), circ(160, .2), circ(120, .4), circ(84, .6), circ(44, .8, 1.0));
    for (let i = 0; i < 72; i++) { const a = (i / 72) * Math.PI * 2, L = i % 6 === 0 ? 10 : 4; const t = s("path", { class: "dr", d: `M${Math.sin(a) * 196} ${-Math.cos(a) * 196}L${Math.sin(a) * (196 - L)} ${-Math.cos(a) * (196 - L)}`, style: `--len:${L};--d:${.9 + i * .01};--t:.3s`, opacity: .7 }); svg.append(t); }
    const mark = h("div", { class: "mark", text: "JARVIS" });
    const log = h("div", { class: "log" });
    const skip = h("button", { class: "btn sm skip", text: "Skip · Esc" });
    boot.append(svg, mark, log, skip); root.append(boot);
    let done = false;
    const end = () => {
      if (done) return; done = true;
      window.removeEventListener("keydown", end); boot.classList.add("out");
      setTimeout(() => { boot.remove(); resolve(); }, 620);
    };
    skip.onclick = end; window.addEventListener("keydown", end); boot.addEventListener("pointerdown", end);
    if (reducedMotion()) { setTimeout(end, 300); return; }
    mark.animate([{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], { duration: 700, delay: 1100, fill: "forwards", easing: "cubic-bezier(.2,.8,.2,1)" });
    LINES.forEach((l, i) => setTimeout(() => { if (done) return; log.append(h("div", { class: i === LINES.length - 1 ? "ok" : "" , text: `[${pad2(i + 1)}] ${l}${i === LINES.length - 1 ? "" : " ..... ok"}` })); }, 250 + i * 230));
    setTimeout(end, 3100);
  });
}
