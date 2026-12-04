"use strict";
/*
 * jsdom harness for the panel's Sub-page Container (openavc/web/panel/panel.js
 * and modules/subpage.js).
 *
 * Runs the real panel, bundled with esbuild, in a jsdom document. Each
 * scenario makes a panel of its own, draws a project the way the panel draws
 * one (a page draw, a frame off the socket) and says what is on screen.
 *
 * Invoked as: node subpage_harness.cjs <abs path to panel.js>
 * Prints JSON results on stdout for tests/test_subpage_container.py.
 */
const path = require("path");
const esbuild = require("esbuild");
const { JSDOM } = require("jsdom");

const panelPath = path.resolve(process.argv[2] || "");
if (!process.argv[2]) {
  console.error("usage: node subpage_harness.cjs <panel.js>");
  process.exit(2);
}

// A start() that never finishes must not end the run.
process.on("unhandledRejection", () => {});

// --- jsdom, installed as globals before the bundle loads ---------------------
const dom = new JSDOM(
  `<!DOCTYPE html><html><body>
     <div id="panel-root"></div>
     <div id="connection-status"></div>
     <div id="loading-state" style="display:none"></div>
     <div id="offline-overlay" style="display:none"></div>
   </body></html>`,
  { url: "http://localhost:8080/panel", pretendToBeVisual: true },
);
const { window } = dom;
const { document } = window;
global.window = window;
global.document = document;
global.location = window.location;
// Node's own `navigator` is a getter-only global; the panel reads the window's.
Object.defineProperty(global, "navigator", { value: window.navigator, configurable: true });
for (const name of [
  "HTMLElement", "Element", "Node", "Event", "CustomEvent", "MouseEvent",
  "KeyboardEvent", "getComputedStyle", "localStorage", "sessionStorage",
]) {
  global[name] = window[name];
}
global.requestAnimationFrame = window.requestAnimationFrame = (cb) => { cb(0); return 0; };
global.cancelAnimationFrame = window.cancelAnimationFrame = () => {};
// jsdom lays nothing out, so a `contain` box is never resized by the browser:
// each observer is kept, and a scenario fires it by hand.
const observers = [];
global.ResizeObserver = window.ResizeObserver = class {
  constructor(cb) { this.cb = cb; this.watching = true; observers.push(this); }
  observe() {}
  disconnect() { this.watching = false; }
};
global.fetch = window.fetch = async () => ({ ok: false, json: async () => ({}) });
global.WebSocket = window.WebSocket = class {
  constructor() { this.readyState = 0; }
  send() {}
  addEventListener() {}
  removeEventListener() {}
  close() {}
};

// What the panel warned about, for the scenarios that say it must.
const warnings = [];
console.warn = (...args) => { warnings.push(args.join(" ")); };

// --- bundle the real panel ---------------------------------------------------
const built = esbuild.buildSync({
  stdin: {
    // JSON.stringify writes the path as a string a Windows path survives.
    contents: `import ${JSON.stringify(panelPath)};`,
    resolveDir: path.dirname(panelPath),
    loader: "js",
  },
  bundle: true,
  format: "cjs",
  platform: "node",
  loader: { ".css": "empty" },
  write: false,
});
// eslint-disable-next-line no-new-func
const run = new Function("require", "module", "exports", built.outputFiles[0].text);
const mod = { exports: {} };
run(require, mod, mod.exports);

const results = {};
const check = (name, fn) => {
  try {
    fn();
    results[name] = { pass: true, detail: "" };
  } catch (e) {
    results[name] = { pass: false, detail: `${e.message}` };
  }
};
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };

if (!window.__openavcPanel) {
  results.app_booted = { pass: false, detail: "window.__openavcPanel missing" };
  console.log(JSON.stringify(results, null, 2));
  process.exit(0);
}
results.app_booted = { pass: true, detail: "" };
const PanelApp = window.__openavcPanel.constructor;

// --- A project, and a panel showing it ---------------------------------------

const BOX = { x: 10, y: 10, w: 80, h: 80 };

/** A page of `elements`, each placed in the one box. */
function page(id, elements, extra = {}) {
  const placements = Object.fromEntries(elements.map((el) => [el.id, BOX]));
  return {
    id, name: id, elements,
    layouts: [{ id: "landscape", orientation: "landscape", primary: true, placements, hidden: [] }],
    ...extra,
  };
}

const subpage = (id, elements, extra = {}) => page(id, elements, { page_type: "subpage", ...extra });
const label = (id, text = id) => ({ id, type: "label", text });
const container = (id, default_page, extra = {}) => ({
  id, type: "subpage_container", ...(default_page ? { default_page } : {}), ...extra,
});

/** A project of `pages`, drawn still: no page transition, no entry animation. */
function ui(pages, extra = {}) {
  return { pages, settings: { page_transition: "none", element_entry: "none" }, ...extra };
}

/** The two sub-pages most scenarios switch between, on a page holding `box`. */
function twoSubpages(extra = []) {
  return ui([
    page("main", [container("box", "sub_a")]),
    subpage("sub_a", [label("lbl_a")]),
    subpage("sub_b", [label("lbl_b")]),
    ...extra,
  ]);
}

/** A panel of its own showing `project` on `pageId`. */
function panel(project, pageId = "main", { edit = false } = {}) {
  document.getElementById("panel-root").textContent = "";
  document.querySelectorAll(".panel-overlay").forEach((el) => el.remove());
  warnings.length = 0;
  const app = new PanelApp();
  app.editMode = edit;
  app.snapshotReceived = true;
  app.uiDef = project;
  app.uiSettings = project.settings || {};
  app.currentPage = pageId;
  app.renderCurrentPage();
  return app;
}

const drawn = (id) => document.querySelector(`[data-element-id="${id}"]`);
const allDrawn = (id) => [...document.querySelectorAll(`[data-element-id="${id}"]`)];
const copies = (app, id) => app._subpages._copies(id);
const showing = (app, id) => copies(app, id).map((copy) => copy.surface.pageId);
const switchTo = (app, container_id, page_id) => app.handleMessage({ type: "ui.subpage", container_id, page_id });
const boundIds = (app) => app._surfaces.everyBinding().map((b) => b.elementDef.id);
const onScreen = (app) => app._surfaces.everyControl().map(([id]) => id);

// --- What a container draws ---------------------------------------------------

check("initial_draw_shows_default", () => {
  const app = panel(twoSubpages());
  const box = drawn("box");
  assert(box && box.classList.contains("panel-subpage"), "the container drew no box");
  assert(box.querySelector('.subpage-host [data-element-id="lbl_a"]'), "the default sub-page is not in the box");
  assert(!drawn("lbl_b"), "a sub-page nobody asked for was drawn");
  assert(showing(app, "box").join() === "sub_a", `the container shows ${showing(app, "box")}`);
  assert(onScreen(app).includes("lbl_a"), "the sub-page's control is not among the controls on screen");
});

check("switch_frame_swaps_content", () => {
  const app = panel(twoSubpages());
  switchTo(app, "box", "sub_b");
  assert(drawn("box").querySelector('[data-element-id="lbl_b"]'), "the sub-page switched to was not drawn");
  assert(!drawn("lbl_a"), "the sub-page switched from is still on screen");
  assert(showing(app, "box").join() === "sub_b", `the container shows ${showing(app, "box")}`);
  const controls = onScreen(app);
  assert(controls.includes("lbl_b") && !controls.includes("lbl_a"), "the controls on screen are not the new sub-page's");
  assert(app._surfaces.inside.length === 1, `${app._surfaces.inside.length} container surfaces after one switch`);
});

check("switch_to_a_regular_page_is_refused", () => {
  const app = panel(twoSubpages());
  switchTo(app, "box", "main");
  assert(showing(app, "box").join() === "sub_a", "a regular page was shown in a container");
  assert(drawn("lbl_a"), "the refused switch emptied the container");
  assert(warnings.some((w) => w.includes("not a sub-page")), "the refusal was not said in the console");
});

check("switch_to_unknown_id_is_ignored", () => {
  const app = panel(twoSubpages());
  switchTo(app, "box", "ghost");
  switchTo(app, "ghost_box", "sub_b");
  assert(showing(app, "box").join() === "sub_a", "a page that does not exist was shown, or a switch of another container moved this one");
  assert(drawn("lbl_a"), "the container was emptied");
});

check("navigation_to_a_subpage_does_nothing", () => {
  const app = panel(twoSubpages([page("dialog", [label("lbl_dialog")], { page_type: "overlay" })]));
  app.handleMessage({ type: "ui.navigate", page_id: "dialog" });
  const before = app._surfaces.page;
  app.handleMessage({ type: "ui.navigate", page_id: "sub_b" });
  assert(app.currentPage === "main", `the panel moved to ${app.currentPage}`);
  assert(drawn("lbl_a") && !drawn("lbl_b"), "the page on screen changed");
  // Nothing at all: the page is not drawn again, the dialog over it stays
  // open, and Back has no step to take.
  assert(app._surfaces.page === before, "the page was drawn again");
  assert(app._surfaces.overlays.length === 1 && drawn("lbl_dialog"), "the dialog over the page was closed");
  assert(app.pageHistory.length === 0, `Back was given a step: ${app.pageHistory}`);
});

check("fallback_skips_subpages_on_the_glass", () => {
  const only = ui([subpage("sub_only", [label("lbl_only")])]);
  const glass = panel(only, "sub_only");
  assert(!drawn("lbl_only"), "a project of sub-pages alone drew one as the page");
  assert(document.getElementById("panel-root").textContent.includes("No panels configured"), "the glass does not say there is no page");
  const named = panel(twoSubpages(), "sub_b");
  assert(named.currentPage === "main", `a sub-page named as the page was stood in for by ${named.currentPage}`);
  const canvas = panel(only, "sub_only", { edit: true });
  assert(canvas.currentPage === "sub_only" && drawn("lbl_only"), "the design canvas does not draw the sub-page being authored");
});

check("masters_draw_on_the_page_and_not_in_the_box", () => {
  const project = twoSubpages();
  project.master_elements = [{ id: "strip", type: "label", text: "Room 1", pages: "*", placement: BOX }];
  panel(project);
  assert(allDrawn("strip").length === 1, `the master element is drawn ${allDrawn("strip").length} times`);
  assert(!drawn("box").querySelector('[data-element-id="strip"]'), "a master element drew inside the container");
});

// --- What a container ends with -----------------------------------------------

check("host_surface_end_takes_the_container_down", () => {
  const app = panel(twoSubpages([page("other", [label("lbl_other")])]));
  const [copy] = copies(app, "box");
  app.handleMessage({ type: "ui.navigate", page_id: "other" });
  assert(copies(app, "box").length === 0, "the container outlived its page");
  assert(copy.surface.ended, "the sub-page's surface did not end with its page");
  assert(app._surfaces.inside.length === 0, "a container's surface is still held");
  assert(boundIds(app).every((id) => id === "lbl_other"), `bindings left behind: ${boundIds(app)}`);
});

check("switch_outside_a_draw_lives_on_the_original_host", () => {
  // The container is on a dialog. A switch arrives off the socket, outside
  // any draw: what it draws must end with the dialog, not with the page.
  const app = panel(ui([
    page("main", [label("lbl_main")]),
    page("dialog", [container("box", "sub_a")], { page_type: "overlay" }),
    subpage("sub_a", [label("lbl_a")]),
    subpage("sub_b", [label("lbl_b")]),
  ]));
  app.handleMessage({ type: "ui.navigate", page_id: "dialog" });
  assert(showing(app, "box").join() === "sub_a", "the dialog's container did not open");
  switchTo(app, "box", "sub_b");
  const [switched] = copies(app, "box");
  assert(switched.on === app._surfaces.overlays[0], "the switched sub-page is not on the dialog's surface");
  app.dismissOverlay();
  assert(switched.surface.ended, "the switched sub-page outlived its dialog");
  assert(copies(app, "box").length === 0 && app._surfaces.inside.length === 0, "the container is still held after its dialog closed");
  assert(!app._surfaces.page.ended, "closing the dialog ended the page");
});

check("a_switched_out_sub_page_stops_what_it_started", () => {
  const app = panel(twoSubpages());
  const [before] = copies(app, "box");
  let ended = 0;
  before.surface.onEnd(() => { ended += 1; });
  switchTo(app, "box", "sub_b");
  assert(ended === 1 && before.surface.ended, "the sub-page switched from was not ended");
  // A page left up while its container is switched for months keeps nothing
  // of the sub-pages it showed.
  const waiting = app._surfaces.page._ends.size;
  for (let i = 0; i < 6; i++) switchTo(app, "box", i % 2 ? "sub_b" : "sub_a");
  assert(app._surfaces.page._ends.size === waiting, `the page waits on ${app._surfaces.page._ends.size} things after six switches, ${waiting} before`);
  // The page ends later: the copy switched out must not be ended, or found, again.
  app._surfaces.page.end();
  assert(ended === 1, "the sub-page switched from was ended twice");
  assert(copies(app, "box").length === 0, "a container is still found after its page ended");
});

// --- Which sub-page a container shows ------------------------------------------

check("container_without_default_receives_first_switch", () => {
  const app = panel(ui([
    page("main", [container("bare_box")]),
    subpage("sub_a", [label("lbl_a")]),
  ]));
  assert(copies(app, "bare_box").length === 1, "a container with no default is not on screen");
  assert(showing(app, "bare_box")[0] === null && !drawn("lbl_a"), "a container with no default drew something");
  switchTo(app, "bare_box", "sub_a");
  assert(showing(app, "bare_box").join() === "sub_a" && drawn("lbl_a"), "its first switch did not land");
});

check("a_switch_is_remembered_for_the_next_draw", () => {
  const project = twoSubpages([page("other", [label("lbl_other")])]);
  const app = panel(project);
  switchTo(app, "box", "sub_b");
  app.renderCurrentPage({ inPlace: true });
  assert(showing(app, "box").join() === "sub_b", "a redraw in place put the default back");
  app.handleMessage({ type: "ui.navigate", page_id: "other" });
  app.handleMessage({ type: "ui.navigate", page_id: "main" });
  assert(showing(app, "box").join() === "sub_b" && drawn("lbl_b"), "leaving the page and coming back put the default back");
});

check("a_switch_that_comes_while_the_container_is_off_screen_is_kept", () => {
  // A macro switches the container, then moves the panels to its page.
  const app = panel(twoSubpages([page("other", [label("lbl_other")])]), "other");
  switchTo(app, "box", "sub_b");
  app.handleMessage({ type: "ui.navigate", page_id: "main" });
  assert(showing(app, "box").join() === "sub_b" && drawn("lbl_b"), `the container opened on ${showing(app, "box")}`);
});

check("the_idle_return_puts_every_container_back_on_its_default", () => {
  const app = panel(twoSubpages([page("other", [label("lbl_other")])]));
  // Already on the idle page: drawn again, on the default.
  switchTo(app, "box", "sub_b");
  app._returnToIdlePage("main");
  assert(showing(app, "box").join() === "sub_a", `after the idle return the container shows ${showing(app, "box")}`);
  assert(drawn("lbl_a") && !drawn("lbl_b"), "the default sub-page is not what is drawn");
  // Off screen when the panel went idle: forgotten all the same.
  switchTo(app, "box", "sub_b");
  app._returnToIdlePage("other");
  app.handleMessage({ type: "ui.navigate", page_id: "main" });
  assert(showing(app, "box").join() === "sub_a", `coming back after the idle return the container shows ${showing(app, "box")}`);
});

check("an_idle_return_with_nothing_to_put_back_draws_nothing", () => {
  const app = panel(twoSubpages());
  const before = app._surfaces.page;
  app._returnToIdlePage("main");
  assert(app._surfaces.page === before, "a panel already on its idle page, as the project set it, was drawn again");
});

check("a_new_definition_forgets_the_switch_of_a_container_it_changed", () => {
  const project = ui([
    page("main", [container("box", "sub_a"), container("box2", "sub_a")]),
    subpage("sub_a", [label("lbl_a")]),
    subpage("sub_b", [label("lbl_b")]),
  ]);
  const app = panel(project);
  switchTo(app, "box", "sub_b");
  switchTo(app, "box2", "sub_b");
  const changed = JSON.parse(JSON.stringify(project));
  changed.pages[0].elements[0].subpage_fit = "contain";
  app._takeDefinition({ type: "ui.definition", ui: changed });
  app.renderCurrentPage({ inPlace: true });
  assert(showing(app, "box").join() === "sub_a", `the changed container shows ${showing(app, "box")}`);
  assert(showing(app, "box2").join() === "sub_b", `the container left as it was shows ${showing(app, "box2")}`);
});

check("preview_shows_a_sub_page_in_the_container_the_builder_names", () => {
  const app = panel(twoSubpages());
  app._showPageAsRuntimeWould("main", [["box", "sub_b"]]);
  assert(showing(app, "box").join() === "sub_b", `previewing sub_b the container shows ${showing(app, "box")}`);
  // An edit keeps what a press switched it to: the same place again.
  switchTo(app, "box", "sub_a");
  app._showPageAsRuntimeWould("main", [["box", "sub_b"]]);
  assert(showing(app, "box").join() === "sub_a", "an edit undid a switch made in Preview");
  // Another tab: every container on its default again.
  switchTo(app, "box", "sub_b");
  app._reshowPreviewPage("main", false, []);
  assert(showing(app, "box").join() === "sub_a", `on the page's own tab the container shows ${showing(app, "box")}`);
  // A pair that names nothing is passed over.
  app._reshowPreviewPage("main", false, [["box", "main"], "junk", [7, "sub_b"]]);
  assert(showing(app, "box").join() === "sub_a", `after switches naming nothing the container shows ${showing(app, "box")}`);
});

check("stale_memory_falls_back_to_default", () => {
  const app = panel(twoSubpages());
  switchTo(app, "box", "sub_b");
  // The sub-page it was switched to goes from the project.
  app.uiDef = ui(app.uiDef.pages.filter((p) => p.id !== "sub_b"));
  app.renderCurrentPage({ inPlace: true });
  assert(showing(app, "box").join() === "sub_a" && drawn("lbl_a"), `after its sub-page was deleted the container shows ${showing(app, "box")}`);
  // And a page that became a regular page is no sub-page to show.
  app._subpages._switchedTo.set("box", "main");
  app.renderCurrentPage({ inPlace: true });
  assert(showing(app, "box").join() === "sub_a", "a remembered page that is no sub-page was shown");
});

check("cycle_draws_empty_instead_of_overflowing", () => {
  // A sub-page whose own container shows it, and two that show each other.
  const app = panel(ui([
    page("main", [container("loop_box", "sub_loop"), container("ring_box", "sub_x")]),
    subpage("sub_loop", [container("inner_box", "sub_loop")]),
    subpage("sub_x", [container("x_box", "sub_y")]),
    subpage("sub_y", [container("y_box", "sub_x"), label("lbl_y")]),
  ]));
  assert(allDrawn("inner_box").length === 1, `the sub-page that shows itself was drawn ${allDrawn("inner_box").length} times`);
  assert(showing(app, "inner_box")[0] === null, "a sub-page was drawn inside itself");
  assert(allDrawn("lbl_y").length === 1 && showing(app, "y_box")[0] === null, "two sub-pages that show each other went round again");
  assert(warnings.some((w) => w.includes("not drawn inside itself")), "the cycle was not said in the console");
  // A switch cannot make one either, and leaves the box as it was.
  switchTo(app, "y_box", "sub_y");
  assert(showing(app, "y_box")[0] === null, "a switch drew a sub-page inside itself");
});

check("a_refused_switch_keeps_what_the_container_was_switched_to", () => {
  const app = panel(ui([
    page("main", [container("outer", "sub_x")]),
    subpage("sub_x", [container("inner", "sub_a")]),
    subpage("sub_a", [label("lbl_a")]),
    subpage("sub_b", [label("lbl_b")]),
  ]));
  switchTo(app, "inner", "sub_b");
  // The container is on sub_x, so it cannot show sub_x: refused...
  switchTo(app, "inner", "sub_x");
  assert(showing(app, "inner").join() === "sub_b", `the refused switch left ${showing(app, "inner")}`);
  // ...and the next draw still shows what it was switched to before.
  app.renderCurrentPage({ inPlace: true });
  assert(showing(app, "inner").join() === "sub_b", `after a redraw the container shows ${showing(app, "inner")}`);
});

check("twin_instances_live_and_switch_together", () => {
  // One sub-page in two containers draws its own container twice.
  const app = panel(ui([
    page("main", [container("twin_a", "sub_twin"), container("twin_b", "sub_twin")]),
    subpage("sub_twin", [container("inner", "sub_leaf")]),
    subpage("sub_leaf", [label("lbl_leaf")]),
    subpage("sub_other", [label("lbl_other")]),
  ]));
  assert(showing(app, "inner").join() === "sub_leaf,sub_leaf", `the inner container shows ${showing(app, "inner")}`);
  // Each copy is drawn under sub_twin, which is refused in both.
  switchTo(app, "inner", "sub_twin");
  assert(showing(app, "inner").join() === "sub_leaf,sub_leaf", "a sub-page was shown inside itself");
  // One switch moves both copies.
  switchTo(app, "inner", "sub_other");
  assert(showing(app, "inner").join() === "sub_other,sub_other", `after the switch the copies show ${showing(app, "inner")}`);
  // A copy that was switched is still drawn under sub_twin.
  switchTo(app, "inner", "sub_twin");
  assert(showing(app, "inner").join() === "sub_other,sub_other", "after a switch, a sub-page was shown inside itself");
  assert(allDrawn("lbl_other").length === 2 && !drawn("lbl_leaf"), "the two copies do not both draw the new sub-page");
  // Switching one outer container ends the copy inside it and leaves its twin.
  switchTo(app, "twin_a", "sub_other");
  assert(showing(app, "inner").join() === "sub_other", `ending one copy left ${showing(app, "inner").length}`);
  assert(drawn("twin_b").querySelector('[data-element-id="inner"]'), "the twin lost its own container");
  app._surfaces.page.end();
  assert(copies(app, "inner").length === 0 && app._surfaces.inside.length === 0, "copies outlived the page");
});

// --- One sub-page on screen twice ----------------------------------------------
//
// The same sub-page in two containers is drawn twice under the same element
// ids. What is told to a control by its id is told to each copy, and taken
// back from each.

/** A page showing one sub-page of `elements` in two containers. */
function twins(elements) {
  return ui([
    page("main", [container("twin_a", "sub_twin"), container("twin_b", "sub_twin")]),
    subpage("sub_twin", elements),
  ]);
}

/** The two copies of a control, and a sentence saying which of them fail `holds`. */
function bothCopies(id) {
  const nodes = allDrawn(id);
  assert(nodes.length === 2, `${nodes.length} copies of ${id} on screen, not 2`);
  return {
    nodes,
    all: (holds, what) => {
      const failed = nodes.map((node, i) => (holds(node) ? null : `copy ${i + 1}`)).filter(Boolean);
      assert(failed.length === 0, `${what}: not on ${failed.join(" and ")}`);
    },
  };
}

check("an_override_shows_on_both_copies_and_clears_on_both", () => {
  const look = { key: "var.zone", states: { alarm: { bg_color: "#ff0000" } } };
  const app = panel(twins([{ id: "btn", type: "button", label: "Go", bindings: { show: { look } } }]));
  const btn = bothCopies("btn");
  const words = (node) => node.textContent.trim();
  const red = (node) => /255, 0, 0|ff0000/i.test(node.style.backgroundColor);
  app.state = { "var.zone": "alarm" };
  app.evaluateAllBindings();
  btn.all(red, "the look's colour");

  app.state["ui.btn.bg_color"] = "blue";
  app.state["ui.btn.label"] = "Stop";
  app.evaluateAllBindings(["ui.btn.bg_color", "ui.btn.label"]);
  btn.all((node) => node.style.backgroundColor === "blue", "the colour override");
  btn.all((node) => words(node) === "Stop", "the label override");

  // One override cleared: each copy gets its own words back, and its own
  // bindings drawn again under the colour still set.
  delete app.state["ui.btn.label"];
  app.evaluateAllBindings(["ui.btn.label"]);
  btn.all((node) => words(node) === "Go", "the control's own words, after the label override cleared");
  btn.all((node) => node.style.backgroundColor === "blue", "the colour override still set, after the label override cleared");

  delete app.state["ui.btn.bg_color"];
  app.evaluateAllBindings(["ui.btn.bg_color"]);
  btn.all(red, "the look's colour again, after the colour override cleared");
});

check("the_unavailable_marks_show_on_both_copies_and_clear_on_both", () => {
  const look = { key: "device.amp.power", states: { on: { bg_color: "#00ff00" } } };
  const send = { action: "device.command", device: "amp", command: "on" };
  const app = panel(twins([
    // Reads the device: marked while its reading cannot be trusted.
    { id: "reads", type: "button", label: "Power", bindings: { show: { look } } },
    // Only commands it: marked while its press cannot land.
    { id: "sends", type: "button", label: "On", action_devices: ["amp"], bindings: { do: { press: [send] } } },
  ]));
  const reads = bothCopies("reads");
  const sends = bothCopies("sends");
  app.state = { "device.amp.presence": "offline", "device.amp.power": "on" };
  app.evaluateAllBindings();
  reads.all((node) => node.classList.contains("device-offline"), "the reading's mark while the device is away");
  sends.all((node) => node.classList.contains("action-offline"), "the action's mark while the device is away");

  app.state["device.amp.presence"] = "online";
  app.evaluateAllBindings(["device.amp.presence"]);
  reads.all((node) => !node.classList.contains("device-offline"), "no reading mark once the device is back");
  sends.all((node) => !node.classList.contains("action-offline"), "no action mark once the device is back");
});

check("a_running_macro_marks_both_copies_busy_and_clears_both", () => {
  const run = { action: "macro", macro: "all_on" };
  const app = panel(twins([{ id: "btn", type: "button", label: "All On", bindings: { do: { press: [run] } } }]));
  const btn = bothCopies("btn");
  app.handleMessage({ type: "macro.started", macro_id: "all_on", total_steps: 2 });
  btn.all((node) => node.classList.contains("macro-busy"), "busy while the macro runs");
  btn.all((node) => node.getAttribute("data-macro-busy") === "all_on", "which macro it is busy with");
  app.handleMessage({ type: "macro.completed", macro_id: "all_on" });
  btn.all((node) => !node.classList.contains("macro-busy") && !node.hasAttribute("data-macro-busy"), "not busy once the macro ended");
});

check("a_frame_in_each_copy_is_told_what_changed", () => {
  const app = panel(twins([{ id: "map", type: "custom", custom_file: "room_map/index.html" }]));
  const map = bothCopies("map");
  // jsdom opens no page in a frame: each copy's window is stood in for, and
  // each is let see every key.
  const told = map.nodes.map((node) => {
    const heard = [];
    node._pluginIframe = { contentWindow: { postMessage: (msg) => heard.push(msg) } };
    node._stateFilter = () => true;
    return heard;
  });
  app._notifyPluginIframes("var.zone", "alarm");
  const want = JSON.stringify([{ type: "openavc:state", key: "var.zone", value: "alarm" }]);
  told.forEach((heard, i) => {
    assert(JSON.stringify(heard) === want, `copy ${i + 1} was told ${JSON.stringify(heard)}`);
  });
});

check("a_refused_press_keeps_its_message_clear_of_the_copy_pressed", () => {
  const press = { action: "macro", macro: "warm_up" };
  const app = panel(twins([{ id: "btn", type: "button", label: "Warm Up", bindings: { do: { press: [press] } } }]));
  const [first, second] = bothCopies("btn").nodes;
  // jsdom lays nothing out: the first copy sits low on the screen, the second high.
  first.getBoundingClientRect = () => ({ top: 600, height: 80, width: 200 });
  second.getBoundingClientRect = () => ({ top: 40, height: 80, width: 200 });
  const pressAndRefuse = (node) => {
    node.dispatchEvent(new window.MouseEvent("mousedown", { bubbles: true }));
    node.dispatchEvent(new window.MouseEvent("mouseup", { bubbles: true }));
    assert(app._lastTouchedElementId === "btn", `the press named ${app._lastTouchedElementId}`);
    app.handleMessage({ type: "error", source_type: "ui", message: "Amp refused", element_id: "btn" });
    return document.getElementById("panel-failure-message").classList.contains("at-top");
  };
  assert(pressAndRefuse(first), "the message sat at the bottom, over the low copy that was pressed");
  assert(!pressAndRefuse(second), "the message moved to the top, away from the high copy that was pressed");
  // A custom control's bridge names its own node: its touches land inside its frame.
  app._frameHost().touched("btn", first);
  assert(app._failureBand._host.touchedNode() === first, "the copy a frame's bridge named is not the one remembered");
});

check("a_copy_that_went_is_told_nothing_more", () => {
  const app = panel(ui([
    page("main", [container("twin_a", "sub_twin"), container("twin_b", "sub_twin")]),
    subpage("sub_twin", [{ id: "btn", type: "button", label: "All On" }]),
    subpage("sub_other", [label("lbl_other")]),
  ]));
  const [first] = bothCopies("btn").nodes;
  switchTo(app, "twin_a", "sub_other");
  assert(allDrawn("btn").length === 1, `${allDrawn("btn").length} copies left after one container switched away`);
  assert(onScreen(app).filter((id) => id === "btn").length === 1, "the copy that went is still among the controls on screen");
  app.state = { "ui.btn.bg_color": "blue" };
  app.evaluateAllBindings(["ui.btn.bg_color"]);
  assert(drawn("btn").style.backgroundColor === "blue", "the copy left did not take the override");
  assert(first.style.backgroundColor !== "blue", "the copy that went was drawn on");
});

// --- What a switch draws that a page draw draws --------------------------------

check("a_switched_in_sub_page_is_drawn_as_a_page_draw_draws_it", () => {
  const framed = {
    id: "frame", type: "group",
    style: { border_width: 4, border_color: "#ff0000", border_style: "solid" },
  };
  const busy = {
    id: "btn", type: "button", label: "Run", parent: "frame",
    bindings: { do: { press: [{ action: "macro", macro: "warm_up" }] } },
  };
  const reading = { id: "lbl_b", type: "label", text: "", bindings: { show: { value: { key: "var.source" } } } };
  const project = (first) => ui([
    page("main", [container("box", first)]),
    subpage("sub_a", [label("lbl_a")]),
    subpage("sub_b", [framed, busy, reading]),
  ]);
  const start = (app) => {
    app.state = { "var.source": "Camera 2" };
    app.handleMessage({ type: "macro.started", macro_id: "warm_up" });
  };
  const look = () => ({
    outline: drawn("frame").style.outline,
    border: drawn("frame").style.borderWidth,
    busy: drawn("btn").classList.contains("macro-busy"),
    text: drawn("lbl_b").textContent,
  });

  // As a page draw draws it: the sub-page is the container's default.
  const drawnByPage = panel(project("sub_b"));
  start(drawnByPage);
  drawnByPage.renderCurrentPage({ inPlace: true });
  const wanted = look();
  assert(wanted.outline && wanted.busy && wanted.text === "Camera 2", `the page draw itself is not what this scenario expects: ${JSON.stringify(wanted)}`);

  // As a switch draws it.
  const switched = panel(project("sub_a"));
  start(switched);
  switchTo(switched, "box", "sub_b");
  const got = look();
  assert(JSON.stringify(got) === JSON.stringify(wanted), `a switch drew ${JSON.stringify(got)}, a page draw ${JSON.stringify(wanted)}`);
});

check("a_sub_page_paints_its_own_background_and_only_its_own", () => {
  const app = panel(ui([
    page("main", [container("box", "sub_plain", { style: { bg_color: "#112233" } })]),
    subpage("sub_plain", [label("lbl_plain")]),
    subpage("sub_red", [label("lbl_red")], { background: { color: "#aa0000" } }),
  ]));
  const content = () => drawn("box").querySelector(".subpage-content");
  assert(!content().style.background && !content().style.backgroundColor, `a sub-page with no background painted ${content().style.cssText}`);
  switchTo(app, "box", "sub_red");
  assert(/170, 0, 0|aa0000/i.test(content().style.cssText), `a sub-page's own background was not painted: ${content().style.cssText}`);
});

check("a_custom_sub_page_draws_its_frame_in_the_box", () => {
  // The author's own markup for a sub-page fills the container's box, by the
  // frame a custom page fills the screen with, and none of its elements draw.
  const custom = subpage("sub_map", [label("lbl_unseen")], {
    render_mode: "custom", custom_file: "room_map/index.html",
  });
  const app = panel(ui([page("main", [container("box", "sub_a")]), subpage("sub_a", [label("lbl_a")]), custom]));
  switchTo(app, "box", "sub_map");
  const frame = drawn("box").querySelector(".subpage-content > .panel-custom-page");
  assert(frame, `the box holds ${drawn("box").querySelector(".subpage-content").innerHTML.slice(0, 200)}`);
  assert(frame.dataset.elementId === "sub_map", `the frame answers to ${frame.dataset.elementId}`);
  assert(!drawn("lbl_unseen"), "a custom sub-page drew its elements too");
  switchTo(app, "box", "sub_a");
  assert(!document.querySelector(".panel-custom-page") && drawn("lbl_a"), "the frame outlived its sub-page");
});

check("a_container_takes_its_colour_from_state", () => {
  const look = { key: "var.zone", states: { alarm: { bg_color: "#ff0000" } } };
  const app = panel(ui([
    page("main", [container("box", "sub_a", { bindings: { show: { look } } })]),
    subpage("sub_a", [label("lbl_a")]),
  ]));
  app.state = { "var.zone": "alarm" };
  app.evaluateAllBindings(["var.zone"]);
  assert(/255, 0, 0|ff0000/i.test(drawn("box").style.cssText), `the box did not take its state's colour: ${drawn("box").style.cssText}`);
  assert(drawn("lbl_a"), "drawing the box's colour took its sub-page away");
});

check("a_ui_file_change_redraws_a_sub_page_that_draws_one", () => {
  const custom = { id: "map", type: "custom", custom_file: "room_map/index.html" };
  const redraws = (project) => {
    const app = panel(project);
    app.embedded = false;
    let drawn = 0;
    app.renderCurrentPage = () => { drawn += 1; };
    app._takeFilesVersion({ type: "ui.files", version: 2 });
    return drawn;
  };
  const showing = (sub) => ui([page("main", [container("box", "sub_a")]), subpage("sub_a", sub)]);
  assert(redraws(showing([custom])) === 1, "a custom control on a sub-page in a container kept its old file");
  assert(redraws(showing([label("lbl_a")])) === 0, "a panel with no file from ui/ on screen was drawn again");
});

check("contain_keeps_the_screen_shape_and_fill_takes_the_box", () => {
  const real = window.HTMLElement.prototype.getBoundingClientRect;
  let size = { width: 400, height: 400 };
  window.HTMLElement.prototype.getBoundingClientRect = () => size;
  observers.length = 0;
  try {
    const app = panel(ui([
      page("main", [container("fitted", "sub_a", { subpage_fit: "contain" }), container("filled", "sub_b")]),
      subpage("sub_a", [label("lbl_a")]),
      subpage("sub_b", [label("lbl_b")]),
    ]));
    const fitted = drawn("fitted").querySelector(".subpage-content");
    const filled = drawn("filled").querySelector(".subpage-content");
    assert(filled.classList.contains("subpage-content-fill") && !filled.style.width, "a container left to fill was sized");
    assert(fitted.classList.contains("subpage-content-contain"), "the contain box is not marked");
    // The screen is 1024 by 768: 4:3 in a square box is as wide as the box.
    assert(fitted.style.width === "400px" && fitted.style.height === "300px", `sized ${fitted.style.width} by ${fitted.style.height}`);
    size = { width: 800, height: 300 };
    observers.filter((o) => o.watching).forEach((o) => o.cb());
    assert(fitted.style.width === "400px" && fitted.style.height === "300px", `after its box changed: ${fitted.style.width} by ${fitted.style.height}`);
    const watching = observers.filter((o) => o.watching).length;
    assert(watching === 1, `${watching} boxes are watched, of one contain container`);
    app._surfaces.page.end();
    assert(observers.every((o) => !o.watching), "the box is still watched after its page ended");
  } finally {
    window.HTMLElement.prototype.getBoundingClientRect = real;
  }
});

check("the_arrangement_drawn_is_the_host_s_again_after_a_container", () => {
  const tall = subpage("sub_tall", [label("lbl_tall")]);
  tall.layouts = [{ ...tall.layouts[0], id: "portrait", orientation: "portrait" }];
  const app = panel(ui([page("main", [container("box", "sub_tall"), label("lbl_after")]), tall]));
  assert(drawn("lbl_tall"), "the sub-page with a portrait arrangement alone was not drawn");
  assert(app._drawnOrientation === "landscape", `after the container the page draws as ${app._drawnOrientation}`);
});

console.log(JSON.stringify(results, null, 2));
process.exit(0);
