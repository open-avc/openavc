"use strict";
// Runs the UI Builder's copies of the panel's painting beside the panel modules
// they copy, over the same cases, for tests/test_builder_paint_mirror.py.
//
// The panel modules are imported as they are (they need no DOM to load); the
// Builder's TypeScript is bundled on the fly with the esbuild already in
// openavc/web/programmer/node_modules.
//
// argv[2] = the panel's modules folder (openavc/web/panel/modules)
// argv[3] = the Builder's ui-builder folder (src/components/ui-builder)
// argv[4] = a JSON file: { "colours": [...] }
//
// Printed on stdout:
//   colours: one { panel, builder } per colour, each null when that side cannot
//            read it, else { rgb, luminance, text }: text is the colour picked
//            to read on it (the panel's readableTextOn; the Builder's
//            contrastRatio against the same two)
const fs = require("fs");
const path = require("path");
const { pathToFileURL } = require("url");
const esbuild = require("esbuild");

const [modulesDir, builderDir, casesPath] = process.argv.slice(2);

/** One of the Builder's modules, bundled with what it imports. */
function builderModule(name) {
  const entry = path.join(builderDir, name);
  const { outputFiles } = esbuild.buildSync({
    entryPoints: [entry], bundle: true, format: "cjs", platform: "node", write: false, logLevel: "silent",
  });
  const moduleObj = { exports: {} };
  const fn = new Function("exports", "require", "module", "__filename", "__dirname", outputFiles[0].text);
  fn(moduleObj.exports, require, moduleObj, entry, path.dirname(entry));
  return moduleObj.exports;
}

const panelModule = (name) => import(pathToFileURL(path.join(modulesDir, name)).href);

/** The two text colours the panel's lit look picks between. */
const DARK_TEXT = "#111111";
const LIGHT_TEXT = "#ffffff";

function panelRead(lit, colour) {
  const rgb = lit.rgbChannels(colour);
  return rgb ? { rgb, luminance: lit.relativeLuminance(rgb), text: lit.readableTextOn(colour) } : null;
}

function builderRead(C, colour) {
  const c = C.parseColor(colour);
  if (!c) return null;
  // Asked of the colour made opaque: the panel's pick reads no alpha.
  const opaque = C.rgbToHex6(c);
  const onDark = C.contrastRatio(opaque, DARK_TEXT);
  const onLight = C.contrastRatio(opaque, LIGHT_TEXT);
  return {
    rgb: [c.r, c.g, c.b],
    luminance: C.relativeLuminance(c.r, c.g, c.b),
    text: onDark >= onLight ? DARK_TEXT : LIGHT_TEXT,
  };
}

async function main() {
  const cases = JSON.parse(fs.readFileSync(casesPath, "utf8"));
  const lit = await panelModule("lit.js");
  const colorUtils = builderModule("colorUtils.ts");
  const out = {
    colours: cases.colours.map((colour) => ({
      panel: panelRead(lit, colour),
      builder: builderRead(colorUtils, colour),
    })),
  };
  process.stdout.write(JSON.stringify(out));
}

main().catch((err) => {
  process.stderr.write(String(err && err.stack || err));
  process.exit(1);
});
