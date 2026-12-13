// Export an .excalidraw scene to SVG (and optionally PNG) the way excalidraw.com does, headlessly.
//   node docs/architecture/render.mjs docs/architecture/overview.excalidraw [--png out.png] [--width 1400]
// Writes overview.svg next to the scene, with the Virgil font and the editable scene embedded.
// A scene written by hand may use Excalidraw's element skeletons (no `seed`): they are expanded with
// convertToExcalidrawElements, text is measured in Virgil, and the full scene is written back first.
// Needs network (Excalidraw and its fonts from jsDelivr) and Playwright; run `npm ci` in web/ first.
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";

const VERSION = "0.18.1";
const args = process.argv.slice(2);
const flag = (name) => { const i = args.indexOf(name); return i < 0 ? undefined : args.splice(i, 2)[1]; };
const pngOut = flag("--png");
const width = Number(flag("--width") ?? 1400);
const scenePath = args[0];
if (!scenePath) { console.error("usage: render.mjs <scene.excalidraw> [--png out.png] [--width 1400]"); process.exit(2); }

// Playwright comes from web/ if the repo has one, else from PLAYWRIGHT_FROM (a package.json path).
const require = createRequire(process.env.PLAYWRIGHT_FROM ?? new URL("../../web/package.json", import.meta.url));
const { chromium } = require("@playwright/test");
const scene = JSON.parse(readFileSync(scenePath, "utf8"));

const page = `<!doctype html><style>@font-face{font-family:Virgil;src:url(https://cdn.jsdelivr.net/npm/@excalidraw/excalidraw@${VERSION}/dist/prod/fonts/Virgil/Virgil-Regular.woff2)}</style>
<script type="module">
import { exportToSvg, convertToExcalidrawElements } from "https://cdn.jsdelivr.net/npm/@excalidraw/excalidraw@${VERSION}/+esm";
window.render = async (scene) => {
  await document.fonts.load("20px Virgil");
  const skeleton = scene.elements.some((e) => e.seed === undefined);
  if (skeleton) scene.elements = convertToExcalidrawElements(scene.elements, { regenerateIds: false });
  const svg = await exportToSvg({ elements: scene.elements, appState: { ...scene.appState, exportBackground: true, exportEmbedScene: true }, files: scene.files ?? {} });
  return { svg: svg.outerHTML, scene: skeleton ? scene : null };
};
window.ready = true;
</script>`;

const browser = await chromium.launch();
try {
  const tab = await browser.newPage();
  tab.on("pageerror", (e) => console.error("page:", e.message));
  tab.on("response", (r) => r.status() >= 400 && console.error("http", r.status(), r.url()));
  await tab.setContent(page);
  await tab.waitForFunction(() => window.ready === true, null, { timeout: 60000 });
  const out = await tab.evaluate((s) => window.render(s), scene);
  if (out.scene) writeFileSync(scenePath, JSON.stringify(out.scene, null, 2) + "\n");
  // Never write the SVG over the scene, whatever the scene file is called.
  const svgPath = /\.excalidraw$/i.test(scenePath) ? scenePath.replace(/\.excalidraw$/i, ".svg") : `${scenePath}.svg`;
  writeFileSync(svgPath, out.svg + "\n");
  console.log(`wrote ${svgPath}${out.scene ? ` (expanded ${scenePath})` : ""}`);
  if (pngOut) {
    const [w, h] = out.svg.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/).slice(1).map(Number);
    const height = Math.ceil((h * width) / w);
    await tab.setViewportSize({ width, height });
    await tab.setContent(`<body style="margin:0">${out.svg.replace(/width="[\d.]+" height="[\d.]+"/, `width="${width}" height="${height}"`)}</body>`);
    await tab.evaluate(() => document.fonts.ready);
    await tab.screenshot({ path: pngOut, fullPage: true });
    console.log(`wrote ${pngOut} (${width}x${height})`);
  }
} finally {
  await browser.close();
}
