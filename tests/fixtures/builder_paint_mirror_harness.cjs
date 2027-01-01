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
// argv[4] = a JSON file: { "colours": [...], "shadows": [{ theme, own }, ...],
//   "references": [{ defaults, variables, own }, ...] }
//   A shadow case's `own` value {"$undefined": true} is a key the Builder holds
//   as undefined, which the saved project, and so the panel, leaves out.
//
// Printed on stdout:
//   colours: one { panel, builder } per colour, each null when that side cannot
//            read it, else { rgb, luminance, text }: text is the colour picked
//            to read on it (the panel's readableTextOn; the Builder's
//            contrastRatio against the same two)
//   shadow:  { presets, choices, cases }: the panel's named shadows, the Builder
//            picker's choices, and per case (each name either side knows, then
//            the shadows cases) the box-shadow each side draws (null for none):
//            the panel's applyStyle over theme.js styleFor, the Builder's
//            shadowCss over its panelStyle
//   references: per case, the style each side paints a control with when the
//            theme's defaults for its type name variables: the panel's
//            styleFor with those variables applied, the Builder's panelStyle
//            over its drawnElementDefaults (themeReferences.ts)
//   feedback: { panel, clears, builder }: every style key the panel's applyStyle
//            reads with the CSS properties it lands on, the properties
//            clearStateColours clears (what a look writes), and the Builder's
//            FEEDBACK_STYLE_KEYS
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

/** The CSS name of a style property as a node's style is written with it. */
const cssName = (p) => (p.startsWith("--") ? p : p.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase()));

/** A node whose style records every write, as [CSS property, value]. */
function recordingNode() {
  const writes = [];
  const setProperty = (property, value) => writes.push([property, String(value)]);
  const style = new Proxy({}, {
    get: (target, key) => (key === "setProperty" ? setProperty : target[key]),
    set: (target, key, value) => {
      target[key] = value;
      writes.push([cssName(String(key)), String(value)]);
      return true;
    },
  });
  return { node: { style, children: [], querySelector: () => null, prepend() {} }, writes };
}

const UNDEFINED = (v) => v && typeof v === "object" && v.$undefined === true;

function shadowCases({ paint, themed, swatch }, cases) {
  const names = new Set([...Object.keys(paint.SHADOW_PRESETS), ...swatch.SHADOW_CHOICES.map((c) => c.value)]);
  const all = [...[...names].map((name) => ({ theme: {}, own: { box_shadow: name } })), ...cases];
  return all.map(({ theme, own }) => {
    const saved = Object.fromEntries(Object.entries(own).filter(([, v]) => !UNDEFINED(v)));
    const held = Object.fromEntries(Object.entries(own).map(([k, v]) => [k, UNDEFINED(v) ? undefined : v]));
    const { node, writes } = recordingNode();
    paint.applyStyle(node, themed({ elementDefaults: { acme: theme } }).styleFor("acme", saved));
    const drawn = writes.filter(([p, v]) => p === "box-shadow" && v !== "");
    return {
      theme, own,
      panel: drawn.length ? drawn[drawn.length - 1][1] : null,
      builder: swatch.shadowCss(swatch.panelStyle({ acme: theme }, "acme", held)),
    };
  });
}

function referenceCases({ themed, swatch, refs }, cases) {
  return cases.map(({ defaults, variables, own }) => ({
    defaults, variables, own,
    panel: themed({ elementDefaults: { acme: defaults }, variables }).styleFor("acme", own),
    builder: swatch.panelStyle(refs.drawnElementDefaults({ acme: defaults }, variables), "acme", own),
  }));
}

/**
 * Every key applyStyle reads from a style, each given a marker value, and the
 * CSS properties whose written value carries that marker. A key read only once
 * another has a value (a border's colour, once it has a width) is found on the
 * next round.
 */
function panelKeyTable(paint) {
  const markers = {};
  for (let round = 0; round < 20; round++) {
    const read = new Set();
    const style = new Proxy({}, {
      get: (_, key) => {
        if (typeof key !== "string") return undefined;
        read.add(key);
        return markers[key];
      },
    });
    paint.applyStyle(recordingNode().node, style);
    const fresh = [...read].filter((key) => !(key in markers));
    if (fresh.length === 0) break;
    for (const key of fresh) markers[key] = `#0a0b${String(Object.keys(markers).length).padStart(2, "0")}`;
  }
  const { node, writes } = recordingNode();
  paint.applyStyle(node, { ...markers });
  const table = {};
  for (const [key, marker] of Object.entries(markers)) {
    table[key] = [...new Set(writes.filter(([, v]) => v.includes(marker)).map(([p]) => p))];
  }
  return table;
}

/** The properties the panel clears before a look paints: what it says a look writes. */
function lookClears(paint) {
  const { node, writes } = recordingNode();
  paint.clearStateColours(node, {});
  return [...new Set(writes.filter(([, v]) => v === "").map(([p]) => p))];
}

async function main() {
  const cases = JSON.parse(fs.readFileSync(casesPath, "utf8"));
  const lit = await panelModule("lit.js");
  const paint = await panelModule("paint.js");
  // The panel merges a theme's defaults for a type under a control's style here.
  const { PanelTheme } = await panelModule("theme.js");
  const themed = (fields) => Object.assign(new PanelTheme({}), fields);
  const colorUtils = builderModule("colorUtils.ts");
  const swatch = builderModule("shadowSwatch.ts");
  const cssHelpers = builderModule("customCssHelpers.ts");
  const refs = builderModule("themeReferences.ts");
  const out = {
    colours: cases.colours.map((colour) => ({
      panel: panelRead(lit, colour),
      builder: builderRead(colorUtils, colour),
    })),
    shadow: {
      presets: Object.keys(paint.SHADOW_PRESETS),
      choices: swatch.SHADOW_CHOICES.map((c) => c.value),
      cases: shadowCases({ paint, themed, swatch }, cases.shadows),
    },
    references: referenceCases({ themed, swatch, refs }, cases.references),
    feedback: {
      panel: panelKeyTable(paint),
      clears: lookClears(paint),
      builder: cssHelpers.FEEDBACK_STYLE_KEYS,
    },
  };
  process.stdout.write(JSON.stringify(out));
}

main().catch((err) => {
  process.stderr.write(String(err && err.stack || err));
  process.exit(1);
});
