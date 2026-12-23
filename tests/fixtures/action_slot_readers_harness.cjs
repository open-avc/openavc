"use strict";
// Runs the panel's and the Builder's readers of a control's actions over the
// corpus tests/test_ui_action_slots.py holds the server's walk to, and prints
// what each reached. Bundled on the fly with the esbuild in
// openavc/web/programmer/node_modules, panel modules and Builder TypeScript
// alike.
//
// Each reader is asked through its own door, with each marked action written
// the way that reader sees one:
// - claims: the macros a press on each control claims (macro_runs.js claimFrom);
// - busy: the macros whose run marks each control busy (macro_runs.js started);
// - validate: the macros Validate says are not there (validateProject);
// - commands: the devices the command list asks about (elementCommandActions);
// - page_delete: for each page, whether deleting it leaves a move to it on the
//   control (removePageAndScrubRefs).
//
// argv[2] = the openavc repo root
// argv[3] = path to a JSON file holding the corpus as each reader reads it
const fs = require("fs");
const path = require("path");

const root = process.argv[2];
const input = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));

const programmer = path.join(root, "openavc", "web", "programmer", "src", "components", "ui-builder");
const panel = path.join(root, "openavc", "web", "panel", "modules");
const entry = [
  `export { MacroRuns } from ${JSON.stringify(path.join(panel, "macro_runs.js"))};`,
  `export { validateProject } from ${JSON.stringify(path.join(programmer, "validateProject.ts"))};`,
  `export { elementCommandActions } from ${JSON.stringify(path.join(programmer, "bindingActions.ts"))};`,
  `export { removePageAndScrubRefs } from ${JSON.stringify(path.join(programmer, "projectRewrites.ts"))};`,
].join("\n");

const esbuild = require("esbuild");
const built = esbuild.buildSync({
  stdin: { contents: entry, resolveDir: root, loader: "ts" },
  bundle: true,
  format: "cjs",
  platform: "node",
  write: false,
  logLevel: "silent",
});
const moduleObj = { exports: {} };
new Function("exports", "require", "module", "__filename", "__dirname", built.outputFiles[0].text)(
  moduleObj.exports, require, moduleObj, path.join(root, "harness.js"), root,
);
const R = moduleObj.exports;

/** Every macro a control's definition names, wherever it is written. */
function macrosNamed(node, found = new Set()) {
  if (Array.isArray(node)) node.forEach((item) => macrosNamed(item, found));
  else if (node && typeof node === "object") {
    if (node.action === "macro" && typeof node.macro === "string") found.add(node.macro);
    Object.values(node).forEach((value) => macrosNamed(value, found));
  }
  return found;
}

/** A drawn control: the classes and attributes the busy mark writes. */
function drawn() {
  const classes = new Set();
  return {
    classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
    style: { setProperty() {}, removeProperty() {} },
    setAttribute() {},
    removeAttribute() {},
  };
}

/** The panel's runs, lent one control as the page it is drawn on. */
function runsFor(def, el) {
  return new R.MacroRuns({
    controls: () => [[def.id, { elementDef: def, el }]],
    controlsOf: (id) => (id === def.id ? [{ elementDef: def, el }] : []),
    bindings: () => [],
    progressOf: () => 0,
    take: () => {},
    recordSource() {},
    showFailure() {},
    revert() {},
  });
}

function claims(def) {
  const runs = runsFor(def, drawn());
  runs.claimFrom({ type: "ui.press", element_id: def.id });
  return Object.keys(runs._claims).sort();
}

function busy(def) {
  const el = drawn();
  const runs = runsFor(def, el);
  return [...macrosNamed(def)].filter((macro) => {
    runs.started({ macro_id: macro, total_steps: 1 });
    const marked = el.classList.contains("macro-busy");
    runs.ended({ macro_id: macro });
    return marked;
  }).sort();
}

function validate(project) {
  const said = {};
  for (const issue of R.validateProject(project)) {
    const found = /^Macro "(.+)" not found$/.exec(issue.message);
    if (found && issue.elementId) (said[issue.elementId] ??= []).push(found[1]);
  }
  return said;
}

function commands(elements) {
  return Object.fromEntries(elements.map((el) => [el.id, R.elementCommandActions(el).map((a) => a.device)]));
}

/** Whether anything under `node` still moves to `page`. */
function movesTo(node, page) {
  if (Array.isArray(node)) return node.some((item) => movesTo(item, page));
  if (!node || typeof node !== "object") return false;
  if (node.action === "ui.navigate" && node.page === page) return true;
  return Object.values(node).some((value) => movesTo(value, page));
}

function pageDelete({ pages, marks }) {
  const named = {};
  for (const [id, pageIds] of Object.entries(marks)) {
    named[id] = {};
    for (const pageId of pageIds) {
      const after = R.removePageAndScrubRefs(pages, pageId, [], []).pages;
      const control = after.flatMap((p) => p.elements).find((el) => el.id === id);
      named[id][pageId] = !movesTo(control, pageId);
    }
  }
  return named;
}

process.stdout.write(JSON.stringify({
  claims: Object.fromEntries(input.served.map((def) => [def.id, claims(def)])),
  busy: Object.fromEntries(input.served.map((def) => [def.id, busy(def)])),
  validate: validate(input.validate),
  commands: commands(input.commands),
  page_delete: pageDelete(input.page_delete),
}));
