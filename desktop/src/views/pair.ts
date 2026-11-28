import { h, s } from "../util";
import { core } from "../core";
import { press } from "../ui";
import QRCode from "qrcode";

export async function openPair(root: HTMLElement) {
  const ov = h("div", { class: "ov" });
  const sheet = h("div", { class: "sheet center", style: "min-width:460px;max-width:520px" });
  const close = h("button", { class: "btn sm x", text: "Close" }); press(close);
  sheet.append(h("div", { class: "sh" }, h("h2", { text: "Pair phone" }), close));
  const body = h("div", {}, h("div", { class: "empty", text: "Generating link key" }));
  sheet.append(body); ov.append(sheet); root.append(ov);
  const shut = () => { ov.remove(); window.removeEventListener("keydown", esc); };
  const esc = (e: KeyboardEvent) => { if (e.key === "Escape") shut(); };
  window.addEventListener("keydown", esc); close.onclick = shut; ov.addEventListener("pointerdown", (e) => { if (e.target === ov) shut(); });

  const r = await core.api<{ uri?: string; fingerprint?: string | null }>("/link/pair");
  if (!r.ok || !r.data?.uri) {
    body.replaceChildren(h("div", { class: "empty", style: "height:140px", text: "Phone link not available yet" }), h("p", { text: r.status === 404 || r.status === 0 ? "The link module is not loaded in this build of the core." : "The core refused to issue a pairing key." }));
    return;
  }
  const qr = QRCode.create(r.data.uri, { errorCorrectionLevel: "M" });
  const n = qr.modules.size, Q = 2;
  let d = "";
  for (let y = 0; y < n; y++) {
    let x = 0;
    while (x < n) {
      if (!qr.modules.get(x, y)) { x++; continue; }
      let e = x; while (e < n && qr.modules.get(e, y)) e++;
      d += `M${x + Q} ${y + Q}h${e - x}v1h${-(e - x)}z`; x = e;
    }
  }
  const svg = s("svg", { viewBox: `0 0 ${n + Q * 2} ${n + Q * 2}`, "shape-rendering": "crispEdges" });
  svg.append(s("path", { d, fill: "#03070a" }));
  body.replaceChildren(h("div", { class: "qrwrap" }, h("div", { class: "qrplate" }, svg)),
    h("div", { class: "mono", style: "text-align:center;letter-spacing:.3em;margin:10px 0", "data-testid": "pair-fingerprint", text: r.data.fingerprint ? `KEY ${r.data.fingerprint.toUpperCase()}` : "" }),
    h("p", { text: "The phone shows the same key fingerprint before it pairs; tap Pair only if they match. Open JARVIS on your Android phone and scan this code. Treat the code like a password: anyone who scans it can pair with this PC." }));
}
