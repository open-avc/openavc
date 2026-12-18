"use strict";
/*
 * jsdom harness for the panel's Web Page element (openavc/web/panel/panel.js
 * and modules/web.js).
 *
 * Runs the real panel, bundled with esbuild, in a jsdom document. Each
 * scenario makes a panel of its own, draws a project the way the panel draws
 * one and says what is on screen.
 *
 * jsdom loads no frame and lays nothing out, so what is checked here is what
 * the panel writes: which address a frame is given, with which permissions,
 * what the box says instead, the frame's box for a chosen part of the page.
 * What a browser then does with those (a page boxed off, a touch landing
 * where it is aimed, a scroll that does not move) is tests/e2e's.
 *
 * Invoked as: node web_harness.cjs <abs path to panel.js>
 * Prints JSON results on stdout for tests/test_web_frame.py.
 */
const path = require("path");
const esbuild = require("esbuild");
const { JSDOM } = require("jsdom");

const panelPath = path.resolve(process.argv[2] || "");
if (!process.argv[2]) {
  console.error("usage: node web_harness.cjs <panel.js>");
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
global.ResizeObserver = window.ResizeObserver = class {
  observe() {}
  disconnect() {}
};
global.fetch = window.fetch = async () => ({ ok: false, json: async () => ({}) });
global.WebSocket = window.WebSocket = class {
  constructor() { this.readyState = 0; }
  send() {}
  addEventListener() {}
  removeEventListener() {}
  close() {}
};

// jsdom gives every node a size of nothing. A Web Page element's box is
// BOX_W by BOX_H here, which is what the frame's box is worked out from.
const BOX_W = 400;
const BOX_H = 300;
for (const [prop, size] of [["clientWidth", BOX_W], ["clientHeight", BOX_H]]) {
  Object.defineProperty(window.HTMLElement.prototype, prop, {
    configurable: true,
    get() { return this.classList.contains("panel-web") ? size : 0; },
  });
}

// The window's listeners and repeating timers, so a scenario can say what the
// panel is listening for and can run a timer without waiting for it.
const listening = { message: 0, blur: 0 };
const realAdd = window.addEventListener.bind(window);
const realRemove = window.removeEventListener.bind(window);
window.addEventListener = (type, fn, opts) => {
  if (type in listening) listening[type] += 1;
  return realAdd(type, fn, opts);
};
window.removeEventListener = (type, fn, opts) => {
  if (type in listening) listening[type] -= 1;
  return realRemove(type, fn, opts);
};
const intervals = new Map();
let nextInterval = 1;
window.setInterval = (fn, ms) => { intervals.set(nextInterval, { fn, ms }); return nextInterval++; };
window.clearInterval = (id) => { intervals.delete(id); };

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
const scenarios = [];
const check = (name, fn) => { scenarios.push([name, fn]); };
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
const same = (got, want, what) => assert(got === want, `${what}: ${JSON.stringify(got)}, not ${JSON.stringify(want)}`);

if (!window.__openavcPanel) {
  results.app_booted = { pass: false, detail: "window.__openavcPanel missing" };
  console.log(JSON.stringify(results, null, 2));
  process.exit(0);
}
results.app_booted = { pass: true, detail: "" };
const PanelApp = window.__openavcPanel.constructor;

// --- A project, and a panel showing it ---------------------------------------

const PLACE = { x: 10, y: 10, w: 80, h: 80 };
const CAMERA = "https://camera.local/ui";
const OTHER = "https://other.example/stream3";

/** A page of `elements`, each placed in the one box. */
function page(id, elements) {
  const placements = Object.fromEntries(elements.map((el) => [el.id, PLACE]));
  return {
    id, name: id, elements,
    layouts: [{ id: "landscape", orientation: "landscape", primary: true, placements, hidden: [] }],
  };
}

const web = (extra = {}) => ({ id: "box", type: "web", url: CAMERA, ...extra });
const bound = (extra = {}) => web({ bindings: { show: { value: { source: "state", key: "var.stream" } } }, ...extra });

let showing = null;

/** A panel of its own showing `elements` on its one page, with `state` already
 *  held. The panel before it leaves the screen first, as a closed tab does. */
function panel(elements, { state = {}, edit = false, pages = [] } = {}) {
  if (showing) showing._clearScreen({ transition: "none" });
  document.getElementById("panel-root").textContent = "";
  warnings.length = 0;
  const app = new PanelApp();
  showing = app;
  app.editMode = edit;
  app.snapshotReceived = true;
  app.state = { ...state };
  app.uiDef = {
    pages: [page("main", elements), ...pages],
    settings: { page_transition: "none", element_entry: "none" },
  };
  app.uiSettings = app.uiDef.settings;
  app.currentPage = "main";
  app.renderCurrentPage();
  return app;
}

const box = (id = "box") => document.querySelector(`[data-element-id="${id}"]`);
const frame = (id = "box") => box(id)?.querySelector("iframe") ?? null;
const said = (id = "box") => box(id)?.querySelector(".web-note")?.textContent ?? null;
const address = (id = "box") => frame(id)?.getAttribute("src") ?? null;

/** Change what the panel holds and let it draw, as a state.update frame does. */
function change(app, changes) {
  app.handleMessage({ type: "state.update", changes });
}

/** Take keys away, as a state.delete frame does. */
function drop(app, keys) {
  for (const key of keys) delete app.state[key];
  app.evaluateAllBindings();
}

const tick = () => new Promise((done) => setTimeout(done, 0));

// --- What is drawn ------------------------------------------------------------

check("no_url_says_so", () => {
  panel([{ id: "box", type: "web" }]);
  assert(box() && box().classList.contains("panel-web"), "the element drew no box");
  assert(!frame(), "a frame was drawn with no address to show");
  same(said(), "Web Page (no URL set)", "what the box says");
});

check("frame_is_given_the_address_and_boxed", () => {
  const app = panel([web()]);
  assert(frame(), "no frame was drawn");
  same(address(), CAMERA, "the frame's address");
  same(frame().getAttribute("sandbox"), "allow-scripts", "the frame's sandbox");
  same(frame().getAttribute("allow"), "autoplay; encrypted-media", "what the frame is allowed");
  assert(!frame().hasAttribute("allowfullscreen"), "the frame may cover the panel");
  assert(app._surfaces.everyControl().some(([id]) => id === "box"), "the element is not among the controls on screen");
});

check("ticked_permissions_reach_the_frame", () => {
  panel([web({ sandbox_permissions: ["allow-popups", "allow-forms"] })]);
  same(frame().getAttribute("sandbox"), "allow-scripts allow-forms allow-popups", "the frame's sandbox");
});

check("a_permission_not_offered_is_never_given", () => {
  panel([web({ sandbox_permissions: ["allow-top-navigation", "allow-same-origin", 7, "ALLOW-FORMS", "allow-downloads"] })]);
  same(frame().getAttribute("sandbox"), "allow-scripts allow-same-origin", "the frame's sandbox");
});

check("permissions_that_are_no_list_give_scripts_alone", () => {
  panel([web({ sandbox_permissions: "allow-same-origin" })]);
  same(frame().getAttribute("sandbox"), "allow-scripts", "the frame's sandbox");
});

check("the_design_canvas_shows_the_page", () => {
  panel([web()], { edit: true });
  same(address(), CAMERA, "the address on the design canvas");
});

// --- Nothing is said to the page, and nothing it says is heard ------------------

check("nothing_is_said_to_the_page", () => {
  const app = panel([bound()], { state: { "var.stream": OTHER, "device.amp.power": "on" } });
  const node = box();
  assert(!node._pluginIframe && !node._stateFilter && !node._pluginMessageHandler,
    "the element carries a bridged frame's fields, so the panel's pushes would reach it");
  const posted = [];
  Object.defineProperty(frame(), "contentWindow", {
    configurable: true,
    value: { postMessage: (...args) => posted.push(args) },
  });
  change(app, { "device.amp.power": "off", "var.other": 3 });
  app.handleMessage({ type: "state.delete", keys: ["var.other"] });
  app._repaint();
  same(posted.length, 0, "messages posted to the page");
});

check("nothing_the_page_says_is_listened_for", () => {
  panel([{ id: "lbl", type: "label", text: "x" }]);
  const without = listening.message;
  panel([web(), web({ id: "box2" })]);
  same(listening.message, without, "message listeners with two Web Page elements on screen");
});

// --- Which address shows ------------------------------------------------------

check("a_bound_key_holding_nothing_leaves_the_elements_own_url", () => {
  panel([bound()]);
  same(address(), CAMERA, "the address with the bound key unset");
});

check("a_bound_key_at_draw_time_is_shown", () => {
  panel([bound()], { state: { "var.stream": OTHER } });
  same(address(), OTHER, "the address drawn with the key already set");
});

check("a_bound_key_changing_switches_the_page", () => {
  const app = panel([bound()]);
  change(app, { "var.stream": OTHER });
  same(address(), OTHER, "the address after the key was set");
  change(app, { "var.stream": "" });
  same(address(), CAMERA, "the address after the key was emptied");
});

check("the_same_address_is_not_loaded_again", () => {
  const app = panel([bound()], { state: { "var.stream": OTHER } });
  const first = frame();
  change(app, { "var.stream": `  ${OTHER} `, "var.unrelated": 1 });
  app.evaluateUiOverrides();
  assert(frame() === first, "the frame was replaced though the address did not change");
});

check("an_override_switches_the_page", () => {
  const app = panel([web()]);
  change(app, { "ui.box.url": OTHER });
  same(address(), OTHER, "the address with ui.box.url set");
});

check("an_override_beats_the_binding_which_beats_the_url", () => {
  const app = panel([bound()], { state: { "var.stream": "https://bound.example/a" } });
  same(address(), "https://bound.example/a", "the address with the bound key set");
  change(app, { "ui.box.url": "https://override.example/b" });
  same(address(), "https://override.example/b", "the address with both set");
  change(app, { "var.stream": "https://bound.example/c" });
  same(address(), "https://override.example/b", "the address after the bound key moved under the override");
});

check("an_override_at_draw_time_is_shown", () => {
  panel([bound()], { state: { "var.stream": "https://bound.example/a", "ui.box.url": OTHER } });
  same(address(), OTHER, "the address drawn with the override already set");
});

check("clearing_an_override_puts_back_what_was_under_it", () => {
  const app = panel([bound()], { state: { "var.stream": "https://bound.example/a", "ui.box.url": OTHER } });
  app.handleMessage({ type: "state.delete", keys: ["ui.box.url"] });
  same(address(), "https://bound.example/a", "the address after the override was cleared");
  drop(app, ["var.stream"]);
  same(address(), CAMERA, "the address after the bound key went too");
});

check("a_url_override_on_another_control_does_nothing", () => {
  const app = panel([{ id: "btn", type: "button", label: "Power" }], { state: { "ui.btn.url": OTHER } });
  app.evaluateUiOverrides();
  assert(box("btn").textContent.includes("Power"), "the button lost its words");
  assert(!box("btn").querySelector("iframe"), "a button grew a frame");
});

check("the_other_overrides_still_reach_a_web_page", () => {
  const app = panel([web()]);
  change(app, { "ui.box.visible": false });
  same(box().style.display, "none", "the box's display with ui.box.visible false");
  app.handleMessage({ type: "state.delete", keys: ["ui.box.visible"] });
  same(box().style.display, "", "the box's display once cleared");
  same(address(), CAMERA, "the address after the element was hidden and shown");
});

// --- What is refused, from all three places -----------------------------------

const NOT_WEB = "This URL cannot be shown. A Web Page URL starts with http:// or https://.";
const OWN = "This is the OpenAVC system's own address, which a Web Page element does not show.";

check("an_address_that_is_not_http_is_refused_wherever_it_comes_from", () => {
  for (const bad of ["javascript:alert(1)", "data:text/html,x", "camera.local/ui", "/programmer", "file:///etc/hosts", "https://"]) {
    panel([web({ url: bad })]);
    assert(!frame(), `the element's own url ${bad} was given to a frame`);
    same(said(), NOT_WEB, `what the box says for ${bad}`);

    const byKey = panel([bound()]);
    change(byKey, { "var.stream": bad });
    assert(!frame(), `the bound key's ${bad} was given to a frame`);
    same(said(), NOT_WEB, `what the box says for a bound ${bad}`);

    const byOverride = panel([web()]);
    change(byOverride, { "ui.box.url": bad });
    assert(!frame(), `the override's ${bad} was given to a frame`);
    same(said(), NOT_WEB, `what the box says for an overriding ${bad}`);
  }
});

check("a_refused_override_does_not_fall_back_to_the_url_under_it", () => {
  // Showing the page underneath would hide that the override is wrong.
  const app = panel([web()]);
  change(app, { "ui.box.url": "javascript:alert(1)" });
  assert(!frame(), "the element's own page shows under a refused override");
});

check("this_systems_own_address_is_refused_wherever_it_comes_from", () => {
  // The harness panel is open at http://localhost:8080/panel.
  for (const own of [
    "http://localhost:8080/programmer", "http://LOCALHOST:8080/", "https://localhost:8080/panel",
    "http://127.0.0.1:8080/programmer", "http://[::1]:8080/", "http://127.9.9.9:8080/x", "http://2130706433:8080/",
    "http://user:pw@localhost:8080/programmer",
  ]) {
    panel([web({ url: own, sandbox_permissions: ["allow-same-origin"] })]);
    assert(!frame(), `the element's own url ${own} was given to a frame`);
    same(said(), OWN, `what the box says for ${own}`);

    const byKey = panel([bound()]);
    change(byKey, { "var.stream": own });
    assert(!frame(), `the bound key's ${own} was given to a frame`);

    const byOverride = panel([web()]);
    change(byOverride, { "ui.box.url": own });
    assert(!frame(), `the override's ${own} was given to a frame`);
  }
});

check("another_port_or_name_is_another_address", () => {
  for (const other of ["http://localhost:1880/ui", "http://localhost/", "http://192.168.1.10:8080/panel", "http://localhost.example:8080/"]) {
    panel([web({ url: other })]);
    same(address(), other, "the frame's address");
  }
});

check("a_page_that_moved_to_this_systems_own_address_is_taken_down", () => {
  panel([web({ sandbox_permissions: ["allow-same-origin"] })]);
  const first = frame();
  // What the panel finds when the page in the frame has sent it on to the
  // panel's own address: a frame it can read the address of.
  Object.defineProperty(first, "contentWindow", {
    configurable: true,
    value: { location: { href: "http://localhost:8080/programmer" } },
  });
  first.dispatchEvent(new window.Event("load"));
  assert(!frame(), "the frame is still up");
  same(said(), "This page moved to the OpenAVC system's own address, which a Web Page element does not show.", "what the box says");
});

check("a_page_at_another_address_stays_up_when_it_loads", () => {
  panel([web()]);
  const first = frame();
  Object.defineProperty(first, "contentWindow", {
    configurable: true,
    value: { get location() { throw new Error("SecurityError"); } },
  });
  first.dispatchEvent(new window.Event("load"));
  assert(frame() === first, "a page the panel cannot see into was taken down");
  assert(!box().querySelector(".web-loading"), "the loading note is still up after the page arrived");
});

// A refused page fires no load on the panel app's WebView or on an iPad
// (an untrusted certificate, an http:// page on an https:// panel), so
// "Loading page..." would stay up for good. With no page after a while the
// box says it could not be shown; a page arriving later still takes the
// words down.
check("a_page_that_never_arrives_says_it_could_not_be_shown", () => {
  const realTimeout = global.setTimeout;
  const timers = [];
  global.setTimeout = (fn, ms) => { timers.push({ fn, ms }); return timers.length; };
  try {
    panel([web()]);
  } finally {
    global.setTimeout = realTimeout;
  }
  const loading = () => box().querySelector(".web-loading")?.textContent ?? null;
  same(loading(), "Loading page...", "the box before the wait is up");
  const wait = timers.find((timer) => timer.ms === 20000);
  assert(wait, "nothing waits for the page to arrive");
  wait.fn();
  same(loading(), "This page could not be shown here.", "the box once the wait is up");
  assert(frame(), "the frame stays, in case the page arrives late");
  frame().dispatchEvent(new window.Event("load"));
  same(loading(), null, "the box once a page arrived late");
});

check("a_frame_no_longer_shown_takes_nothing_down_when_it_loads", () => {
  const app = panel([web()]);
  const first = frame();
  change(app, { "ui.box.url": OTHER });
  Object.defineProperty(first, "contentWindow", {
    configurable: true,
    value: { location: { href: "http://localhost:8080/programmer" } },
  });
  first.dispatchEvent(new window.Event("load"));
  same(address(), OTHER, "the address after the old frame's load");
});

// --- Which part of the page shows ---------------------------------------------

check("no_part_chosen_leaves_the_frame_the_box", () => {
  panel([web()]);
  same(frame().getAttribute("style"), null, "the frame's own style");
  assert(!frame().hasAttribute("scrolling"), "the frame was told not to scroll");
});

check("a_chosen_part_sizes_scales_and_shifts_the_frame", () => {
  // 1200 wide in a 400 box is a third; twice that; from 300 across, 500 down.
  panel([web({ web_page_width: 1200, web_zoom: 200, web_left: 300, web_top: 500 })]);
  const style = frame().style;
  same(style.width, "1200px", "the frame's width");
  same(style.height, "950px", "the frame's height");
  same(style.transform, "translate(-200px, -333.33px) scale(0.6667)", "the frame's transform");
  same(style.transformOrigin, "0 0", "where the frame is scaled from");
  same(style.position, "absolute", "the frame's position");
});

check("zoom_alone_draws_the_page_at_the_boxs_width", () => {
  panel([web({ web_zoom: 150 })]);
  const style = frame().style;
  same(style.width, "400px", "the frame's width");
  same(style.height, "200px", "the frame's height");
  same(style.transform, "translate(0px, 0px) scale(1.5)", "the frame's transform");
});

check("left_never_goes_past_the_pages_right_edge", () => {
  // At a zoom of 1 the whole width shows, so there is nowhere to go.
  panel([web({ web_page_width: 1200, web_left: 500 })]);
  same(frame().style.transform, "translate(0px, 0px) scale(0.3333)", "the frame's transform at a zoom of 1");
  // At a zoom of 2 half the page's width shows: 600 across is the most.
  panel([web({ web_page_width: 1200, web_zoom: 200, web_left: 5000 })]);
  same(frame().style.transform, "translate(-400px, 0px) scale(0.6667)", "the frame's transform at a zoom of 2");
});

check("a_page_height_makes_the_pages_window_taller_than_the_box_reaches", () => {
  // 1200 wide in a 400 by 300 box shows 900 of the page's height: the window
  // would end there, and is 1600 tall instead. The view is where it was.
  panel([web({ web_page_width: 1200, web_page_height: 1600 })]);
  const style = frame().style;
  same(style.width, "1200px", "the frame's width");
  same(style.height, "1600px", "the frame's height");
  same(style.transform, "translate(0px, 0px) scale(0.3333)", "the frame's transform");
});

check("a_page_height_under_what_the_box_shows_changes_nothing", () => {
  // From 500 down, the box reaches 500 + 900: a window 1000 tall would stop
  // short of the box's bottom and leave it blank.
  panel([web({ web_page_width: 1200, web_top: 500, web_page_height: 1000 })]);
  same(frame().style.height, "1400px", "the frame's height");
});

check("a_page_height_alone_is_a_part_chosen", () => {
  panel([web({ web_page_height: 900 })]);
  const style = frame().style;
  same(style.width, "400px", "the frame's width");
  same(style.height, "900px", "the frame's height");
  same(style.transform, "translate(0px, 0px) scale(1)", "the frame's transform");
});

check("a_number_outside_its_range_is_held_to_it", () => {
  // The Builder's unsaved draft is drawn too, and no loader has read it: a
  // width under the least is the least, a zoom over the most is the most.
  panel([web({ web_page_width: 50, web_zoom: 5000, web_left: -3, web_top: "12" })]);
  const style = frame().style;
  same(style.width, "200px", "the frame's width");
  same(style.height, "27px", "the frame's height");
  same(style.transform, "translate(0px, -240px) scale(20)", "the frame's transform");
});

check("words_where_a_number_goes_are_read_as_not_set", () => {
  panel([web({ web_page_width: "wide", web_zoom: null, web_left: "", web_top: {} })]);
  same(frame().getAttribute("style"), null, "the frame's own style");
});

check("scroll_lock_is_on_the_frame_before_it_loads", () => {
  panel([web({ web_scroll_lock: true })]);
  same(frame().getAttribute("scrolling"), "no", "the frame's scrolling");
  panel([web({ web_scroll_lock: "yes" })]);
  assert(!frame().hasAttribute("scrolling"), "a lock that is not true locked the frame");
});

// --- Somebody using the page --------------------------------------------------

/** A panel whose idle timer says how often it was reset. */
function counted(elements, opts) {
  const app = panel(elements, opts);
  app.resets = 0;
  app.resetIdleTimer = () => { app.resets += 1; };
  return app;
}

const asker = () => [...intervals.values()].find((timer) => timer.ms === 2000);

check("a_first_touch_in_the_page_counts_as_somebody_there", () => {
  const app = counted([web()]);
  Object.defineProperty(document, "activeElement", { configurable: true, get: () => frame() });
  window.dispatchEvent(new window.Event("blur"));
  delete document.activeElement;
  same(app.resets, 1, "idle timer resets after the window lost focus to the frame");
});

check("the_window_losing_focus_elsewhere_does_not", () => {
  const app = counted([web()]);
  window.dispatchEvent(new window.Event("blur"));
  same(app.resets, 0, "idle timer resets after the window lost focus to something else");
});

check("a_touch_the_browser_reports_counts_as_somebody_there", () => {
  const app = counted([web()]);
  assert(asker(), "nothing asks the browser whether the page was touched");
  Object.defineProperty(window.navigator, "userActivation", { configurable: true, value: { isActive: false } });
  asker().fn();
  same(app.resets, 0, "idle timer resets while the browser reports no touch");
  window.navigator.userActivation.isActive = true;
  asker().fn();
  same(app.resets, 1, "idle timer resets once the browser reports a touch");
  delete window.navigator.userActivation;
  asker().fn();
  same(app.resets, 1, "idle timer resets in a browser that cannot say");
});

check("nothing_is_asked_with_no_frame_on_screen", () => {
  panel([{ id: "lbl", type: "label", text: "x" }]);
  const without = listening.blur;
  assert(!asker(), "the browser is asked with no Web Page element drawn");
  const app = counted([web()], { pages: [page("plain", [{ id: "lbl", type: "label", text: "x" }])] });
  same(listening.blur, without + 1, "blur listeners with a frame on screen");
  assert(asker(), "nothing asks the browser with a frame on screen");
  app.handleMessage({ type: "ui.navigate", page_id: "plain" });
  same(listening.blur, without, "blur listeners after leaving the page");
  assert(!asker(), "the browser is still asked after the frame went");
  // A refused address draws no frame, so there is nothing to watch.
  counted([web({ url: "javascript:alert(1)" })]);
  assert(!asker(), "the browser is asked though no frame is on screen");
});

// --- A redraw -----------------------------------------------------------------

/** Run `fn` in a browser that can move a frame without it loading again. */
async function withMoveBefore(fn) {
  window.Element.prototype.moveBefore = function moveBefore(node, before) { return this.insertBefore(node, before); };
  try {
    await fn();
  } finally {
    delete window.Element.prototype.moveBefore;
    await tick();
  }
}

check("a_redraw_keeps_the_frame_where_the_browser_can_move_it", () => withMoveBefore(async () => {
  const app = panel([web()]);
  const first = frame();
  app.renderCurrentPage({ inPlace: true });
  await tick();
  assert(frame() === first, "the page was given a new frame by a redraw");
  assert(first.isConnected && box().contains(first), "the kept frame is not in the element's new box");
  assert(!box().querySelector(".web-loading"), "a page that never left says it is loading");
}));

check("two_redraws_in_one_go_keep_the_frame", () => withMoveBefore(async () => {
  // The second redraw sets the frame aside again before the first has put it
  // back: it is the second's to put back, and nobody else's to throw away.
  const app = panel([web()]);
  const first = frame();
  app.renderCurrentPage({ inPlace: true });
  app.renderCurrentPage({ inPlace: true });
  await tick();
  assert(frame() === first, "the page was given a new frame by two redraws in a row");
  assert(first.isConnected && box().contains(first), "the kept frame is not in the element's new box");
}));

check("a_redraw_moves_the_view_without_a_new_frame", () => withMoveBefore(async () => {
  const app = panel([web({ web_page_width: 1200 })]);
  const first = frame();
  app.uiDef.pages[0].elements[0] = web({ web_page_width: 800, web_top: 100 });
  app.renderCurrentPage({ inPlace: true });
  await tick();
  assert(frame() === first, "changing what part shows loaded the page again");
  same(first.style.width, "800px", "the kept frame's width");
  same(first.style.transform, "translate(0px, -50px) scale(0.5)", "the kept frame's transform");
  app.uiDef.pages[0].elements[0] = web();
  app.renderCurrentPage({ inPlace: true });
  await tick();
  assert(frame() === first, "clearing the part loaded the page again");
  same(first.getAttribute("style"), null, "the kept frame's own style once no part is chosen");
}));

check("a_redraw_with_another_address_or_permission_loads_anew", () => withMoveBefore(async () => {
  const app = panel([web()]);
  const first = frame();
  app.uiDef.pages[0].elements[0] = web({ sandbox_permissions: ["allow-forms"] });
  app.renderCurrentPage({ inPlace: true });
  await tick();
  assert(frame() !== first, "a frame kept its old permissions through a redraw that changed them");
  same(frame().getAttribute("sandbox"), "allow-scripts allow-forms", "the new frame's sandbox");
  const second = frame();
  app.uiDef.pages[0].elements[0] = web({ sandbox_permissions: ["allow-forms"], web_scroll_lock: true });
  app.renderCurrentPage({ inPlace: true });
  await tick();
  assert(frame() !== second, "a frame was kept through a redraw that locked its scrolling");
  assert(!first.isConnected && !second.isConnected, "a frame nobody took back is still in the document");
}));

check("a_master_keeps_its_page_across_a_page_move_that_draws_it", () => withMoveBefore(async () => {
  const app = panel([{ id: "lbl", type: "label", text: "x" }], {
    pages: [page("plain", [{ id: "lbl2", type: "label", text: "y" }])],
  });
  app.uiDef.master_elements = [{ ...web(), id: "cam_master", pages: "*", placement: { x: 0, y: 0, w: 20, h: 20 } }];
  app.renderCurrentPage({ inPlace: true });
  await tick();
  const first = frame("cam_master");
  assert(first, "the master drew no frame");
  app.handleMessage({ type: "ui.navigate", page_id: "plain" });
  await tick();
  assert(frame("cam_master") === first && first.isConnected, "a page move loaded the master's page anew");
  app.uiDef.master_elements[0].pages = ["plain"];
  app.handleMessage({ type: "ui.navigate", page_id: "main" });
  await tick();
  assert(!first.isConnected, "the master's frame outlived a move to a page that does not draw it");
}));

check("the_idle_return_loads_a_used_page_afresh_and_keeps_an_untouched_one", () => withMoveBefore(async () => {
  const app = panel([web(), web({ id: "box2", url: OTHER })]);
  const [used, untouched] = [frame(), frame("box2")];
  // Nobody used either: nothing is drawn again.
  app._returnToIdlePage("main");
  await tick();
  assert(frame() === used && frame("box2") === untouched, "an idle return with nothing to put back loaded a page");
  // Somebody used the first: the window lost its focus to that frame.
  Object.defineProperty(document, "activeElement", { configurable: true, get: () => used });
  window.dispatchEvent(new window.Event("blur"));
  delete document.activeElement;
  app._returnToIdlePage("main");
  await tick();
  assert(frame() && frame() !== used && !used.isConnected, "the page somebody used was not loaded afresh");
  same(address(), CAMERA, "the used page's frame after the idle return");
  assert(frame("box2") === untouched, "the page nobody used was loaded again");
  assert(!app._webWatch.anyUsed(), "the page loaded afresh still counts as used");
}));

check("leaving_the_page_keeps_nothing", () => withMoveBefore(async () => {
  const app = panel([web()], { pages: [page("plain", [{ id: "lbl", type: "label", text: "x" }])] });
  const first = frame();
  app.handleMessage({ type: "ui.navigate", page_id: "plain" });
  await tick();
  assert(!first.isConnected, "the frame outlived the page it was on");
  app.handleMessage({ type: "ui.navigate", page_id: "main" });
  await tick();
  assert(frame() && frame() !== first, "the page did not load anew on coming back");
}));

check("a_redraw_loads_anew_where_the_browser_cannot_move_a_frame", async () => {
  const app = panel([web()]);
  const first = frame();
  app.renderCurrentPage({ inPlace: true });
  await tick();
  assert(frame() && frame() !== first, "the redraw drew no new frame");
  assert(!first.isConnected, "the old frame is still in the document");
  same(address(), CAMERA, "the new frame's address");
});

(async () => {
  for (const [name, fn] of scenarios) {
    try {
      await fn();
      results[name] = { pass: true, detail: "" };
    } catch (e) {
      results[name] = { pass: false, detail: `${e.message}` };
    }
  }
  console.log(JSON.stringify(results, null, 2));
  process.exit(0);
})();
