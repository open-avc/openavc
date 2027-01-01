"use strict";
// Runs the Builder's page review (pageReview.ts, bundled on the fly with
// the esbuild already in openavc/web/programmer/node_modules) over a set of projects
// handed in as JSON, and prints its findings. The Python wrapper runs the same
// projects through openavc/ui/page_review.py and compares message for message.
//
// The point of the comparison is that a human and the AI must not reach
// different verdicts about the same file. Both surfaces read the same measured
// numbers, but two implementations of the same arithmetic drift the moment one
// of them is edited -- and the drift is silent, because each side looks right
// on its own.
//
// argv[2] = path to pageReview.ts
// argv[3] = path to a JSON file: { projects: { "<case name>": <project>, ... },
//   themes: { "<case name>": <what its theme gives each control type>, ... } }
const fs = require("fs");
const path = require("path");

const reviewPath = process.argv[2];
const casesPath = process.argv[3];

const esbuild = require("esbuild");
const built = esbuild.buildSync({
  entryPoints: [reviewPath],
  bundle: true,
  format: "cjs",
  platform: "node",
  write: false,
  logLevel: "silent",
});
const moduleObj = { exports: {} };
const fn = new Function(
  "exports", "require", "module", "__filename", "__dirname",
  built.outputFiles[0].text,
);
fn(moduleObj.exports, require, moduleObj, reviewPath, path.dirname(reviewPath));
const H = moduleObj.exports;

const { projects, themes } = JSON.parse(fs.readFileSync(casesPath, "utf8"));
const out = {};

for (const [name, project] of Object.entries(projects)) {
  const theme = themes[name]?.slider;
  const findings = [];
  // Pages in order, then masters in order -- the same walk the Python side
  // makes, so a difference in the lists is a difference in the verdicts and
  // never a difference in how they were collected.
  const masters = project.ui.master_elements || [];
  // Each page in the box it is drawn in: a dialog, a sidebar and a sub-page
  // are measured in theirs, as the Python side's PageFrames answers.
  const frames = H.pageFrames(project.ui, project.macros, () => themes[name] ?? {});
  for (const page of project.ui.pages) {
    for (const f of H.reviewPage(page, { theme, masters, frame: frames.of(page) })) {
      findings.push({ element_id: f.elementId, kind: f.kind, message: f.message });
    }
  }
  for (const master of masters) {
    for (const f of H.reviewMasterElement(master, theme)) {
      findings.push({ element_id: f.elementId, kind: f.kind, message: f.message });
    }
  }
  out[name] = findings;
}

process.stdout.write(JSON.stringify(out));
