import { spawnSync } from "node:child_process";
import fs from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
// Regenerates the PNG logos from frontend/public/logo-mark.svg. Needs Node and Microsoft Edge (EDGE env var to override).
//   node scripts/make-logos.mjs
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..").replace(/\\/g, "/");
const EDGE = process.env.EDGE || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
fs.mkdirSync(`${ROOT}/.scratch`, { recursive: true });
const mark = fs.readFileSync(`${ROOT}/frontend/public/logo-mark.svg`, "utf8").replace(/<svg[^>]*>/, (m) => m);
const markInner = mark.replace(/^[\s\S]*?<svg[^>]*>/, "").replace(/<\/svg>\s*$/, "");
const svg = (size, extra = "", inner = markInner) => `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 32 32" ${extra}>${inner}</svg>`;
const font = (w) => `file:///${ROOT}/frontend/node_modules/@fontsource/be-vietnam-pro/files/be-vietnam-pro-latin-${w}-normal.woff2`;
function shoot(name, w, h, body, out, bg = "00000000") {
  const html = `${ROOT}/.scratch/${name}.html`;
  fs.writeFileSync(html, `<!doctype html><meta charset="utf-8"><style>@font-face{font-family:BV;font-weight:700;src:url(${font(700)})}@font-face{font-family:BV;font-weight:400;src:url(${font(400)})}html,body{margin:0;padding:0;background:transparent}body{width:${w}px;height:${h}px;overflow:hidden}</style><body>${body}</body>`);
  const r = spawnSync(EDGE, ["--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files", `--default-background-color=${bg}`, `--window-size=${w},${h}`, `--screenshot=${out}`, `file:///${html}`], { encoding: "utf8" });
  console.log(name, fs.existsSync(out) ? fs.statSync(out).size + " bytes" : "MISSING " + r.stderr.slice(0, 200));
}
let out;
out = `${ROOT}/frontend/public/logo-512.png`; shoot("l512", 512, 512, svg(512), out);
out = `${ROOT}/frontend/public/favicon-32.png`; shoot("l32", 32, 32, svg(32), out);
// apple touch icon: full-bleed square, the system rounds the corners
const square = markInner.replace('rx="6"', 'rx="0"');
out = `${ROOT}/frontend/public/apple-touch-icon.png`; shoot("l180", 180, 180, svg(180, "", square), out, "FF3346D3");
out = `${ROOT}/docs/brand/soibill-logo-mark-512.png`; shoot("m512", 512, 512, svg(512), out);
const lock = (color) => `<div style="display:flex;align-items:center;gap:28px;height:300px;padding:0 20px">${svg(220)}<span style="font:700 150px/1 BV,sans-serif;color:${color};letter-spacing:-0.02em">SoiBill</span></div>`;
out = `${ROOT}/docs/brand/soibill-logo-horizontal.png`; shoot("hor", 860, 300, lock("#18181B"), out);
out = `${ROOT}/docs/brand/soibill-logo-horizontal-white.png`; shoot("horw", 860, 300, lock("#FFFFFF"), out);
fs.copyFileSync(`${ROOT}/frontend/public/logo-mark.svg`, `${ROOT}/docs/brand/soibill-logo-mark.svg`);
