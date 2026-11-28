// Renders the cyan hairline reactor icon to ../icons/{16,32,48,128}.png (run: npm i && npm run icons).
import { Resvg } from "@resvg/resvg-js";
import { writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const out = join(dirname(fileURLToPath(import.meta.url)), "..", "icons");
mkdirSync(out, { recursive: true });
const svg = (hair) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-64 -64 128 128">
  <rect x="-64" y="-64" width="128" height="128" fill="#03070a"/>
  <g fill="none" stroke="#7fe9ff" stroke-width="${hair}">
    <circle r="56"/><circle r="42" stroke-dasharray="26 8"/><circle r="28" stroke-opacity=".7"/>
    <path d="M0-56V-28M0 28V56M-56 0H-28M28 0H56" stroke-opacity=".8"/>
  </g>
  <circle r="9" fill="#7fe9ff"/></svg>`;
for (const size of [16, 32, 48, 128]) {
  // thicker hairline at small sizes so the linework survives downscaling
  const png = new Resvg(svg(size <= 32 ? 6 : 3.2), { fitTo: { mode: "width", value: size } }).render().asPng();
  writeFileSync(join(out, `${size}.png`), png);
}
console.log("icons written to", out);
