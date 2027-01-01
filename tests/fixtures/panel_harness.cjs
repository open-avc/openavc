/*
 * jsdom harness for openavc/web/panel/panel.js regression tests.
 *
 * Loads the real panel.js into a jsdom window and exercises the behaviours
 * fixed in the bug-fix campaign. Each test throws on failure; results are
 * emitted as JSON on stdout for the pytest wrapper (tests/test_panel_js.py)
 * to assert on. Invoked as:
 *   node --experimental-vm-modules panel_harness.cjs <abs path to panel.js>
 * with NODE_PATH at openavc/web/programmer/node_modules so `require('jsdom')`
 * resolves.
 */
const fs = require('fs');
const vm = require('vm');
const { pathToFileURL, fileURLToPath } = require('url');
const { JSDOM } = require('jsdom');

const path = require('path');

const panelPath = process.argv[2];

// The real stylesheets, inlined. jsdom won't resolve the @import, so the two
// files are concatenated by hand. This is what lets the layout scenarios below
// assert on *computed* style — the stacking rule that keeps elements in front
// of the page background lives in CSS and nothing in JS would catch its loss.
const panelDir = path.dirname(panelPath);
const css = [
    fs.readFileSync(path.join(panelDir, 'panel-elements.css'), 'utf8'),
    fs.readFileSync(path.join(panelDir, 'panel.css'), 'utf8').replace(/@import[^;]*;/g, ''),
].join('\n');

const dom = new JSDOM(
    `<!DOCTYPE html><html><head><style>${css}</style></head><body>
        <div id="panel-root"></div>
        <div id="connection-status"></div>
        <div id="offline-overlay"></div>
        <div id="loading-state"></div>
    </body></html>`,
    { url: 'http://localhost:8080/panel', runScripts: 'outside-only', pretendToBeVisual: true },
);
const { window } = dom;
const { document } = window;

// --- Stubs the panel code touches at construction / in the paths under test ---
// Records what it was handed, and the response it gave, so a scenario can
// assert on the headers the session bridge (modules/session.js, installed by
// panel.js) attaches and on what the bridge hands back. The bridge binds THIS
// as its originalFetch when panel.js loads, which is the only way to see them
// from outside.
window.__fetchCalls = [];
// jsdom ships Headers but neither Request nor fetch. The session bridge asks
// `input instanceof Request` to find headers on a Request argument, and
// without the global that line is a ReferenceError rather than a false.
if (!window.Request) window.Request = class Request {};
window.fetch = async (input, init) => {
    const response = { ok: false, json: async () => ({}) };
    window.__fetchCalls.push({ input, init, response });
    return response;
};
window.__harnessFetch = window.fetch;
window.requestAnimationFrame = (cb) => { cb(0); return 0; };        // run binding batches synchronously
window.cancelAnimationFrame = () => {};
class FakeWS { constructor() { this.readyState = 1; } send() {} close() {} }
FakeWS.OPEN = 1;
window.WebSocket = FakeWS;
// jsdom ships no CSS namespace. CSS.escape as the CSSOM spec defines it, so a
// selector the panel builds from an element id is the one a browser builds.
if (!window.CSS) window.CSS = {};
if (!window.CSS.escape) {
    window.CSS.escape = (value) => {
        const s = String(value);
        const n = s.length;
        let out = '';
        const first = n ? s.charCodeAt(0) : 0;
        for (let i = 0; i < n; i++) {
            const c = s.charCodeAt(i);
            if (c === 0) { out += '�'; continue; }
            if ((c >= 0x1 && c <= 0x1F) || c === 0x7F
                || (i === 0 && c >= 0x30 && c <= 0x39)
                || (i === 1 && c >= 0x30 && c <= 0x39 && first === 0x2D)) {
                out += `\\${c.toString(16)} `;
                continue;
            }
            if (i === 0 && n === 1 && c === 0x2D) { out += `\\${s.charAt(i)}`; continue; }
            if (c >= 0x80 || c === 0x2D || c === 0x5F || (c >= 0x30 && c <= 0x39)
                || (c >= 0x41 && c <= 0x5A) || (c >= 0x61 && c <= 0x7A)) {
                out += s.charAt(i);
                continue;
            }
            out += `\\${s.charAt(i)}`;
        }
        return out;
    };
}
if (!window.Audio) window.Audio = window.HTMLAudioElement;
// jsdom doesn't implement media playback; make play() a resolved no-op.
window.HTMLMediaElement.prototype.play = function () { return Promise.resolve(); };
window.HTMLMediaElement.prototype.pause = function () {};

/**
 * Run panel.js and the modules it imports inside the jsdom window's own
 * context, so the panel runs as a browser runs it: strict, with jsdom's window
 * as its global, its imports resolved relative to each file. Linking is
 * asynchronous, and jsdom has already fired DOMContentLoaded by the time it
 * finishes, so it is fired again here: a browser runs a module script before
 * that event, which is when the panel's start-up listener expects it.
 */
let panelModules = new Map();
/** The exports of one of the panel's modules (`modules/<name>`), as the panel linked it. */
function panelModule(name) {
    const file = [...panelModules.keys()].find((f) => f.endsWith(`${path.sep}modules${path.sep}${name}`));
    return panelModules.get(file).namespace;
}

async function loadPanel(entry) {
    const context = dom.getInternalVMContext();
    const modules = new Map();
    const load = (file) => {
        if (!modules.has(file)) {
            modules.set(file, new vm.SourceTextModule(fs.readFileSync(file, 'utf8'),
                { context, identifier: pathToFileURL(file).href }));
        }
        return modules.get(file);
    };
    panelModules = modules;
    const root = load(entry);
    await root.link((specifier, referrer) =>
        load(path.resolve(path.dirname(fileURLToPath(referrer.identifier)), specifier)));
    await root.evaluate();
    document.dispatchEvent(new window.Event('DOMContentLoaded'));
}

// Set once the panel has loaded, before any scenario runs.
// The session bridge replaced window.fetch with its credential-attaching
// wrapper when panel.js loaded. Held here because a later scenario reassigns window.fetch for its own purposes,
// and the auth scenarios must exercise the real wrapper whatever ran first.
let patchedFetch;
let PanelApp;
const mkApp = () => new PanelApp();

function assert(cond, msg) { if (!cond) throw new Error(msg || 'assertion failed'); }

// --- What a style writes onto a node, called the way the panel calls it ----
//
// The paint scenarios reach the panel's style writers through these, so the
// pins below say what is drawn, not where the code that draws it lives.
const paint = () => panelModule('paint.js');
const paintStyle = (node, style) => paint().applyStyle(node, style);
const paintPicture = (node, ref, opts) => paint().applyImageEffect(node, ref, opts);
const paintFrameless = (node) => paint().applyFrameless(node);
const clearColours = (node, rest) => paint().clearStateColours(node, rest);
const sanitizeValue = (value) => paint().sanitizeCssValue(value);
const sanitizeUrl = (url) => paint().sanitizeCssUrl(url);
const assetUrl = (ref) => panelModule('base_path.js').assetUrl(ref);
// Whether a reading can be believed, and the device a key reports from.
const availability = () => panelModule('availability.js');
const layout = () => panelModule('layout.js');

// --- The level controls (slider and fader), as a page draws them -----------
//
// The scenarios below drive the nodes a slider or fader drew and the value
// binding it registered, so they say what the control does, not how its code
// is laid out. The step snap is reached through `snapToStep`.
const snapToStep = (value, step) => panelModule('level.js').snapToStep(value, step);

/** A slider or fader drawn by the panel, and the value binding it registered. */
function drawnLevel(app, def) {
    const node = app.renderElement(def);
    return { node, b: app.bindings.find((x) => x.elementDef === def) };
}

/**
 * The level pins: what each slider and fader drew and sent, step by step, in
 * panel_level_pins.json, recorded the way the paint pins are.
 */
const LEVEL_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_level_pins.json'), 'utf8'));

/** The live sender's clock: performance.now and the timers, moved by hand. */
function withFakeClock(run) {
    const perf = window.performance;
    const real = { set: window.setTimeout, clear: window.clearTimeout };
    let now = 1000;
    let seq = 0;
    const timers = new Map();
    perf.now = () => now;
    window.setTimeout = (fn, ms) => {
        seq += 1;
        timers.set(seq, { at: now + (Number(ms) || 0), fn });
        return seq;
    };
    window.clearTimeout = (id) => { timers.delete(id); };
    const advance = (ms) => {
        const until = now + ms;
        for (;;) {
            const due = [...timers].filter(([, t]) => t.at <= until)
                .sort((a, b) => a[1].at - b[1].at || a[0] - b[0])[0];
            if (!due) break;
            timers.delete(due[0]);
            now = due[1].at;
            due[1].fn();
        }
        now = until;
    };
    try {
        return run(advance);
    } finally {
        delete perf.now;
        window.setTimeout = real.set;
        window.clearTimeout = real.clear;
    }
}

/**
 * Every node under `node`, by position (`r`, then child indexes): its tag and
 * attribute names in order (`@`), each attribute (`@name`) and its own text (`#`).
 */
function nodeSnapshot(node) {
    const out = {};
    const walk = (n, at) => {
        out[`${at}@`] = [n.tagName.toLowerCase(), ...[...n.attributes].map((a) => a.name)].join(' ');
        for (const a of n.attributes) out[`${at}@${a.name}`] = a.value;
        const text = [...n.childNodes].filter((c) => c.nodeType === 3).map((c) => c.data).join('');
        if (text) out[`${at}#`] = text;
        [...n.children].forEach((c, i) => walk(c, `${at}.${i}`));
    };
    walk(node, 'r');
    return out;
}

/** A frame the panel sent, as one line. */
const frameLine = ({ type, element_id: id, value, ...rest }) =>
    `${type} ${id} ${JSON.stringify(value)}${Object.keys(rest).length ? ` ${JSON.stringify(rest)}` : ''}`;

/** Two drawn lists compared whole, in order. */
function sameWords(got, want, what) {
    assert(JSON.stringify(got) === JSON.stringify(want), `${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
}

/**
 * A level control on a page of its own, live unless `edit`, with a recorder:
 * `look()` notes what changed on its nodes since the last look (`c`:
 * everything, the first time), the range input's position (`p`), and every
 * frame sent since (`s`). `before(app)` runs before the page is drawn.
 */
function levelMount(def, { state, edit, before } = {}) {
    const app = mkApp();
    app.editMode = !!edit;
    const sent = [];
    app.send = (frame) => sent.push(frame);
    if (before) before(app);
    renderProject(app, project({
        elements: [def], placements: { [def.id]: { x: 5, y: 5, w: 30, h: 30 } },
    }));
    app.state = { ...(state || {}) };
    app.evaluateAllBindings(Object.keys(app.state));
    const m = { app, sent, seen: {}, steps: [] };
    m.node = () => app.root.querySelector(`[data-element-id="${def.id}"]`);
    // One key and its value, or several keys at once (one batch, as the
    // server writes a device's `connected` with its `presence`).
    m.set = (key, value) => {
        const changes = typeof key === 'object' ? key : { [key]: value };
        for (const [k, v] of Object.entries(changes)) {
            if (v === undefined) delete app.state[k];
            else app.state[k] = v;
        }
        app.evaluateAllBindings(Object.keys(changes));
    };
    m.look = () => {
        const now = nodeSnapshot(m.node());
        const changed = {};
        for (const k of new Set([...Object.keys(m.seen), ...Object.keys(now)])) {
            if (m.seen[k] !== now[k]) changed[k] = now[k] ?? null;
        }
        m.seen = now;
        const step = {};
        if (Object.keys(changed).length) step.c = changed;
        const input = m.node().querySelector('input');
        if (input) step.p = input.value;
        if (sent.length) step.s = sent.splice(0).map(frameLine);
        m.steps.push(step);
    };
    return m;
}

/** The readings every level pin case is taken through, the device going away and back. */
function levelReadings(m, key) {
    m.look();
    for (const value of [60, 250, -5, null]) { m.set(key, value); m.look(); }
    m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' }); m.look();
    m.set(key, 30); m.look();
    m.set({ 'device.d.connected': true, 'device.d.presence': 'online' }); m.look();
    m.set(key, undefined); m.look();
    m.set(key, '55'); m.look();
    for (const value of [true, false, '', 'abc', 42]) { m.set(key, value); m.look(); }
}

/** One pin case: mounted, taken through the readings, then `gestures`; a throw is pinned as its last step. */
function levelCase(got, def, opts, gestures) {
    let m;
    try {
        m = levelMount(def, opts);
        levelReadings(m, LEVEL_KEY);
        gestures(m);
    } catch (e) {
        (m ? m.steps : []).push({ threw: String(e && e.message) });
    }
    got[def.id] = m ? m.steps : [{ threw: 'mount' }];
}

const LEVEL_KEY = 'device.d.v';
const levelDef = (type) => (id, extra) => ({ id, type, bindings: { show: { value: { key: LEVEL_KEY } } }, ...extra });
const LIVE_WITH_READING = { state: { 'device.d.connected': true, 'device.d.presence': 'online', [LEVEL_KEY]: 40 } };
const LIVE_NO_READING = { state: { 'device.d.connected': true, 'device.d.presence': 'online' } };

/**
 * The paint pins: what each case drew when it was pinned, in
 * panel_paint_pins.json. Compared whole, so a value, a missing write or a
 * change of order fails. PAINT_PINS_RECORD=<file> writes what this run drew
 * instead, for reading by eye before it replaces the pins.
 */
const PAINT_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_paint_pins.json'), 'utf8'));
const recordedPins = {};
function comparePins(group, got, expected) {
    if (process.env.PAINT_PINS_RECORD) { recordedPins[group] = got; return; }
    const wrong = Object.keys({ ...expected, ...got })
        .filter((k) => JSON.stringify(got[k]) !== JSON.stringify(expected?.[k]))
        .map((k) => `${k}: got ${JSON.stringify(got[k])}, pinned ${JSON.stringify(expected?.[k])}`);
    assert(wrong.length === 0, `${group}: ${wrong.join(' ;; ')}`);
}

// --- Layout-scenario helpers ------------------------------------------------

/** jsdom's window size is writable; the panel picks a layout from it. */
function setViewport(w, h) {
    Object.defineProperty(window, 'innerWidth', { value: w, configurable: true });
    Object.defineProperty(window, 'innerHeight', { value: h, configurable: true });
}
setViewport(1280, 800);

function el(id, type, extra) {
    return Object.assign({ id, type, label: id }, extra || {});
}

/** A panel framed by the Programmer to be tried out: the app, and what it asked the server for. */
function triedOut() {
    const previousUrl = window.location.href;
    const ownParent = Object.getOwnPropertyDescriptor(window, 'parent');
    const realFetch = window.fetch;
    const fetched = [];
    Object.defineProperty(window, 'parent', { value: { postMessage() {} }, configurable: true });
    window.history.replaceState({}, '', '/panel/?preview=1&tryout=1&page=main');
    window.fetch = (url, ...rest) => { fetched.push(String(url)); return realFetch(url, ...rest); };
    const app = mkApp();
    return {
        app,
        fetched,
        done() {
            window.fetch = realFetch;
            window.history.replaceState({}, '', previousUrl);
            if (ownParent) Object.defineProperty(window, 'parent', ownParent);
            else delete window.parent;
        },
    };
}

/** A minimal 0.8.0 project: one page, one primary landscape layout. */
function project({ elements, placements, background, snap, extraLayouts }) {
    const layouts = [{
        id: 'landscape', orientation: 'landscape', primary: true,
        placements: placements || {}, hidden: [],
    }].concat(extraLayouts || []);
    return {
        ui: {
            settings: {},
            master_elements: [],
            pages: [{
                id: 'main', name: 'Main', page_type: 'page',
                background: background || null,
                snap: snap || { enabled: false, x: 100 / 12, y: 100 / 8 },
                elements: elements || [],
                layouts,
            }],
        },
    };
}

/** A button in Toggle mode: the "Mute Ch 1" an integrator builds. */
function toggleButton(id, key, onValue, extra) {
    return Object.assign({
        id, type: 'button', label: id,
        style: { bg_color: '#424242' },
        bindings: { do: { press: [{
            action: 'device.command', device: 'amp', command: 'mute_on',
            mode: 'toggle', toggle_key: key, toggle_value: onValue,
            off_action: { action: 'device.command', device: 'amp', command: 'mute_off' },
        }] } },
    }, extra || {});
}

/** The failure band is appended to the shared document and outlives a
 *  scenario, so anything asserting on it starts from no band at all. */
function clearFailureBand() {
    const band = document.getElementById('panel-failure-message');
    if (band) band.remove();
}

function renderProject(app, proj) {
    app.uiDef = proj.ui;
    app.uiSettings = proj.ui.settings || {};
    app.currentPage = proj.ui.pages[0].id;
    app.snapshotReceived = true;
    app.renderCurrentPage();
}

/**
 * One look evaluation on a bare element, in edit mode unless `live` is set:
 * edit mode is where the panel records the authored slot its words came from,
 * and where no device is ever unreachable. The element starts out reading
 * "Own" in its own grey.
 */
function runLook(method, type, binding, value, { ownStyle, state, live } = {}) {
    const app = mkApp();
    app.editMode = !live;
    app.currentPage = 'main';
    app.state = value === undefined ? {} : { [binding.key]: value };
    Object.assign(app.state, state || {});
    const element = document.createElement('div');
    element.setAttribute('data-element-id', 'probe');
    element.textContent = 'Own';
    document.body.appendChild(element);
    const elementDef = {
        id: 'probe', type, label: 'Own', text: 'Own', target_page: 'elsewhere',
        style: { bg_color: '#555555', ...(ownStyle || {}) },
    };
    try {
        app[method]({ type: 'look', element, elementDef, binding: JSON.parse(JSON.stringify(binding)) });
        return {
            bg: element.style.backgroundColor,
            text: element.textContent,
            path: JSON.parse(element.getAttribute('data-avc-text-src') || 'null'),
        };
    } finally {
        element.remove();
    }
}

const LOOK_OWN_BG = 'rgb(85, 85, 85)';
const LOOK_ENTRIES = {
    A: { label: 'A', bg_color: '#110000' },
    B: { label: 'B', bg_color: '#002200' },
    C: { label: 'C', bg_color: '#000033' },
    E: { label: 'E', bg_color: '#440044' },
};
const LOOK_BG = { A: 'rgb(17, 0, 0)', B: 'rgb(0, 34, 0)', C: 'rgb(0, 0, 51)', E: 'rgb(68, 0, 68)' };
const LOOK_STATES = { key: 'var.v', default_state: 'off', states: { on: LOOK_ENTRIES.A, off: LOOK_ENTRIES.B, 1: LOOK_ENTRIES.C } };
const LOOK_BLANK = { key: 'var.v', states: { on: LOOK_ENTRIES.A, '': LOOK_ENTRIES.E } };
const LOOK_BARE = { key: 'var.v', states: { on: LOOK_ENTRIES.A } };
const LOOK_DEFAULT_AND_BLANK = {
    key: 'var.v', default_state: 'off', states: { on: LOOK_ENTRIES.A, off: LOOK_ENTRIES.B, '': LOOK_ENTRIES.E },
};
const LOOK_NULL_ENTRY = { key: 'var.v', default_state: 'off', states: { on: null, off: LOOK_ENTRIES.B } };
const twoState = (equals) => ({
    key: 'var.v', condition: { equals }, style_active: LOOK_ENTRIES.A, style_inactive: LOOK_ENTRIES.B,
});
// [what, binding, state value, entry it draws (null: the control's own look),
//  the authored slot its words come from]
const LOOK_CASES = [
    ['a matching state', LOOK_STATES, 'on', 'A', ['states', 'on']],
    ['a state is matched apart from case when none matches exactly', LOOK_STATES, 'ON', 'A', ['states', 'on']],
    ['a boolean picks the state that means it', LOOK_BLANK, true, 'A', ['states', 'on']],
    ['an unknown value takes the default', LOOK_STATES, 'zzz', 'B', ['states', 'off']],
    ['null takes the default', LOOK_STATES, null, 'B', ['states', 'off']],
    ['no value takes the default', LOOK_STATES, undefined, 'B', ['states', 'off']],
    ['a number matches its words', LOOK_STATES, 1, 'C', ['states', '1']],
    ['no default: null is the blank state', LOOK_BLANK, null, 'E', ['states', '']],
    ['no default: an unknown value is the blank state', LOOK_BLANK, 'zzz', 'E', ['states', '']],
    ['no default and no blank state: its own look', LOOK_BARE, 'zzz', null, null],
    ['null takes the default over a blank state', LOOK_DEFAULT_AND_BLANK, null, 'B', ['states', 'off']],
    ['an empty value takes the blank state', LOOK_DEFAULT_AND_BLANK, '', 'E', ['states', '']],
    ['a blank entry draws the default but names its own state', LOOK_NULL_ENTRY, 'on', 'B', ['states', 'on']],
    ['two-state: equal apart from case is active', twoState('On'), 'on', 'A', ['style_active']],
    ['two-state: anything else is inactive', twoState('On'), 'off', 'B', ['style_inactive']],
    ['two-state: no value is inactive', twoState('On'), undefined, 'B', ['style_inactive']],
    ['two-state: a number matches its words', twoState('1'), 1, 'A', ['style_active']],
    ['two-state: true matches TRUE', twoState('TRUE'), true, 'A', ['style_active']],
    ['two-state: null is not the word null', twoState('null'), null, 'B', ['style_inactive']],
    ['two-state with no condition: nothing is active',
        { key: 'var.v', style_active: LOOK_ENTRIES.A, style_inactive: LOOK_ENTRIES.B }, 'undefined', 'B', ['style_inactive']],
    ['two-state with no inactive look: its own look',
        { key: 'var.v', condition: { equals: 'x' }, style_active: LOOK_ENTRIES.A }, 'y', null, null],
    ['two-state with no active look: its own look',
        { key: 'var.v', condition: { equals: 'x' }, style_inactive: LOOK_ENTRIES.B }, 'x', null, null],
];

/**
 * Every LOOK_CASES row through one look evaluator. Image and Container have no
 * words, so only their colour is read. Where nothing is picked, a label keeps
 * the words it had and records no source, while a page nav and a button write
 * their own label back.
 */
function checkLookTable(method, type) {
    const words = type !== 'image' && type !== 'group';
    for (const [what, binding, value, pick, slot] of LOOK_CASES) {
        const r = runLook(method, type, binding, value);
        const bg = pick ? LOOK_BG[pick] : LOOK_OWN_BG;
        assert(r.bg === bg, `${what}: colour ${bg}, got ${r.bg}`);
        if (!words) continue;
        const text = pick || 'Own';
        const path = pick
            ? ['bindings', 'show', 'look', ...slot, 'label']
            : (type === 'label' ? null : ['label']);
        assert(r.text === text, `${what}: words "${text}", got "${r.text}"`);
        assert(JSON.stringify(r.path) === JSON.stringify(path),
            `${what}: words from ${JSON.stringify(path)}, got ${JSON.stringify(r.path)}`);
    }
}

function startupPage(id) {
    const page = project({ elements: [el(`${id}_heading`, 'label', { text: `${id} heading` })] }).ui.pages[0];
    return { ...page, id, name: id };
}

function openingPanel(pages, query = '') {
    const previousUrl = window.location.href;
    window.history.replaceState({}, '', '/panel/' + query);
    const app = mkApp();
    window.history.replaceState({}, '', previousUrl);
    // Use the opening wire messages, without renderProject's explicit page
    // selection. The theme is already settled so this render is synchronous.
    app.theme.firstSettled = true;
    app.handleMessage({ type: 'state.snapshot', state: {} });
    app.handleMessage({ type: 'ui.definition', ui: { ...project({}).ui, pages } });
    return app;
}

// Match the server's ui.page reply. A no-op send stub hides double navigation.
function navigationPanel() {
    const pages = ['home', 'details', 'help'].map(startupPage);
    pages[2].page_type = 'overlay';
    const app = openingPanel(pages);
    app.ws = { readyState: 1, send(raw) {
        const msg = JSON.parse(raw);
        if (msg.type === 'ui.page') {
            app.handleMessage({ type: 'ui.navigate', page_id: msg.page_id });
        }
    } };
    return app;
}

/** A theme shaped like the eight built-ins: the page background is a `var(name)`
 *  reference into the theme's own variables, which is what a project override
 *  has to reach. `page_defaults` is overridable so a scenario can swap in a
 *  gradient. */
function themeWithPageDefaults(pageDefaults) {
    return {
        id: 'slate',
        variables: { panel_bg: '#1e2a3a', accent: '#1976D2' },
        element_defaults: {},
        page_defaults: pageDefaults || { background_color: 'var(panel_bg)' },
    };
}

/** The project the page-background scenarios draw: one button, and settings naming the
 *  inline theme so the theme is applied synchronously. */
function themedProject(settings) {
    const proj = project({
        elements: [el('b1', 'button')],
        placements: { b1: { x: 0, y: 0, w: 10, h: 10 } },
    });
    proj.ui.settings = Object.assign({ theme_id: 'slate' }, settings || {});
    return proj;
}

// --- Panel-access helpers ---------------------------------------------------

/** The waiting screen is appended to the shared document and outlives a
 *  scenario, so anything asserting on it starts from none at all. */
function clearAccessOverlay() {
    const overlay = document.getElementById('panel-access-overlay');
    if (overlay) overlay.remove();
}

/**
 * A fake server for start(): `answers` are the check-in bodies handed out in
 * order (the last one repeats; `null` is a 503), `claim` is what the
 * admin-password route answers, and `calls` records every request and every
 * socket in the order the page made them. `restore()` puts the real stubs
 * back; `settle()` lets the page's awaits run.
 */
function accessRig(answers) {
    const rig = { answers: answers.slice(), calls: [], claim: null };
    const savedFetch = window.fetch;
    const savedWS = window.WebSocket;
    window.fetch = async (url, init) => {
        const u = String(url);
        rig.calls.push({ url: u, init: init || {} });
        if (u.includes('/api/panel/access/claim')) {
            const answer = rig.claim
                || { status: 401, body: { detail: 'That password is not correct.' } };
            return { ok: answer.status < 300, status: answer.status, json: async () => answer.body };
        }
        if (u.includes('/api/panel/access')) {
            const body = rig.answers.length > 1 ? rig.answers.shift() : rig.answers[0];
            if (body === null) return { ok: false, status: 503, json: async () => ({}) };
            return { ok: true, status: 200, json: async () => body };
        }
        return { ok: false, status: 404, json: async () => ({}) };
    };
    class RecordingWS extends FakeWS {
        constructor(url, protocols) {
            super();
            rig.calls.push({ ws: url, protocols: protocols || null });
        }
    }
    RecordingWS.OPEN = 1;
    window.WebSocket = RecordingWS;
    rig.restore = () => {
        window.fetch = savedFetch;
        window.WebSocket = savedWS;
    };
    rig.settle = async (rounds = 8) => {
        for (let i = 0; i < rounds; i++) await new Promise((r) => setTimeout(r, 0));
    };
    return rig;
}

const PENDING_ANSWER = {
    access: 'approved', status: 'pending', code: '482-915', space: 'Executive Boardroom',
};

// --- Remote Access helpers --------------------------------------------------

// What the cloud answers, as bare text, for a session that is gone.
const REMOTE_ACCESS_ENDED = 'Remote access ended. Open a new session from the portal.';

// Which answers and closes mean a Remote Access session ended: one case file,
// which the Programmer's remoteSessionEnded.test.ts runs through its own copy
// of the rule.
const REMOTE_SESSION_CASES = JSON.parse(
    fs.readFileSync(path.join(__dirname, 'remote_session_ended_cases.json'), 'utf8'));

/** A reply shaped as a case of the case file says. */
function replyFor(c) {
    const res = reply(c.status, c.body, false);
    res.headers = new window.Headers(c.content_type ? { 'content-type': c.content_type } : {});
    return res;
}

/** An answer shaped like fetch's. `json` marks it as the system's own: its
 *  API answers every error as JSON, and the cloud's refusals are bare text. */
function reply(status, body, json) {
    return {
        ok: status < 300,
        status,
        headers: new window.Headers(json ? { 'content-type': 'application/json' } : {}),
        text: async () => body,
        json: async () => JSON.parse(body),
    };
}

/** Run `fn` on a page at `path`, then put the address back. The panel reads
 *  its path when it asks, not when it starts, so it stays set throughout. */
async function atPath(path, fn) {
    const previous = window.location.href;
    window.history.replaceState({}, '', path);
    try {
        return await fn();
    } finally {
        window.history.replaceState({}, '', previous);
    }
}

/**
 * A server that gives every request `answer` (an Error is a network failure)
 * and counts the sockets opened. `fetched` is every URL asked, in order.
 */
function remoteRig(answer) {
    const rig = { answer, fetched: [], sockets: 0 };
    const savedFetch = window.fetch;
    const savedWS = window.WebSocket;
    window.fetch = async (url) => {
        rig.fetched.push(String(url));
        if (rig.answer instanceof Error) throw rig.answer;
        return rig.answer;
    };
    class CountingWS extends FakeWS {
        constructor() {
            super();
            rig.sockets++;
        }
    }
    CountingWS.OPEN = 1;
    window.WebSocket = CountingWS;
    rig.restore = () => {
        window.fetch = savedFetch;
        window.WebSocket = savedWS;
    };
    rig.settle = async (rounds = 8) => {
        for (let i = 0; i < rounds; i++) await new Promise((r) => setTimeout(r, 0));
    };
    return rig;
}

/** Drop `app`'s socket with `code`, and return the reconnect delays the close
 *  scheduled (none run). */
function dropSocket(app, code, reason = '') {
    const scheduled = [];
    const realSetTimeout = window.setTimeout;
    window.setTimeout = (fn, ms) => { scheduled.push(ms); return 0; };
    try {
        app.ws.onclose({ code, reason });
    } finally {
        window.setTimeout = realSetTimeout;
    }
    return scheduled;
}

/** A connected panel at `address`. `drop()` closes its socket and runs the
 *  reconnect that schedules; `calls` is what the page then opened, in order;
 *  `answer`, `refuse` and `limit` settle the request it is waiting on. */
function reconnectRig(address) {
    const previous = window.location.href;
    const saved = { fetch: window.fetch, WS: window.WebSocket, set: window.setTimeout };
    const calls = [];
    let waiting = null;
    let limit = null;
    dom.reconfigure({ url: address });
    window.fetch = (url, init) => new Promise((resolve, reject) => {
        calls.push(String(url));
        waiting = { resolve, reject };
        init.signal.addEventListener('abort', () => { calls.push('given up'); reject(new Error('aborted')); });
    });
    window.WebSocket = class extends FakeWS { constructor() { super(); calls.push('socket'); } };
    window.WebSocket.OPEN = 1;
    const app = mkApp();
    app.connect();
    calls.length = 0;
    return {
        calls,
        drop() {
            const scheduled = [];
            window.setTimeout = (fn) => { scheduled.push(fn); return 0; };
            app.ws.onclose({ code: 1006, reason: '' });
            scheduled.shift()();
            limit = scheduled.shift();
            window.setTimeout = saved.set;
        },
        answer: (response) => waiting.resolve(response),
        refuse: () => waiting.reject(new TypeError('Failed to fetch')),
        limit: () => limit(),
        settle: async () => { for (let i = 0; i < 8; i++) await new Promise((r) => saved.set.call(window, r, 0)); },
        restore() {
            window.fetch = saved.fetch;
            window.WebSocket = saved.WS;
            window.setTimeout = saved.set;
            resetAfterDrop(app);
            dom.reconfigure({ url: previous });
        },
    };
}

/** A dropped socket leaves the shared document offline; the scenarios after
 *  this one expect it as the document started. */
/** The server serves the panel's socket: its first message, the snapshot. */
function served(app) {
    app.ws.onmessage({ data: JSON.stringify({ type: 'state.snapshot', state: {} }) });
}

function resetAfterDrop(app) {
    app.access.hide();
    clearAccessOverlay();
    document.getElementById('offline-overlay').classList.remove('visible');
    if (app.root) app.root.style.pointerEvents = '';
}
const APPROVED_ANSWER = { access: 'approved', status: 'approved', name: 'Room 101 wall' };

const tests = {
    page_nav_opens_one_overlay_per_press() {
        const app = navigationPanel();
        app.renderPageNav(el('help_nav', 'page_nav', { target_page: 'help' })).click();
        assert(app.overlayStack.length === 1, 'one tap must open one overlay');
        assert(document.querySelectorAll('.panel-overlay').length === 1,
            'the reply must not draw a second copy');
        app.dismissAllOverlays();
    },

    page_nav_back_dismisses_without_leaving_the_page_behind() {
        const app = navigationPanel();
        app.navigateToPage('details');
        app.navigateToPage('help');
        app.renderPageNav(el('back_nav', 'page_nav', { target_page: '$back' })).click();
        assert(app.overlayStack.length === 0, 'Back dismisses the overlay');
        assert(app.currentPage === 'details', 'Back must not also pop page history');
        assert(app.pageHistory.join() === 'home', 'the previous page remains in history');
        app.dismissAllOverlays();
    },

    custom_navigation_opens_one_overlay_per_request() {
        const app = navigationPanel();
        const control = app.renderCustomElement({
            id: 'help_control', type: 'custom', custom_file: 'help/index.html',
            grant: { navigate: true },
        });
        control._pluginMessageHandler({ source: control._pluginIframe.contentWindow,
            data: { type: 'openavc:navigate', page: 'help' } });
        assert(app.overlayStack.length === 1, 'one frame request must open one overlay');
        app.dismissAllOverlays();
    },

    startup_uses_the_home_page_even_when_main_exists() {
        const app = openingPanel([startupPage('camera'), startupPage('main')]);
        assert(app.currentPage === 'camera', 'the first regular page is home');
        assert(app.root.textContent.includes('camera heading'), 'the home page is drawn');
        assert(!app.root.textContent.includes('main heading'), 'main does not override home');
    },

    startup_keeps_main_when_it_is_home() {
        const app = openingPanel([startupPage('main'), startupPage('camera')]);
        assert(app.currentPage === 'main', 'the usual Main-first project is unchanged');
        assert(app.root.textContent.includes('main heading'), 'Main is drawn');
    },

    startup_honors_an_explicit_page_link() {
        const app = openingPanel([startupPage('camera'), startupPage('main')], '?page=main');
        assert(app.currentPage === 'main', 'the URL may request another valid page');
        assert(app.root.textContent.includes('main heading'), 'the requested page is drawn');
    },

    startup_skips_overlays_when_choosing_home() {
        const overlay = { ...startupPage('help'), page_type: 'overlay' };
        const app = openingPanel([overlay, startupPage('camera'), startupPage('main')]);
        assert(app.currentPage === 'camera', 'an overlay is not the home page');
        assert(app.root.textContent.includes('camera heading'), 'the regular home page is drawn');
    },

    startup_does_not_reset_navigation_on_a_new_definition() {
        const app = openingPanel([startupPage('camera'), startupPage('main')]);
        app.navigateToPage('main');
        app.handleMessage({ type: 'ui.definition', ui: app.uiDef });
        assert(app.currentPage === 'main', 'a live definition keeps the page the operator chose');
        assert(app.root.textContent.includes('main heading'), 'the selected page stays visible');
    },

    startup_recovers_an_invalid_page_link_to_home() {
        const app = openingPanel([startupPage('camera'), startupPage('main')], '?page=removed');
        assert(app.currentPage === 'camera', 'a missing requested page falls back to home');
        assert(app.root.textContent.includes('camera heading'), 'the fallback is drawn');
    },

    // A link to a dialog opens it as a dialog, over the home page, and once:
    // its Cancel lands on home, and a save or a reconnect does not open it again.
    startup_opens_a_linked_dialog_over_the_home_page() {
        const dialog = { ...startupPage('help'), page_type: 'overlay' };
        const app = openingPanel([dialog, startupPage('camera'), startupPage('main')], '?page=help');
        try {
            assert(app.currentPage === 'camera', `the page behind the dialog is home, got ${app.currentPage}`);
            assert(app.overlayStack.join() === 'help', `the dialog is open over it, got [${app.overlayStack}]`);
            const box = document.querySelector('.panel-overlay[data-page-id="help"]');
            assert(box && box.textContent.includes('help heading'), 'the dialog is drawn in its own box');
            assert(app.root.textContent.includes('camera heading'), 'home is drawn behind it');
            assert(!app.root.textContent.includes('help heading'), 'the dialog is not drawn as the page');
            app.navigateToPage('$back');
            assert(app.overlayStack.length === 0, 'its Cancel closes it');
            assert(app.currentPage === 'camera', 'and leaves home on screen');
            app.handleMessage({ type: 'ui.definition', ui: app.uiDef });
            assert(app.overlayStack.length === 0, 'a new definition does not open the linked dialog again');
            assert(app.currentPage === 'camera', 'nor move off home');
        } finally {
            app.dismissAllOverlays();
        }
    },

    startup_opens_a_linked_sidebar_over_the_home_page() {
        const drawer = { ...startupPage('drawer'), page_type: 'sidebar' };
        const app = openingPanel([startupPage('main'), drawer], '?page=drawer');
        try {
            assert(app.currentPage === 'main', `the page behind the sidebar is home, got ${app.currentPage}`);
            assert(app.overlayStack.join() === 'drawer', `the sidebar is open over it, got [${app.overlayStack}]`);
        } finally {
            app.dismissAllOverlays();
        }
    },

    startup_draws_a_linked_dialog_as_the_page_when_there_is_no_page_to_put_it_over() {
        const dialog = { ...startupPage('help'), page_type: 'overlay' };
        const app = openingPanel([dialog], '?page=help');
        try {
            assert(app.currentPage === 'help', `the dialog is the page, got ${app.currentPage}`);
            assert(app.overlayStack.length === 0, 'with nothing to open it over');
            assert(app.root.textContent.includes('help heading'), 'and is drawn');
        } finally {
            app.dismissAllOverlays();
        }
    },

    // The idle page is a dialog: the idle return opens it over home, the last
    // person's page and history forgotten, and leaves it be once it is up.
    idle_opens_a_dialog_idle_page_over_the_home_page() {
        const dialog = { ...startupPage('welcome'), page_type: 'overlay' };
        const app = openingPanel([startupPage('main'), startupPage('details'), dialog]);
        app.uiSettings = { ...app.uiSettings, idle_page: 'welcome' };
        try {
            app.navigateToPage('details');
            app.lock._goIdle();
            assert(app.currentPage === 'main', `the page behind the idle dialog is home, got ${app.currentPage}`);
            assert(app.overlayStack.join() === 'welcome', `the idle dialog is open over it, got [${app.overlayStack}]`);
            assert(app.pageHistory.length === 0, 'the last person\'s history is forgotten');
            assert(!app.root.textContent.includes('welcome heading'), 'the dialog is not drawn as the page');
            const box = document.querySelector('.panel-overlay[data-page-id="welcome"]');
            app.lock._goIdle();
            assert(document.querySelector('.panel-overlay[data-page-id="welcome"]') === box,
                'already showing the idle dialog, the idle return draws nothing again');
            assert(app.overlayStack.join() === 'welcome', 'and the dialog stays open');
            app.navigateToPage('$back');
            assert(app.overlayStack.length === 0, 'its Cancel closes it');
            assert(app.currentPage === 'main', 'and leaves home on screen');
            app.lock._goIdle();
            assert(app.overlayStack.join() === 'welcome', 'a later idle return opens it again');
        } finally {
            app.dismissAllOverlays();
        }
    },

    // The idle page is gone, or left unset and no page has the default's id:
    // the first regular page stands in, not a dialog listed before it.
    idle_stands_in_the_first_regular_page_for_a_missing_idle_page() {
        const dialog = { ...startupPage('help'), page_type: 'overlay' };
        const app = openingPanel([dialog, startupPage('camera'), startupPage('details')]);
        const { idle_page: _unset, ...settings } = app.uiSettings || {};
        try {
            for (const idlePage of ['gone', undefined]) {
                const named = idlePage === undefined ? 'the default idle page' : `idle page "${idlePage}"`;
                app.uiSettings = idlePage === undefined ? settings : { ...settings, idle_page: idlePage };
                app.navigateToPage('details');
                app.lock._goIdle();
                assert(app.currentPage === 'camera', `${named}: the first regular page stands in, got ${app.currentPage}`);
                assert(app.overlayStack.length === 0, `${named}: no dialog opens, got [${app.overlayStack}]`);
                assert(!document.querySelector('.panel-overlay:not(.dismissing)[data-page-id="help"]'), `${named}: no dialog is drawn`);
                assert(app.root.textContent.includes('camera heading'), `${named}: the stand-in is drawn`);
            }
        } finally {
            app.dismissAllOverlays();
        }
    },

    // matrix routes re-evaluate on incremental state.update for any of
    // their key patterns (route / audio route / labels), not just on full render.
    h001_matrix_reeval() {
        const app = mkApp();
        let ran = 0;
        app.evaluateMatrixRoutes = () => { ran++; };
        app.bindings = [{
            type: 'matrix_routes',
            element: document.createElement('div'),
            binding: { _patterns: ['device.sw.route_*', 'device.sw.audio_route_*'] },
            _matrix: {},
        }];
        app.evaluateAllBindings(['device.sw.route_1']);
        assert(ran === 1, 'matrix must re-eval when a route key changes');
        app.evaluateAllBindings(['var.unrelated']);
        assert(ran === 1, 'matrix must NOT re-eval on an unrelated key');
        app.evaluateAllBindings(['device.sw.audio_route_2']);
        assert(ran === 2, 'matrix must re-eval when an audio-route key changes');
    },

    // value displays revert to a no-data placeholder when the bound key
    // is deleted (device removed/offline), instead of freezing on last value.
    h002_gauge_reset() {
        const app = mkApp();
        const { node, b } = drawnLevel(app, {
            id: 'g', type: 'gauge', min: 0, max: 100, unit: '%',
            bindings: { show: { value: { key: 'device.g.level' } } },
        });
        const fg = { get d() { return node.querySelector('[data-role=gauge-fg]').getAttribute('d'); } };
        const vt = node.querySelector('[data-role=gauge-value]');
        app.state = { 'device.g.level': 50 };
        app.evaluateGaugeValue(b);
        assert(fg.d && fg.d !== '', 'gauge arc drawn for a live value');
        assert(vt.textContent === '50%', `gauge value text, got ${vt.textContent}`);
        delete app.state['device.g.level'];
        app.evaluateGaugeValue(b);
        assert(fg.d === '', 'gauge arc cleared on key delete');
        assert(vt.textContent === '--%', `gauge placeholder on delete, got ${vt.textContent}`);
    },

    h002_meter_reset() {
        const app = mkApp();
        const { node, b } = drawnLevel(app, {
            id: 'm', type: 'level_meter', min: -60, max: 0, style: { meter_segments: 5, show_peak: true },
            bindings: { show: { value: { key: 'device.m.level' } } },
        });
        const bar = node.querySelector('.meter-bar');
        app.state = { 'device.m.level': 0 };
        app.evaluateLevelMeterValue(b);
        assert(bar.querySelectorAll('.meter-segment.lit').length > 0, 'meter lit at max');
        delete app.state['device.m.level'];
        app.evaluateLevelMeterValue(b);
        assert(bar.querySelectorAll('.meter-segment.lit').length === 0, 'meter cleared on key delete');
    },

    h002_m005_slider_reset_and_drag() {
        const app = mkApp();
        // The slider input runs in a normalized position domain (0..steps); the
        // binding carries the display range + the position/format closures the
        // real renderSlider builds. For a linear 0..100 step-1 slider, position
        // equals value, so the assertions below read as plain values.
        const { node, b } = drawnLevel(app, {
            id: 's', type: 'slider', min: 0, max: 100, step: 1,
            bindings: { show: { value: { key: 'var.vol' } } },
        });
        const input = node.querySelector('input[type=range]');
        app.state = { 'var.vol': 75 };
        app.evaluateSliderValue(b);
        assert(Number(input.value) === 75, `slider set to 75, got ${input.value}`);
        // inbound echo must not move the thumb while dragging.
        input._dragging = true; app.state['var.vol'] = 10;
        app.evaluateSliderValue(b);
        assert(Number(input.value) === 75, 'slider unchanged during drag');
        input._dragging = false;
        app.evaluateSliderValue(b);
        assert(Number(input.value) === 10, 'slider updates once drag ends');
        // no reading is not the floor. The travel empties and
        // the thumb goes away rather than parking at min, which would be a
        // claim of minimum -- the same one an unreachable device gets.
        delete app.state['var.vol'];
        app.evaluateSliderValue(b);
        assert(Number(input.value) === 0, 'slider travel emptied on delete');
        assert(input.classList.contains('no-reading'), 'slider thumb hidden with no reading');
        assert(!input.hasAttribute('aria-valuetext'), 'slider asserts no value to a screen reader');
    },

    h002_select_reset() {
        const app = mkApp();
        const sel = document.createElement('select');
        for (const v of ['a', 'b']) { const o = document.createElement('option'); o.value = v; o.textContent = v; sel.appendChild(o); }
        const b = { element: sel, binding: { key: 'var.sel' } };
        app.state = { 'var.sel': 'b' };
        app.evaluateSelectValue(b);
        assert(sel.value === 'b', 'select set to b');
        // no selection at all. Falling back to the first option was a
        // confident wrong answer -- "HDMI 1" for a switcher that never said.
        delete app.state['var.sel'];
        app.evaluateSelectValue(b);
        assert(sel.selectedIndex === -1, `select shows no selection with no reading, got ${sel.selectedIndex}`);
    },

    h002_textinput_reset() {
        const app = mkApp();
        const input = document.createElement('input'); input.type = 'text';
        const b = { element: input, binding: { key: 'var.t' } };
        app.state = { 'var.t': 'hi' };
        app.evaluateTextInputValue(b);
        assert(input.value === 'hi', 'text input set');
        delete app.state['var.t'];
        app.evaluateTextInputValue(b);
        assert(input.value === '', 'text input cleared on delete');
    },

    h002_fader_reset() {
        const app = mkApp();
        const { node, b } = drawnLevel(app, {
            id: 'f', type: 'fader', min: 0, max: 100, unit: '%',
            bindings: { show: { value: { key: 'var.f' } } },
        });
        const handle = node.querySelector('.fader-handle');
        app.state = { 'var.f': 50 };
        app.evaluateFaderValue(b);
        assert(handle.style.bottom === '50%', `fader at 50%, got ${handle.style.bottom}`);
        // the handle goes away rather than parking at the floor, which
        // on a -80..0 fader reads as fully attenuated.
        delete app.state['var.f'];
        app.evaluateFaderValue(b);
        assert(handle.classList.contains('no-reading'), 'fader handle hidden with no reading');
        assert(!handle.hasAttribute('aria-valuenow'), 'fader asserts no value to a screen reader');
    },

    // fractional-step sliders/faders must not leak binary float noise
    // onto the wire (Math.round(v/step)*step yields e.g. 0.30000000000000004).
    slider_fader_step_no_float_noise() {
        // The shared snapper both controls now route their outgoing value through.
        assert(snapToStep(0.3, 0.1) === 0.3, `0.1-step snap clean, got ${snapToStep(0.3, 0.1)}`);
        assert(snapToStep(0.30000000000000004, 0.1) === 0.3, 'pre-noised value cleaned');
        assert(snapToStep(2.5500000000001, 0.05) === 2.55, `0.05-step snap, got ${snapToStep(2.5500000000001, 0.05)}`);
        assert(snapToStep(-6.0000000001, 0.5) === -6, `negative snap, got ${snapToStep(-6.0000000001, 0.5)}`);
        assert(snapToStep(7.4, 1) === 7, 'integer step rounds to whole');
        assert(snapToStep(3.14159, 0) === 3.14159, 'no step returns value as-is');

        // End-to-end: a rendered fractional-step slider must send a clean value,
        // proving the snapper is wired into the real render path (not just callable).
        const app = mkApp();
        const sent = [];
        app.send = (m) => sent.push(m);
        const el = app.renderSlider({
            id: 's1', type: 'slider', min: 0, max: 1, step: 0.1,
            bindings: { show: { value: { key: 'var.g' } } },
        });
        const input = el.querySelector('input[type=range]');
        // STEPS = round((1-0)/0.1) = 10; position 3 maps to value 0.3.
        input.value = '3';
        input.dispatchEvent(new window.Event('change'));
        assert(sent.length === 1, `one ui.change sent, got ${sent.length}`);
        assert(sent[0].value === 0.3, `slider wire value is clean 0.3, got ${sent[0].value}`);
        assert(String(sent[0].value) === '0.3', `no float noise in wire value, got ${String(sent[0].value)}`);
    },

    // lock shown once per session (no re-lock on reconnect), and
    // a cleared lock_code removes a stuck overlay.
    async h003_l007_lock_reconcile() {
        const definition = (app, settings) => app.handleMessage({
            type: 'ui.definition', ui: { settings, pages: [], master_elements: [] },
        });
        const app = mkApp();
        definition(app, { lock_code: '1234' });
        assert(document.getElementById('lock-overlay'), 'lock shown on first definition');
        // Operator unlocks.
        document.getElementById('lock-input').value = '1234';
        document.getElementById('lock-submit').click();
        for (let i = 0; i < 10; i++) await null;
        assert(!document.getElementById('lock-overlay'), 'the operator unlocked it');
        // A reconnect resends ui.definition — must NOT re-lock.
        definition(app, { lock_code: '1234' });
        assert(!document.getElementById('lock-overlay'), 'no re-lock on reconnect after unlock');
        // lock_code cleared while locked removes the stuck overlay.
        const fresh = mkApp();
        definition(fresh, { lock_code: '1234' });
        assert(document.getElementById('lock-overlay'), 'lock re-armed for a fresh session');
        definition(fresh, { lock_code: '' });
        assert(!document.getElementById('lock-overlay'), 'cleared lock_code removes the overlay');
    },

    // live state broadcast to an iframe element is scoped to what that
    // element may see. Rendered through the real renderers rather than
    // hand-built nodes, so the scoping under test is the shipped rule and not
    // one the scenario set up for itself.
    h004_plugin_broadcast_scope() {
        const app = mkApp();
        const record = (el) => {
            el._received = [];
            el._pluginIframe = { contentWindow: { postMessage: (m) => el._received.push(m) } };
            return el;
        };
        const a = record(app.renderPluginElement({ id: 'a', type: 'plugin', plugin_id: 'a', plugin_type: 'widget' }));
        const b = record(app.renderPluginElement({ id: 'b', type: 'plugin', plugin_id: 'b', plugin_type: 'widget' }));
        // A custom control has no namespace of its own, so with no grant on it
        // it sees nothing at all -- and it must never be handed some other
        // element's state.
        const c = record(app.renderCustomElement({ id: 'c', type: 'custom', custom_file: 'room_map/index.html' }));

        app._notifyPluginIframes('plugin.a.x', 1);
        assert(a._received.length === 1 && b._received.length === 0, 'only plugin a receives plugin.a.x');
        assert(c._received.length === 0, 'a custom control does not receive another element\'s state');
        app._notifyPluginIframes('device.x.power', 'on');
        assert(a._received.length === 1 && b._received.length === 0, 'an ungranted plugin receives no device.* key');
        assert(c._received.length === 0, 'an ungranted custom control receives no device state');
        app._notifyPluginIframes('plugin.b.y', 2);
        assert(b._received.length === 1, 'plugin b receives plugin.b.y');
    },

    // The grant decides what an iframe element may SEE, and the opening
    // snapshot and the live pushes have to answer identically -- a frame told
    // at startup it cannot see a key, then pushed that key, is the failure this
    // one rule in one place exists to prevent.
    grant_scopes_what_an_element_sees() {
        const app = mkApp();
        app.state = {
            'device.dsp1.mute': false,
            'device.dsp1.input.01.gain': -6,   // a child entity, never listed by hand
            'device.dsp10.mute': true,         // the prefix trap: dsp1 is not dsp10
            'device.proj1.power': 'on',
            'var.room_volume': 30,
            'var.room_volume_max': 60,         // exact match, not a prefix
            'system.version': '9.9.9',
            'plugin.other.secret': 'nope',
        };
        const element = {
            id: 'map', type: 'custom', custom_file: 'map/index.html',
            grant: { devices: ['dsp1'], variables: ['room_volume'] },
        };
        const el = app.renderCustomElement(element);
        const seen = (key) => el._stateFilter(key);
        assert(seen('device.dsp1.mute'), 'a granted device is visible');
        assert(seen('device.dsp1.input.01.gain'), 'a granted device covers its child entities');
        assert(!seen('device.dsp10.mute'), 'a grant on dsp1 does not reach dsp10');
        assert(!seen('device.proj1.power'), 'an ungranted device stays hidden');
        assert(seen('var.room_volume'), 'a granted variable is visible');
        assert(!seen('var.room_volume_max'), 'a variable is matched exactly, not by prefix');
        assert(!seen('system.version'), 'system.* is not grantable');
        assert(!seen('system.macro.on.running'), 'how a macro runs is for a control that may run them');
        assert(seen('system.panel_connected'), 'whether this panel is connected is for every control');
        assert(!seen('plugin.other.secret'), 'another element\'s plugin namespace stays hidden');

        // And the live broadcast asks that same filter, so what arrives after
        // startup matches what the opening snapshot said was visible.
        const received = [];
        Object.defineProperty(el._pluginIframe, 'contentWindow', {
            value: { postMessage: (m) => received.push(m) }, configurable: true,
        });
        app.elementMap['map'] = { el, elementDef: element };
        app._notifyPluginIframes('device.dsp1.mute', true);
        app._notifyPluginIframes('device.dsp10.mute', false);
        app._notifyPluginIframes('var.room_volume_max', 60);
        app._notifyPluginIframes('var.room_volume', 12);
        assert(received.length === 2, `only granted keys are pushed, got ${received.length}`);
        assert(received.map(m => m.key).join(',') === 'device.dsp1.mute,var.room_volume',
            `pushed keys match the filter, got ${received.map(m => m.key).join(',')}`);
    },

    // A control that may run macros can draw its own wheel or bar, and any
    // control can say the panel has lost its connection.
    a_custom_control_hears_how_a_macro_runs_and_that_the_panel_is_connected() {
        const app = mkApp();
        const el = app.renderCustomElement({ id: 'map', type: 'custom', custom_file: 'map/index.html', grant: { macros: true } });
        const received = [];
        Object.defineProperty(el._pluginIframe, 'contentWindow', {
            value: { postMessage: (m) => received.push(`${m.key}=${m.value}`) }, configurable: true,
        });
        app.elementMap['map'] = { el, elementDef: { id: 'map', type: 'custom' } };
        app._takeChanges({ changes: { 'system.macro.on.progress': 40, 'system.version': '1' } });
        app.setConnectionStatus(false);
        app.setConnectionStatus(true);
        assert(received.join(',') === 'system.macro.on.progress=40,system.panel_connected=false,system.panel_connected=true',
            `heard the macro and the connection, got ${received.join(',')}`);
    },

    // The init message carries the same scoped snapshot the live pushes honour,
    // plus the grant itself so a control can adapt to what it was given.
    async grant_scopes_the_opening_snapshot() {
        const app = mkApp();
        app.state = { 'device.dsp1.mute': false, 'device.proj1.power': 'on', 'var.room_volume': 30 };
        const el = app.renderCustomElement({
            id: 'map', type: 'custom', custom_file: 'map/index.html',
            grant: { devices: ['dsp1'], variables: ['room_volume'], macros: true },
        });
        const posted = [];
        Object.defineProperty(el._pluginIframe, 'contentWindow', {
            value: { postMessage: (m) => posted.push(m) }, configurable: true,
        });
        el._pluginIframe.dispatchEvent(new window.Event('load'));
        await Promise.resolve();
        assert(posted.length === 1, `one init message, got ${posted.length}`);
        const init = posted[0];
        assert(init.type === 'openavc:init', 'it is the init message');
        assert(Object.keys(init.state).sort().join(',') === 'device.dsp1.mute,var.room_volume',
            `snapshot holds only granted keys, got ${Object.keys(init.state).sort().join(',')}`);
        assert(init.grant.devices.join(',') === 'dsp1', 'the control is told which devices it has');
        assert(init.grant.macros === true && init.grant.navigate === false,
            'the control is told which switches it has');
    },

    // A custom control is the plugin iframe's machinery pointed at a file in
    // the project instead of a plugin's panel/ directory: same sandbox, same
    // elementMap shape, same bridge -- and a relative URL, which is what makes
    // it work through the cloud tunnel.
    custom_element_render() {
        const app = mkApp();
        const el = app.renderCustomElement({
            id: 'map', type: 'custom', custom_file: 'room map/index.html',
            custom_config: { room: '204' },
        });
        const iframe = el._pluginIframe;
        assert(iframe, 'a custom control renders an iframe');
        // The attribute, not the property: the property is resolved against the
        // document base, and it is the attribute that has to stay relative for
        // the cloud tunnel to rewrite nothing.
        const src = iframe.getAttribute('src');
        assert(src === '/api/projects/default/ui/room%20map/index.html',
            `relative ui/ URL with each segment encoded, got ${src}`);
        assert(!/^[a-z]+:/i.test(src), 'never an absolute URL');
        assert(iframe.getAttribute('sandbox') === 'allow-scripts',
            `sandboxed with allow-scripts only, got "${iframe.getAttribute('sandbox')}"`);
        assert(!iframe.getAttribute('allow'), 'no extra allow features');
        assert(el._grant.devices.length === 0 && el._grant.variables.length === 0 &&
            !el._grant.macros && !el._grant.navigate,
            'a control placed without a grant reaches nothing');
        assert(el._ownNamespace === null, 'and owns no state namespace of its own');
        const entry = app.elementMap['map'];
        assert(entry && entry.el === el && entry.elementDef.id === 'map',
            'filed in elementMap the same way every other element is');
        assert(el._pluginMessageHandler, 'the bridge is wired');
    },

    // Nothing a custom control sends reaches the room until it has been granted
    // something. It holds no capabilities, so every branch of the bridge drops.
    custom_element_sends_nothing_without_a_grant() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        const el = app.renderCustomElement({ id: 'map', type: 'custom', custom_file: 'map/index.html' });
        const fire = (data) => el._pluginMessageHandler({ source: el._pluginIframe.contentWindow, data });
        fire({ type: 'openavc:action', action: 'device.command', device: 'd1', command: 'on', params: {} });
        fire({ type: 'openavc:action', action: 'state.set', key: 'var.global', value: 1 });
        fire({ type: 'openavc:action', action: 'state.set', key: 'plugin.anything.x', value: 1 });
        assert(app.ws.sent.length === 0, `nothing reaches the room, got ${app.ws.sent.length}`);
    },

    // A control with no file chosen draws a box that says so, and boots nothing.
    custom_element_without_a_file() {
        const app = mkApp();
        for (const bad of [undefined, '', '/etc/passwd', '../../secret.html']) {
            const el = app.renderCustomElement({ id: 'x', type: 'custom', custom_file: bad });
            assert(!el._pluginIframe, `no iframe for custom_file ${JSON.stringify(bad)}`);
            assert(el.textContent.includes('Custom control'), 'the box says what is missing');
        }
    },

    // The designer draws the control for real, because it is the thing being
    // written. A plugin element is somebody else's shipped code and stays a
    // placeholder: nothing to see, and no reason to run it while dragging.
    custom_control_draws_in_the_designer() {
        const app = mkApp();
        app.editMode = true;
        const custom = app.renderCustomElement({
            id: 'map', type: 'custom', custom_file: 'map/index.html',
        });
        assert(custom._pluginIframe, 'a custom control renders its page in the designer');
        const plugin = app.renderPluginElement({
            id: 'pe', type: 'plugin', plugin_id: 'p', plugin_type: 'widget',
        });
        assert(!plugin._pluginIframe, 'a plugin element is still a placeholder there');
        assert(plugin.textContent.includes('Plugin'), 'and says what it stands for');
    },

    // Drawing for real in the designer must not mean acting for real. The
    // canvas has no socket, and send() refuses anyway -- both, because either
    // one alone is a promise resting on the other.
    custom_control_in_the_designer_reaches_nothing() {
        const app = mkApp();
        app.editMode = true;
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        let navigatedTo = null;
        app.navigateToPage = (p) => { navigatedTo = p; };
        const el = app.renderCustomElement({
            id: 'map', type: 'custom', custom_file: 'map/index.html',
            grant: { devices: ['dsp1'], variables: ['vol'], macros: true, navigate: true },
        });
        const fire = (d) => el._pluginMessageHandler({ source: el._pluginIframe.contentWindow, data: d });
        fire({ type: 'openavc:action', action: 'device.command', device: 'dsp1', command: 'on', params: {} });
        fire({ type: 'openavc:action', action: 'state.set', key: 'var.vol', value: 1 });
        fire({ type: 'openavc:action', action: 'macro.run', macro: 'system_on' });
        assert(app.ws.sent.length === 0, `nothing reaches the room while authoring, got ${app.ws.sent.length}`);
        // Navigation is the one that does not go through send(), so it is
        // checked separately rather than assumed to ride along.
        fire({ type: 'openavc:navigate', page: 'admin' });
        assert(navigatedTo === null, 'and the canvas does not walk to another page');
    },

    // The opening message tells a control it is drawing for its author, and
    // hands it the sample state the Builder supplied -- scoped by the same
    // grant as on glass, so the designer cannot show what the panel would not.
    async custom_control_init_says_it_is_the_designer() {
        const app = mkApp();
        app.editMode = true;
        app.state = { 'device.dsp1.mute': false, 'device.other.x': 1 };
        const el = app.renderCustomElement({
            id: 'map', type: 'custom', custom_file: 'map/index.html',
            grant: { devices: ['dsp1'] },
        });
        const posted = [];
        Object.defineProperty(el._pluginIframe, 'contentWindow', {
            value: { postMessage: (m) => posted.push(m) }, configurable: true,
        });
        el._pluginIframe.dispatchEvent(new window.Event('load'));
        await Promise.resolve();
        assert(posted.length === 1, `one init message, got ${posted.length}`);
        assert(posted[0].edit === true, 'the control is told it is in the designer');
        assert(Object.keys(posted[0].state).join(',') === 'device.dsp1.mute',
            `sample state is still scoped by the grant, got ${Object.keys(posted[0].state).join(',')}`);
    },

    // A file that is not there renders the server's JSON error as text, which
    // reads as an unknowable breakage. The box says which file instead, and
    // the designer is told so it can put it in front of the author.
    async custom_control_says_when_its_file_is_missing() {
        const app = mkApp();
        const toParent = [];
        app._postToParent = (m) => toParent.push(m);
        window.fetch = async () => ({ ok: false, status: 404 });
        const el = app.renderCustomElement({ id: 'map', type: 'custom', custom_file: 'map/index.html' });
        await Promise.resolve(); await Promise.resolve();
        const strip = el.querySelector('.panel-iframe-fault');
        assert(strip, 'the box carries a failure strip');
        assert(strip.textContent === 'map/index.html could not be loaded (404)',
            `it names the file and the status, got "${strip.textContent}"`);
        assert(toParent.some(m => m.type === 'openavc:element-error' && m.elementId === 'map'),
            'and the designer is told which element failed');
        window.fetch = async () => ({ ok: false, json: async () => ({}) });
    },

    // Nothing outside a sandboxed frame can see a script error inside it, so
    // the control reports its own and the panel shows it where the control is.
    custom_control_reports_its_own_error() {
        const app = mkApp();
        const toParent = [];
        app._postToParent = (m) => toParent.push(m);
        const el = app.renderCustomElement({ id: 'map', type: 'custom', custom_file: 'map/index.html' });
        el._pluginMessageHandler({
            source: el._pluginIframe.contentWindow,
            data: { type: 'openavc:error', message: 'ReferenceError: lights is not defined' },
        });
        const strip = el.querySelector('.panel-iframe-fault');
        assert(strip && strip.textContent.includes('ReferenceError'),
            `the message shows in the element's box, got "${strip && strip.textContent}"`);
        assert(toParent.some(m => m.type === 'openavc:element-error'), 'the designer hears about it too');
    },

    // Saving a file changes no project data, so the version the Builder bumps
    // is the only thing that stops the browser drawing the copy it already has.
    custom_control_reloads_when_a_file_is_saved() {
        const app = mkApp();
        const plain = app.renderCustomElement({ id: 'a', type: 'custom', custom_file: 'map/index.html' });
        assert(plain._pluginIframe.getAttribute('src') === '/api/projects/default/ui/map/index.html',
            `no version at runtime, got ${plain._pluginIframe.getAttribute('src')}`);
        app._uiFilesVersion = 7;
        const busted = app.renderCustomElement({ id: 'b', type: 'custom', custom_file: 'map/index.html' });
        assert(busted._pluginIframe.getAttribute('src') === '/api/projects/default/ui/map/index.html?v=7',
            `the saved version rides on the URL, got ${busted._pluginIframe.getAttribute('src')}`);
    },

    // the iframe action bridge enforces the grant the element was
    // placed with. Same scenario for a plugin panel element and a custom
    // control, because the two share one bridge: the only difference is that a
    // plugin also owns its own plugin.<id>.* namespace.
    h005_action_grant_gate() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        const el = app.renderPluginElement({
            id: 'pe1', type: 'plugin', plugin_id: 'myplug', plugin_type: 'widget', plugin_config: {},
            grant: { devices: ['dsp1'], variables: ['room_volume'] },
        });
        const src = el._pluginIframe.contentWindow;
        const fire = (data) => el._pluginMessageHandler({ source: src, data });

        // A command reaches a granted device and nothing else.
        fire({ type: 'openavc:action', action: 'device.command', device: 'proj1', command: 'on', params: {} });
        assert(app.ws.sent.length === 0, 'a command on an ungranted device is dropped');
        fire({ type: 'openavc:action', action: 'device.command', device: 'dsp10', command: 'on', params: {} });
        assert(app.ws.sent.length === 0, 'a grant on dsp1 does not let dsp10 be commanded');
        fire({ type: 'openavc:action', action: 'device.command', device: 'dsp1', command: 'on', params: {} });
        assert(app.ws.sent.length === 1 && app.ws.sent[0].type === 'command', 'a granted device can be commanded');

        // Writes ride the same list: a granted variable, exactly; a plugin's
        // own namespace, always; anything else, never.
        app.ws.sent = [];
        fire({ type: 'openavc:action', action: 'state.set', key: 'var.room_volume', value: 1 });
        assert(app.ws.sent.length === 1, 'a granted variable can be written');
        fire({ type: 'openavc:action', action: 'state.set', key: 'var.room_volume_max', value: 1 });
        assert(app.ws.sent.length === 1, 'a variable grant is exact, not a prefix');
        fire({ type: 'openavc:action', action: 'state.set', key: 'var.other', value: 1 });
        assert(app.ws.sent.length === 1, 'an ungranted variable is refused');
        fire({ type: 'openavc:action', action: 'state.set', key: 'device.dsp1.mute', value: 1 });
        assert(app.ws.sent.length === 1, 'a device state write is refused even for a granted device');
        fire({ type: 'openavc:action', action: 'state.set', key: 'plugin.myplug.x', value: 1 });
        assert(app.ws.sent.length === 2, 'a plugin writes its own namespace with no grant');
        fire({ type: 'openavc:action', action: 'state.set', key: 'plugin.other.x', value: 1 });
        assert(app.ws.sent.length === 2, 'and not another plugin\'s');
    },

    // Running a macro and moving the panel are separate switches, off unless
    // the integrator turned them on. Navigation was ungated before grants
    // existed: any plugin iframe could move the panel out from under whoever
    // was standing at it.
    grant_switches_gate_macros_and_navigation() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        let navigatedTo = null;
        app.navigateToPage = (p) => { navigatedTo = p; };

        const off = app.renderCustomElement({ id: 'off', type: 'custom', custom_file: 'a/index.html' });
        const fireOff = (d) => off._pluginMessageHandler({ source: off._pluginIframe.contentWindow, data: d });
        fireOff({ type: 'openavc:action', action: 'macro.run', macro: 'lights_up' });
        assert(app.ws.sent.length === 0, 'no macro without the switch');
        fireOff({ type: 'openavc:navigate', page: 'admin' });
        assert(navigatedTo === null, 'no page change without the switch');

        const on = app.renderCustomElement({
            id: 'on', type: 'custom', custom_file: 'b/index.html',
            grant: { macros: true, navigate: true },
        });
        const fireOn = (d) => on._pluginMessageHandler({ source: on._pluginIframe.contentWindow, data: d });
        fireOn({ type: 'openavc:action', action: 'macro.run', macro: 'lights_up' });
        assert(app.ws.sent.length === 1 && app.ws.sent[0].type === 'macro.execute' &&
            app.ws.sent[0].macro_id === 'lights_up', 'the macro runs with the switch on');
        fireOn({ type: 'openavc:navigate', page: 'admin' });
        assert(app.ws.sent[1].type === 'ui.page' && app.ws.sent[1].page_id === 'admin',
            'the permitted navigation reaches the server');
        assert(navigatedTo === null, 'navigation waits for the server reply');
        app.handleMessage({ type: 'ui.navigate', page_id: 'admin' });
        assert(navigatedTo === 'admin', 'the page changes with the switch on');
    },

    // ---- Custom pages: the whole screen, not one box ------------------------

    // A custom page draws one frame filling the screen. Its own elements are
    // kept in the project and are not drawn, so switching back restores the
    // page exactly rather than asking the author to rebuild it.
    custom_page_renders_one_full_box_frame() {
        const app = mkApp();
        const proj = project({
            elements: [el('b1', 'button')],
            placements: { b1: { x: 10, y: 10, w: 20, h: 10 } },
        });
        Object.assign(proj.ui.pages[0], {
            render_mode: 'custom',
            custom_file: 'room map/index.html',
            custom_config: { room: '204' },
        });
        renderProject(app, proj);
        const frames = app.root.querySelectorAll('.panel-custom');
        assert(frames.length === 1, `one frame for the page, got ${frames.length}`);
        const frame = frames[0];
        assert(frame.style.left === '0%' && frame.style.top === '0%'
            && frame.style.width === '100%' && frame.style.height === '100%',
            `the frame is the whole page, got ${frame.style.left}/${frame.style.top} `
            + `${frame.style.width}x${frame.style.height}`);
        assert(frame.classList.contains('panel-custom-page'),
            'and is marked as a page so it keeps square corners');
        const src = frame._pluginIframe.getAttribute('src');
        assert(src === '/api/projects/default/ui/room%20map/index.html',
            `the same relative ui/ URL a control gets, got ${src}`);
        assert(frame._pluginIframe.getAttribute('sandbox') === 'allow-scripts',
            'and the same sandbox -- a whole page is not a reason to widen it');
        assert(frame._pluginConfig.room === '204', 'the page config is handed over');
        assert(!app.root.querySelector('[data-element-id="b1"]'),
            "the page's own elements are not drawn");
        assert(proj.ui.pages[0].elements.length === 1, 'and are not deleted either');
        assert(!app.root.querySelector('.panel-page-snap-overlay'),
            'and there is no ruler to snap to on a page nothing is placed on');
    },

    // Master elements draw OVER a custom page. Every child of .panel-page gets
    // the same z-index, so DOM order decides, and the frame is appended first
    // for exactly that reason: a master nav bar is how somebody gets off a
    // custom page, and burying it strands them there.
    custom_page_draws_master_elements_over_it() {
        const app = mkApp();
        const proj = project({});
        Object.assign(proj.ui.pages[0], {
            render_mode: 'custom', custom_file: 'room/index.html',
        });
        proj.ui.master_elements = [{
            id: 'home', type: 'button', label: 'Home', pages: '*',
            placements: { landscape: { x: 0, y: 0, w: 12, h: 8 } },
        }];
        setViewport(1280, 800);
        renderProject(app, proj);
        const surface = document.querySelector('#panel-root .panel-page');
        const kids = Array.from(surface.children).filter(n => n.dataset && n.dataset.elementId);
        assert(kids.length === 2, `the frame and the master element, got ${kids.length}`);
        assert(kids[0].dataset.elementId === 'main', 'the frame is drawn first');
        assert(kids[1].dataset.elementId === 'home',
            'so the master element paints over it rather than under it');
    },

    // A page that says custom but names no file draws its elements. A blank
    // screen would be indistinguishable from a page with nothing on it, and
    // the elements are the better thing to show while somebody is half way
    // through setting it up.
    custom_page_without_a_file_falls_back_to_its_elements() {
        const app = mkApp();
        for (const bad of [undefined, '', null]) {
            const proj = project({
                elements: [el('b1', 'button')],
                placements: { b1: { x: 10, y: 10, w: 20, h: 10 } },
            });
            Object.assign(proj.ui.pages[0], { render_mode: 'custom', custom_file: bad });
            renderProject(app, proj);
            assert(!app.root.querySelector('.panel-custom'),
                `no frame for custom_file ${JSON.stringify(bad)}`);
            assert(app.root.querySelector('[data-element-id="b1"]'),
                'the page draws what it has instead');
        }
    },

    // The grant is the element grant, on the page. It scopes the opening
    // snapshot and the live pushes through the one filter both already ask.
    async custom_page_grant_scopes_what_it_sees() {
        const app = mkApp();
        app.state = { 'device.dsp1.mute': false, 'device.other.x': 1, 'var.vol': 3 };
        const proj = project({});
        Object.assign(proj.ui.pages[0], {
            render_mode: 'custom',
            custom_file: 'room/index.html',
            grant: { devices: ['dsp1'], variables: ['vol'], macros: false, navigate: false },
        });
        renderProject(app, proj);
        const frame = app.root.querySelector('.panel-custom');
        const posted = [];
        Object.defineProperty(frame._pluginIframe, 'contentWindow', {
            value: { postMessage: (m) => posted.push(m) }, configurable: true,
        });
        frame._pluginIframe.dispatchEvent(new window.Event('load'));
        await Promise.resolve();
        assert(posted.length === 1, `one init message, got ${posted.length}`);
        assert(Object.keys(posted[0].state).sort().join(',') === 'device.dsp1.mute,var.vol',
            `the snapshot is scoped by the page grant, got ${Object.keys(posted[0].state).join(',')}`);
        assert(posted[0].elementId === 'main', 'and the frame is named for the page it fills');
        // Live pushes ride the same filter, reached through elementMap.
        app._notifyPluginIframes('device.dsp1.mute', true);
        app._notifyPluginIframes('device.other.x', 9);
        const states = posted.filter(m => m.type === 'openavc:state').map(m => m.key);
        assert(states.join(',') === 'device.dsp1.mute',
            `only granted keys are pushed, got ${states.join(',')}`);
    },

    // A dialog can be hand-written too. It is the same frame in the overlay
    // box, so refusing it would be a special case to explain rather than one
    // to write.
    custom_overlay_page_renders_a_frame() {
        const app = mkApp();
        const proj = project({});
        proj.ui.pages.push({
            id: 'dlg', name: 'Dialog', page_type: 'overlay',
            render_mode: 'custom', custom_file: 'dialog/index.html',
            elements: [], layouts: [{ id: 'landscape', orientation: 'landscape', primary: true, placements: {}, hidden: [] }],
        });
        renderProject(app, proj);
        app.navigateToPage('dlg');
        const overlay = document.querySelector('.panel-overlay[data-page-id="dlg"]');
        assert(overlay, 'the overlay opens');
        const frame = overlay.querySelector('.panel-custom');
        assert(frame && frame._pluginIframe, 'and runs the author page inside it');
        assert(frame._pluginIframe.getAttribute('src') === '/api/projects/default/ui/dialog/index.html',
            'from the same ui/ tree');
        // The overlay cleanup already matches .panel-custom, so dismissing must
        // take the bridge listener with it rather than leaking one per open.
        const before = app._pluginMessageHandlers.size;
        app.dismissOverlay();
        assert(app._pluginMessageHandlers.size === before - 1,
            'dismissing takes the frame bridge listener with it');
    },

    // ---- a page nobody has built yet ---------------------------------

    // The seed project ships one empty page, so opening /panel right after
    // claiming an instance drew the connection badge on black and nothing
    // else, which reads as a broken system rather than an unbuilt one.
    q160_an_empty_page_says_so() {
        const app = mkApp();
        renderProject(app, project({}));
        const notice = app.root.querySelector('.panel-page-empty');
        assert(notice, 'an empty page draws the notice');
        assert(notice.textContent === 'This page has no controls yet.',
            `and says only that, got ${JSON.stringify(notice.textContent)}`);
        // A wall panel shows this same document, and the reader there is an end
        // user. Nothing may send them to the IDE.
        assert(!/programmer|programme|sign in|admin/i.test(notice.textContent),
            'and points nobody at the Programmer');
    },

    // Guards the guard: a page with a control on it must stay silent, or the
    // notice would print over every panel in the field.
    q160_a_page_with_a_control_says_nothing() {
        const app = mkApp();
        renderProject(app, project({
            elements: [el('b1', 'button')],
            placements: { b1: { x: 10, y: 10, w: 20, h: 10 } },
        }));
        assert(!app.root.querySelector('.panel-page-empty'),
            'a page with an element draws no notice');
    },

    // A page whose only content is a master element is a real design -- a
    // landing page whose one control is the nav bar -- and it is what the
    // server already counts as panel content, so an appliance display IS on
    // this page. Counting `page.elements` alone would print the notice over a
    // working nav bar.
    q160_a_master_element_on_the_page_is_content() {
        const app = mkApp();
        const proj = project({});
        proj.ui.master_elements = [{
            id: 'home', type: 'button', label: 'Home', pages: '*',
            placements: { landscape: { x: 0, y: 0, w: 12, h: 8 } },
        }];
        setViewport(1280, 800);
        renderProject(app, proj);
        assert(app.root.querySelector('[data-element-id="home"]'), 'the master element draws');
        assert(!app.root.querySelector('.panel-page-empty'),
            'so the page is not empty and says nothing');
    },

    // ...but a master element that does not name this page draws nowhere on
    // it, so the page really is blank and the notice belongs. The render loop
    // reads `pages` exactly this way; the check must not be looser.
    q160_a_master_element_on_another_page_is_not_content() {
        const app = mkApp();
        for (const pages of [['other'], [], null]) {
            const proj = project({});
            proj.ui.master_elements = [{
                id: 'home', type: 'button', label: 'Home', pages,
                placements: { landscape: { x: 0, y: 0, w: 12, h: 8 } },
            }];
            renderProject(app, proj);
            assert(app.root.querySelector('.panel-page-empty'),
                `a master element scoped to ${JSON.stringify(pages)} leaves this page blank`);
        }
    },

    // A master element with its `pages` left out draws on every page, as the
    // project schema reads it, so the page is not empty.
    q160_a_master_element_with_its_pages_left_out_is_content() {
        const app = mkApp();
        const proj = project({});
        proj.ui.master_elements = [{
            id: 'home', type: 'button', label: 'Home',
            placements: { landscape: { x: 0, y: 0, w: 12, h: 8 } },
        }];
        renderProject(app, proj);
        assert(!app.root.querySelector('.panel-page-empty'), 'a master with no pages leaves the page blank');
        assert(app.root.querySelector('[data-element-id="home"]'), 'a master with no pages is not drawn');
    },

    // A master element of a type the panel has no renderer for draws nothing.
    q160_a_master_element_the_panel_cannot_draw_is_not_content() {
        const app = mkApp();
        const proj = project({});
        proj.ui.master_elements = [{
            id: 'home', type: 'hologram', pages: '*',
            placements: { landscape: { x: 0, y: 0, w: 12, h: 8 } },
        }];
        renderProject(app, proj);
        assert(app.root.querySelector('.panel-page-empty'), 'a master the panel cannot draw leaves the page blank');
    },

    // A hidden master element draws nothing, same as one scoped elsewhere.
    q160_a_hidden_master_element_is_not_content() {
        const app = mkApp();
        const proj = project({});
        proj.ui.master_elements = [{
            id: 'home', type: 'button', label: 'Home', pages: '*', hidden: true,
            placements: { landscape: { x: 0, y: 0, w: 12, h: 8 } },
        }];
        renderProject(app, proj);
        assert(app.root.querySelector('.panel-page-empty'), 'a hidden master leaves the page blank');
    },

    // A custom page carries no elements by design -- the author's file fills
    // the screen. Printing "no controls yet" over a finished custom room would
    // be the notice calling a working panel broken.
    q160_a_custom_page_says_nothing() {
        const app = mkApp();
        const proj = project({});
        Object.assign(proj.ui.pages[0], {
            render_mode: 'custom', custom_file: 'room/index.html',
        });
        renderProject(app, proj);
        assert(app.root.querySelector('.panel-custom'), 'the author page draws');
        assert(!app.root.querySelector('.panel-page-empty'), 'and the notice does not');
    },

    // The Builder canvas embeds this document with `edit=1`. An author who has
    // just made a page is one drop away from their first control and does not
    // need to be told the page is empty.
    q160_the_designer_shows_no_notice() {
        const app = mkApp();
        app.editMode = true;
        renderProject(app, project({}));
        assert(!app.root.querySelector('.panel-page-empty'), 'no notice on the design canvas');
        app.editMode = false;
    },

    // The notice must never be mistaken for a control or eat a press meant for
    // something under it.
    q160_the_notice_takes_no_touches() {
        const app = mkApp();
        renderProject(app, project({}));
        const notice = app.root.querySelector('.panel-page-empty');
        assert(!notice.dataset.elementId, 'it is not an element');
        assert(!notice.onclick && !notice.getAttribute('onclick'), 'and handles no press');
    },

    // Navigating from inside a frame tells the server, exactly as the page-nav
    // button does. It used to move the panel silently, so a trigger bound to
    // `ui.page.<id>` never fired for anyone who got there from a control.
    frame_navigation_tells_the_server() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        app.navigateToPage = () => {};
        const el = app.renderCustomElement({
            id: 'nav', type: 'custom', custom_file: 'a/index.html',
            grant: { navigate: true },
        });
        el._pluginMessageHandler({
            source: el._pluginIframe.contentWindow,
            data: { type: 'openavc:navigate', page: 'presentation' },
        });
        const pageMsgs = app.ws.sent.filter(m => m.type === 'ui.page');
        assert(pageMsgs.length === 1 && pageMsgs[0].page_id === 'presentation',
            `the server hears which page, got ${JSON.stringify(app.ws.sent)}`);
    },

    // Nothing inside a cross-origin sandboxed frame reaches the document
    // listeners that reset the idle timer, so a person working a custom page
    // is invisible to it -- the panel navigates away and locks under their
    // hands. A message from the frame counts as activity, but only while the
    // frame HAS FOCUS, or a control nobody is touching could hold a wall panel
    // unlocked all night by posting in a loop.
    frame_activity_resets_the_idle_timer_only_when_focused() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        let resets = 0;
        app.resetIdleTimer = () => { resets++; };
        const el = app.renderCustomElement({
            id: 'map', type: 'custom', custom_file: 'a/index.html',
            grant: { devices: ['dsp1'] },
        });
        const fire = (d) => el._pluginMessageHandler({ source: el._pluginIframe.contentWindow, data: d });

        app._frameHasFocus = () => false;
        fire({ type: 'openavc:activity' });
        fire({ type: 'openavc:action', action: 'device.command', device: 'dsp1', command: 'on', params: {} });
        assert(resets === 0, `an unfocused frame cannot keep the panel awake, got ${resets}`);
        assert(app.ws.sent.length === 1, 'though its granted action still lands');

        app._frameHasFocus = () => true;
        fire({ type: 'openavc:activity' });
        assert(resets === 1, 'a focused frame saying so resets the timer');
        fire({ type: 'openavc:action', action: 'device.command', device: 'dsp1', command: 'on', params: {} });
        assert(resets === 2, 'and so does anything else it does, with no extra line to write');
    },

    // The browser says somebody touched something inside a frame without the
    // page in it saying anything, so an author has nothing to add for a tap to
    // count. Asked only while a frame is on screen.
    a_touch_in_a_control_counts_without_a_message() {
        const realSet = window.setInterval;
        const realClear = window.clearInterval;
        const asking = new Map();
        let next = 0;
        window.setInterval = (fn, ms) => { next += 1; asking.set(next, { fn, ms }); return next; };
        window.clearInterval = (id) => { asking.delete(id); };
        const ask = () => { for (const { fn, ms } of asking.values()) if (ms === 2000) fn(); };
        try {
            for (const def of [
                { id: 'map', type: 'custom', custom_file: 'a/index.html' },
                { id: 'tile', type: 'plugin', plugin_id: 'p1', plugin_type: 'tile' },
            ]) {
                const app = mkApp();
                let resets = 0;
                let told = 0;
                app.resetIdleTimer = () => { resets++; };
                app._personWatch = { seen: () => { told++; }, stop() {} };
                const show = (elements) => renderProject(app, project({
                    elements,
                    placements: Object.fromEntries(elements.map((e) => [e.id, { x: 5, y: 5, w: 40, h: 40 }])),
                }));
                show([def]);
                const iframe = app.root.querySelector('iframe');
                assert(iframe, `${def.type}: no frame was drawn`);
                resets = 0;
                told = 0;
                const activation = { isActive: false };
                Object.defineProperty(window.navigator, 'userActivation', { configurable: true, value: activation });
                Object.defineProperty(document, 'activeElement', { configurable: true, get: () => iframe });
                try {
                    ask();
                    window.dispatchEvent(new window.Event('blur'));
                    assert(resets === 0, `${def.type}: a frame nobody touched kept the panel awake`);
                    activation.isActive = true;
                    ask();
                    assert(resets === 1, `${def.type}: a touch the browser reports counts, got ${resets}`);
                    window.dispatchEvent(new window.Event('blur'));
                    assert(resets === 2, `${def.type}: and so does the touch that moves the focus in, got ${resets}`);
                    assert(told === 2, `${def.type}: a Remote Access session hears of both, got ${told}`);
                    // The idle return loads a used Web Page afresh; a control keeps running.
                    assert(!app._webWatch.anyUsed(), `${def.type}: a used control counts as a used Web Page`);
                    show([{ id: 'lbl', type: 'label', text: 'x' }]);
                    ask();
                    window.dispatchEvent(new window.Event('blur'));
                    assert(resets === 2, `${def.type}: still asked with no frame on screen, got ${resets}`);
                } finally {
                    delete document.activeElement;
                    delete window.navigator.userActivation;
                }
            }
        } finally {
            window.setInterval = realSet;
            window.clearInterval = realClear;
        }
    },

    // The offline notice outranks an open dialog. It sat below the overlay
    // stack, so a dialog left open when the room dropped drew straight over
    // "System Offline": the panel was dead and the screen said nothing.
    offline_overlay_outranks_an_open_dialog() {
        const zOf = (sel) => {
            const node = document.querySelector(sel) || document.createElement('div');
            if (!node.isConnected) document.body.appendChild(node);
            return parseInt(window.getComputedStyle(node).zIndex, 10);
        };
        const probe = (cls) => {
            const n = document.createElement('div');
            n.className = cls;
            document.body.appendChild(n);
            const z = parseInt(window.getComputedStyle(n).zIndex, 10);
            n.remove();
            return z;
        };
        const offline = zOf('#offline-overlay');
        const dialog = probe('panel-overlay');
        const lock = probe('lock-overlay');
        assert(offline > dialog,
            `the offline notice draws over an open dialog (${offline} vs ${dialog})`);
        assert(lock > offline,
            `and the lock screen still draws over both (${lock} vs ${offline})`);
    },

    // A plugin element goes into elementMap the same way everything else does, so
    // the things that read an entry's elementDef reach it too. It used to store the
    // bare node, which silently excluded it from macro-busy: the entry had no
    // elementDef, the lookup came back undefined, and the element simply never lit.
    plugin_element_map_shape() {
        const app = mkApp();
        const element = {
            id: 'pe_busy', type: 'plugin', plugin_id: 'myplug', plugin_type: 'widget',
            bindings: { do: { press: [{ action: 'macro', macro: 'lights_up' }] } },
        };
        const el = app.renderPluginElement(element);
        const entry = app.elementMap['pe_busy'];
        assert(entry && entry.el === el, 'entry carries the rendered node as .el');
        assert(entry.elementDef === element, 'entry carries the element definition');

        // The payoff: macro-busy now reaches a plugin element.
        app.macroRuns.running = { lights_up: true };
        app.macroRuns.showBusy('lights_up');
        assert(el.classList.contains('macro-busy'), 'plugin element picks up macro-busy');
        assert(el.getAttribute('data-macro-busy') === 'lights_up', 'busy attribute names the macro');
        app.macroRuns.running = {};
        app.macroRuns.showBusy('lights_up');
        assert(!el.classList.contains('macro-busy'), 'busy state clears when the macro stops');
    },

    // The iframe bridge cannot reach the room while the designer is authoring.
    // It used to write straight to the socket, skipping send()'s edit-mode guard;
    // that only looked safe because edit mode has no socket to write to.
    plugin_bridge_respects_edit_mode() {
        const app = mkApp();
        app.editMode = true;
        // A live socket in edit mode is the situation the design canvas creates
        // once it renders custom controls for real. Nothing may reach it.
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        const element = { id: 'pe2', type: 'plugin', plugin_id: 'myplug', plugin_type: 'widget', plugin_config: {} };
        const el = app.renderPluginElement(element);
        // Edit mode renders a placeholder, so the bridge is not wired at all --
        // that is the first line of defence and worth pinning.
        assert(!el._pluginMessageHandler, 'no bridge handler on the edit-mode placeholder');

        // Second line: even with a fully wired bridge (what 4.5 is about to build),
        // every action it forwards dies at send().
        app.editMode = false;
        const live = app.renderPluginElement({ ...element, id: 'pe3' });
        app.editMode = true;
        const handler = live._pluginMessageHandler;
        const src = live._pluginIframe.contentWindow;
        const fire = (data) => handler({ source: src, data });
        live._grant = { devices: ['d1'], variables: ['global'], macros: true, navigate: true };
        fire({ type: 'openavc:action', action: 'device.command', device: 'd1', command: 'on', params: {} });
        fire({ type: 'openavc:action', action: 'state.set', key: 'plugin.myplug.x', value: 1 });
        fire({ type: 'openavc:action', action: 'state.set', key: 'var.global', value: 1 });
        assert(app.ws.sent.length === 0, `nothing reaches the room in edit mode, got ${app.ws.sent.length}`);

        // Same handler, out of edit mode, does send -- so the assertion above is
        // about the guard and not about a bridge that never worked.
        app.editMode = false;
        fire({ type: 'openavc:action', action: 'device.command', device: 'd1', command: 'on', params: {} });
        assert(app.ws.sent.length === 1, 'the same action lands once authoring is over');
    },

    // countdown prefers a live state key over target_time and
    // ignores unparseable dates.
    m001_l003_countdown() {
        withFakeTime((advance) => {
            const app = mkApp();
            const near = new window.Date(window.Date.now() + 5000).toISOString();
            const el = app.renderClock({ id: 'cd', type: 'clock', clock_mode: 'countdown', target_time: '2099-01-01T00:00:00Z', bindings: { show: { value: { key: 'var.cd' } } } });
            app.state = { 'var.cd': near };
            advance(1000);
            const txt = el.querySelector('.clock-display').textContent;
            assert(txt.length <= 5, `state key wins over target_time (short countdown), got "${txt}"`);
            // an unparseable value renders the placeholder, not NaN.
            app.state = { 'var.cd': 'not-a-date' };
            const el2 = app.renderClock({ id: 'cd2', type: 'clock', clock_mode: 'countdown', bindings: { show: { value: { key: 'var.cd' } } } });
            const txt2 = el2.querySelector('.clock-display').textContent;
            assert(txt2 === '--:--:--', `invalid date -> placeholder, got "${txt2}"`);
        });
    },

    // conditional text uses a normalized compare (numeric 1 matches '1').
    m004_text_loose_compare() {
        const app = mkApp();
        const el = document.createElement('div');
        const b = { element: el, elementDef: {}, binding: { key: 'var.x', condition: { equals: '1' }, text_true: 'ON', text_false: 'OFF' } };
        app.state = { 'var.x': 1 };
        app.evaluateText(b);
        assert(el.textContent === 'ON', `numeric 1 matches '1', got ${el.textContent}`);
    },

    // format replaces every {value} and treats the value literally.
    l002_format_replace_all() {
        const app = mkApp();
        const el = document.createElement('div');
        const b = { element: el, elementDef: {}, binding: { key: 'var.s', format: '[{value}] [{value}]' } };
        app.state = { 'var.s': '$&' };
        app.evaluateText(b);
        assert(el.textContent === '[$&] [$&]', `all placeholders replaced literally, got ${el.textContent}`);
    },

    // A device float crosses the wire at float64 width, so a float32 reading of
    // 0.06 arrives as 0.06000000238418579 and a label printed it whole. The
    // element's display_decimals rounds it, through the format placeholder and
    // through the bare no-format path alike.
    label_display_decimals_rounds_a_numeric_value() {
        const app = mkApp();
        const raw = 0.06000000238418579;

        const withFormat = document.createElement('div');
        const bf = {
            element: withFormat,
            elementDef: { id: 'amps', type: 'label', display_decimals: 2 },
            binding: { key: 'device.amp.ac_line_current', format: '{value} A' },
        };
        app.state = { 'device.amp.ac_line_current': raw };
        app.evaluateText(bf);
        assert(withFormat.textContent === '0.06 A', `rounded inside the format, got ${withFormat.textContent}`);

        const bare = document.createElement('div');
        const bb = {
            element: bare,
            elementDef: { id: 'amps2', type: 'label', display_decimals: 2 },
            binding: { key: 'device.amp.ac_line_current' },
        };
        app.evaluateText(bb);
        assert(bare.textContent === '0.06', `rounded with no format string, got ${bare.textContent}`);

        // Unset is unchanged: a label that never asked still prints the value raw.
        const untouched = document.createElement('div');
        const bu = { element: untouched, elementDef: { id: 'amps3', type: 'label' }, binding: { key: 'device.amp.ac_line_current' } };
        app.evaluateText(bu);
        assert(untouched.textContent === String(raw), `unset label unchanged, got ${untouched.textContent}`);
    },

    // Most labels are bound to text — names, input modes, firmware versions —
    // and a version of "2.10" must not be reformatted into "2.1".
    label_display_decimals_leaves_text_alone() {
        const app = mkApp();
        for (const [value, expected] of [['2.10', '2.10'], ['Blu-ray', 'Blu-ray'], [true, 'true']]) {
            const el = document.createElement('div');
            const b = { element: el, elementDef: { id: 'v', type: 'label', display_decimals: 1 }, binding: { key: 'var.v' } };
            app.state = { 'var.v': value };
            app.evaluateText(b);
            assert(el.textContent === expected, `${JSON.stringify(value)} left alone, got ${el.textContent}`);
        }
    },

    // The gauge readout honours display_decimals, and an unset one draws exactly
    // what it always drew (one decimal, trailing zeros dropped) so no panel
    // built before this moves.
    gauge_display_decimals() {
        const app = mkApp();
        const mkGauge = (extra) => {
            const el = app.renderGauge(Object.assign(
                { id: 'g', type: 'gauge', min: 0, max: 1, unit: ' A', bindings: { show: { value: { key: 'var.a' } } } },
                extra,
            ));
            return { el, b: app.bindings[app.bindings.length - 1] };
        };
        const readout = (el) => el.querySelector('[data-role=gauge-value]').textContent;

        app.state = { 'var.a': 0.06000000238418579 };
        const two = mkGauge({ display_decimals: 2 });
        app.evaluateGaugeValue(two.b);
        assert(readout(two.el) === '0.06 A', `two decimals, got ${readout(two.el)}`);

        const zero = mkGauge({ display_decimals: 0, min: 0, max: 100 });
        app.state = { 'var.a': 72.6 };
        app.evaluateGaugeValue(zero.b);
        assert(readout(zero.el) === '73 A', `zero decimals rounds, got ${readout(zero.el)}`);

        // Unset: a whole number stays whole (not "50.0"), a long float still
        // collapses to one decimal. Both are today's output, unchanged.
        const auto = mkGauge({ min: 0, max: 100 });
        app.state = { 'var.a': 50 };
        app.evaluateGaugeValue(auto.b);
        assert(readout(auto.el) === '50 A', `unset drops trailing zeros, got ${readout(auto.el)}`);
        app.state = { 'var.a': 0.06000000238418579 };
        app.evaluateGaugeValue(auto.b);
        assert(readout(auto.el) === '0.1 A', `unset rounds to one decimal, got ${readout(auto.el)}`);
    },

    // A project value toFixed would throw on must not take the render pass down.
    display_decimals_out_of_range_cannot_throw() {
        const app = mkApp();
        for (const bad of [-3, 999, 'lots', NaN]) {
            const el = document.createElement('div');
            const b = { element: el, elementDef: { id: 'x', type: 'label', display_decimals: bad }, binding: { key: 'var.n' } };
            app.state = { 'var.n': 1.23456 };
            app.evaluateText(b);   // throwing here fails the scenario
            assert(el.textContent.length > 0, `${JSON.stringify(bad)} still renders something`);
        }
        assert(app._displayDecimals({ display_decimals: -3 }) === 0, 'negative clamps to 0');
        assert(app._displayDecimals({ display_decimals: 999 }) === 20, 'huge clamps to 20');
        assert(app._displayDecimals({ display_decimals: 'lots' }) === null, 'non-numeric reads as unset');
        assert(app._displayDecimals({}) === null, 'absent reads as unset');
    },

    // A slider's or fader's readout decimals are held to the project schema's
    // bound, as a gauge's and a label's are: past 100, toFixed throws, and a
    // throw while the page draws leaves the page half drawn.
    level_decimals_are_held_to_the_schema_bound() {
        for (const [type, readout] of [['slider', '.slider-value'], ['fader', '.fader-value']]) {
            for (const [asked, places] of [[101, 20], [25, 20], [-3, 0], [3, 3]]) {
                const app = mkApp();
                app.state = { 'device.d.connected': true, 'device.d.presence': 'online', [LEVEL_KEY]: 40 };
                const def = levelDef(type)(`${type}_${asked}`, { display_decimals: asked, style: { show_value: true } });
                const { node } = drawnLevel(app, def);
                const shown = node.querySelector(readout).textContent;
                const want = places > 0 ? (40).toFixed(places) : '40';
                assert(shown === want, `${type} at ${asked} decimals shows ${JSON.stringify(shown)}, want ${want}`);
            }
        }
    },

    // The page motion a Builder draft asks for is read through the project
    // schema's table, as a saved one is: blank, 0 or not a number is the
    // default; one outside the range is held to its nearer end.
    page_motion_reads_the_schema_bounds() {
        const cases = [
            [{}, '200ms', 30],
            [{ page_transition_duration: 0, element_stagger_ms: 0 }, '200ms', 30],
            [{ page_transition_duration: 99999, element_stagger_ms: 5000 }, '1000ms', 200],
            [{ page_transition_duration: -5, element_stagger_ms: -5 }, '50ms', 10],
            [{ page_transition_duration: 'slow', element_stagger_ms: null }, '200ms', 30],
            [{ page_transition_duration: 350, element_stagger_ms: 45 }, '350ms', 45],
        ];
        for (const [settings, duration, stagger] of cases) {
            withFakeClock((advance) => {
                const app = mkApp();
                const proj = project({
                    elements: [{ id: 'a', type: 'label', text: 'a' }, { id: 'b', type: 'label', text: 'b' }],
                    placements: { a: { x: 0, y: 0, w: 10, h: 10 }, b: { x: 20, y: 0, w: 10, h: 10 } },
                });
                proj.ui.settings = { page_transition: 'fade', element_entry: 'fade', ...settings };
                app.root.textContent = '';   // every app draws into the one root: no page left from the last case
                renderProject(app, proj);
                const said = JSON.stringify(settings);
                const drawn = app.root.style.getPropertyValue('--page-transition-duration');
                assert(drawn === duration, `${said}: transition ${drawn}, want ${duration}`);
                const second = () => app.root.querySelector('[data-element-id="b"]').classList.contains('element-entry-fade');
                advance(stagger - 1);
                assert(!second(), `${said}: the second element came in before ${stagger} ms`);
                advance(1);
                assert(second(), `${said}: the second element had not come in at ${stagger} ms`);
            });
        }
    },

    // the reconnect backoff cap field is wired up.
    l004_max_reconnect_delay() {
        assert(mkApp().maxReconnectDelay === 30000, 'maxReconnectDelay is 30000');
    },

    // status LED is inactive for off-like values, not just literal 'off'.
    l005_status_led_active() {
        const app = mkApp();
        const cases = [[0, false], ['off', false], [false, false], ['', false], ['on', true], [1, true]];
        for (const [val, expectActive] of cases) {
            const el = document.createElement('div');
            const b = { element: el, binding: { key: 'var.l', map: {}, default: '#999' } };
            app.state = { 'var.l': val };
            app.evaluateColor(b);
            assert(el.classList.contains('active') === expectActive, `value ${JSON.stringify(val)} active=${expectActive}`);
        }
    },

    // At most eight sounds play at once, so they cannot pile up.
    l009_audio_cap() {
        const app = mkApp();
        const rec = soundRecorder();
        const saved = window.Audio;
        window.Audio = rec.Audio;
        try {
            for (let i = 0; i < 12; i++) {
                app.handleMessage({ type: 'state.update', changes: {
                    [PLAY]: JSON.stringify({ id: `cap${i}`, url: `http://x/${i}.mp3`, volume: 1 }),
                } });
            }
        } finally {
            window.Audio = saved;
        }
        const stopped = new Set(rec.log.filter((l) => l.endsWith(' pause')).map((l) => l.split(' ')[0]));
        const playing = rec.made.length - stopped.size;
        assert(playing <= 8, `audio set capped, size=${playing}`);
    },

    // meeting timer baseline survives a re-render (doesn't restart).
    m006_meeting_baseline_persists() {
        withFakeTime((advance) => {
            const app = mkApp();
            const def = { id: 'mt', type: 'clock', clock_mode: 'meeting', duration_minutes: 60 };
            const first = app.renderClock(def).querySelector('.clock-display').textContent;
            assert(first === '1:00:00', `meeting start anchored on first render, got ${first}`);
            advance(10 * 60 * 1000);
            const again = app.renderClock(def).querySelector('.clock-display').textContent;
            assert(again === '50:00', `meeting start unchanged across re-render, got ${again}`);
        });
    },

    // a ui.* override reverts to the rendered base when its key is deleted.
    m007_ui_override_revert() {
        const app = mkApp();
        const el = document.createElement('div');
        el.style.backgroundColor = 'red';
        app.elementMap = { b1: { el, elementDef: { label: 'Base' } } };
        app.state = { 'ui.b1.bg_color': 'blue' };
        app.evaluateUiOverrides();
        assert(el.style.backgroundColor === 'blue', 'override applied');
        delete app.state['ui.b1.bg_color'];
        app.evaluateUiOverrides();
        assert(el.style.backgroundColor === 'red', `override reverted to base, got ${el.style.backgroundColor}`);
    },

    // CSS sanitizers neutralize breakout while keeping valid input.
    m010_m011_css_sanitizers() {
        const app = mkApp();
        const v = sanitizeValue('red); background-image: url(http://evil)');
        assert(!/url\s*\(/i.test(v) && !v.includes(';'), `value breakout neutralized, got "${v}"`);
        const rgb = sanitizeValue('rgb(10, 20, 30)');
        assert(rgb.includes('rgb(') && rgb.includes(','), `rgb() preserved, got "${rgb}"`);
        const u1 = sanitizeUrl('http://x/y z").evil');
        assert(!u1.includes('"') && !u1.includes(')'), `url breakout neutralized, got "${u1}"`);
        assert(sanitizeUrl('javascript:alert(1)') === '', 'javascript: url rejected');
        assert(sanitizeUrl('data:text/html,x') === '', 'data:text url rejected');
        assert(sanitizeUrl('/api/projects/default/assets/a.png') === '/api/projects/default/assets/a.png', 'relative asset url preserved');
    },

    // dismissing an overlay unregisters its clock update
    // closures and removes its plugin iframe message listeners.
    m002_m003_overlay_cleanup() {
        withFakeTime((advance) => {
            const app = mkApp();
            // Two clocks that change every second: one on the overlay, one not.
            const proj = project({ elements: [el('pgc', 'clock', { format: 'HH:mm:ss' })], placements: { pgc: { x: 0, y: 0, w: 50, h: 20 } } });
            proj.ui.pages.push({
                id: 'ov1', name: 'Overlay', page_type: 'overlay',
                elements: [el('ovc', 'clock', { format: 'HH:mm:ss' }), el('cu', 'custom', { custom_file: 'w/index.html' })],
                layouts: [{ id: 'landscape', orientation: 'landscape', primary: true, placements: {
                    ovc: { x: 0, y: 0, w: 50, h: 20 }, cu: { x: 0, y: 50, w: 50, h: 50 },
                }, hidden: [] }],
            });
            renderProject(app, proj);
            app.navigateToPage('ov1');
            const overlay = document.querySelector('.panel-overlay[data-page-id="ov1"]');
            const clock = overlay.querySelector('[data-element-id="ovc"]');
            const stays = app.root.querySelector('[data-element-id="pgc"]');
            const handler = overlay.querySelector('[data-element-id="cu"]')._pluginMessageHandler;
            assert(app._pluginMessageHandlers.has(handler), 'the frame listens');
            const shown = (node) => node.querySelector('.clock-display').textContent;
            advance(1000);
            const before = [shown(clock), shown(stays)];

            app.dismissOverlay();
            advance(3000);
            assert(shown(clock) === before[0], 'overlay clock closure unregistered on dismiss');
            assert(shown(stays) !== before[1], 'a clock outside the overlay keeps ticking');
            assert(!app._pluginMessageHandlers.has(handler), 'overlay plugin listener removed on dismiss');
            app.dismissAllOverlays();
        });
    },

    // going offline clears the idle timer and disables open
    // overlays; reconnecting re-enables them.
    m008_l006_offline_handling() {
        // The idle timer, armed and about to send the panel home, is stopped.
        const idle = mkApp();
        withFakeTime((advance) => {
            idle.handleMessage({ type: 'state.snapshot', state: {} });
            idle.handleMessage({ type: 'ui.definition', ui: lockUi({ idle_timeout_seconds: 1, idle_page: 'main' }) });
            idle.navigateToPage('details');
            idle.setConnectionStatus(false);
            advance(5000);
            assert(idle.currentPage === 'details', 'idle timer cleared while offline');
            idle.setConnectionStatus(true);
        });
        const app = mkApp();
        const overlay = document.createElement('div');
        overlay.className = 'panel-overlay';
        document.body.appendChild(overlay);
        app.setConnectionStatus(false);
        assert(app._status.lost === true, 'offline flag set');
        assert(overlay.style.pointerEvents === 'none', 'open overlay disabled offline');
        app.setConnectionStatus(true);
        if (app._statusHideTimer) window.clearTimeout(app._statusHideTimer);
        assert(app._status.lost === false, 'online flag cleared on reconnect');
        assert(overlay.style.pointerEvents === '', 'overlay re-enabled on reconnect');
    },

    // The "Connected" pill shows for 3 s on a real panel when the link comes
    // back. In the Builder's Preview, which reconnects every time it opens, it
    // sat over whatever control was in the top-right corner, so there it is
    // hidden at once.
    connection_status_hides_at_once_in_preview() {
        const app = mkApp();
        app.embedded = true;
        app.setConnectionStatus(true);
        assert(app.statusEl.classList.contains('hidden'), 'hidden at once in Preview');
        assert(!app._status._hideTimer, 'no hide timer in Preview');
        const panel = mkApp();
        panel.embedded = false;
        panel.setConnectionStatus(true);
        assert(panel.statusEl.classList.contains('hidden') && !panel._status._hideTimer,
            'nothing before the project, which says whether the panel shows the word');
        panel._takeDefinition(project({ elements: [] }));
        assert(!panel.statusEl.classList.contains('hidden'), 'shown on a real panel');
        assert(!!panel._status._hideTimer, 'hidden after a delay on a real panel');
        window.clearTimeout(panel._status._hideTimer);
    },

    // Select per-option styling (show.look.style_map) — the Appearance card
    // authors it and the docs promise it; the control must take the matched
    // option's colors and drop them when nothing matches.
    select_look_applies_matching_option_style() {
        const app = mkApp();
        const sel = document.createElement('select');
        const b = {
            element: document.createElement('div'),
            select: sel,
            elementDef: { style: {} },
            binding: {
                source: 'state',
                key: 'var.scene',
                style_map: { movie: { bg_color: '#ff0000', text_color: '#ffffff' } },
            },
        };
        app.state = { 'var.scene': 'movie' };
        app.evaluateSelectLook(b);
        assert(sel.style.backgroundColor !== '', 'matched option bg applied');
        assert(sel.style.color !== '', 'matched option text color applied');
        // A value with no configured style returns the control to the theme.
        app.state['var.scene'] = 'tv';
        app.evaluateSelectLook(b);
        assert(sel.style.backgroundColor === '', 'bg cleared on unmapped value');
        assert(sel.style.color === '', 'text color cleared on unmapped value');
        // Key deleted (device offline / var removed) — same fallback.
        app.state['var.scene'] = 'movie';
        app.evaluateSelectLook(b);
        delete app.state['var.scene'];
        app.evaluateSelectLook(b);
        assert(sel.style.backgroundColor === '', 'bg cleared on key delete');
    },

    select_look_registered_and_dispatched() {
        const app = mkApp();
        const element = {
            id: 's1', type: 'select',
            options: [{ value: 'movie', label: 'Movie' }, { value: 'tv', label: 'TV' }],
            bindings: {
                show: {
                    look: {
                        source: 'state', key: 'var.scene',
                        style_map: { movie: { bg_color: '#123456', text_color: '#ffffff' } },
                    },
                },
            },
        };
        const el = app.renderSelect(element);
        const sel = el.querySelector('select');
        assert(app.bindings.some((x) => x.type === 'select_look'), 'select_look binding registered');
        // Option rows carry their configured colors for browsers that
        // support styling native options.
        const movieOpt = sel.querySelector('option[value="movie"]');
        assert(movieOpt.style.backgroundColor !== '', 'option row carries its configured bg');
        // A state change for the bound key flows through the dispatch loop.
        app.state = { 'var.scene': 'movie' };
        app.evaluateAllBindings(['var.scene']);
        assert(sel.style.backgroundColor !== '', 'dispatch applies the matched style to the control');
    },

    // degenerate ranges don't produce NaN.
    l001_divide_by_zero_guards() {
        const app = mkApp();
        const { node, b } = drawnLevel(app, {
            id: 'g', type: 'gauge', min: 50, max: 50, unit: '%', bindings: { show: { value: { key: 'var.g' } } },
        });
        const vt = node.querySelector('[data-role=gauge-value]');
        app.state = { 'var.g': 50 };
        app.evaluateGaugeValue(b);
        assert(!String(vt.textContent).includes('NaN'), `gauge min==max no NaN, got ${vt.textContent}`);
        // level meter span 0
        const { b: mb } = drawnLevel(app, {
            id: 'm', type: 'level_meter', min: 0, max: 0, style: { meter_segments: 1, show_peak: false },
            bindings: { show: { value: { key: 'var.m' } } },
        });
        app.state['var.m'] = 0;
        app.evaluateLevelMeterValue(mb); // must not throw
    },

    // --- Layout engine (percentage geometry, 0.8.0) ---------------------

    // The one deletion in the layout sweep that would break rendering
    // silently: without a stacking rule, page elements paint *behind* the
    // page's background layers and nothing says so. Asserted on computed
    // style so it survives the selector being rewritten.
    layout_elements_paint_above_page_background() {
        const app = mkApp();
        renderProject(app, project({
            background: { color: '#101010', gradient: { from: '#000', to: '#fff', angle: 90 } },
            elements: [el('b1', 'button')],
            placements: { b1: { x: 10, y: 10, w: 20, h: 20 } },
        }));
        const surface = document.querySelector('#panel-root .panel-page');
        const node = surface.querySelector('[data-element-id="b1"]');
        const image = surface.querySelector('.panel-page-bg-gradient');
        assert(image, 'the page painted a background layer to sit in front of');
        const elZ = Number(window.getComputedStyle(node).zIndex);
        const bgZ = Number(image.style.zIndex);
        assert(Number.isFinite(elZ), `element must carry a numeric z-index, got ${elZ}`);
        assert(elZ > bgZ, `element z-index ${elZ} must beat background layer ${bgZ}`);
    },

    // Geometry is four percentages of the parent box, on every path.
    layout_placement_is_percentages() {
        const app = mkApp();
        renderProject(app, project({
            elements: [el('b1', 'button')],
            placements: { b1: { x: 12.5, y: 20, w: 30, h: 15 } },
        }));
        const node = document.querySelector('[data-element-id="b1"]');
        assert(node.style.position === 'absolute', `absolute, got ${node.style.position}`);
        assert(node.style.left === '12.5%', `left, got ${node.style.left}`);
        assert(node.style.top === '20%', `top, got ${node.style.top}`);
        assert(node.style.width === '30%', `width, got ${node.style.width}`);
        assert(node.style.height === '15%', `height, got ${node.style.height}`);
        assert(!node.style.gridColumn, 'no grid placement survives');
        const surface = document.querySelector('#panel-root .panel-page');
        assert(!surface.style.gridTemplateColumns, 'the page is not a grid');
        assert(!surface.style.gap, 'the page has no gap');
    },

    // Portrait glass picks the portrait layout; landscape picks the primary.
    layout_selected_by_orientation() {
        const app = mkApp();
        const proj = project({
            elements: [el('b1', 'button')],
            placements: { b1: { x: 0, y: 0, w: 50, h: 50 } },
            extraLayouts: [{
                id: 'portrait', orientation: 'portrait', inherits: 'landscape',
                placements: { b1: { x: 5, y: 60, w: 90, h: 10 } }, hidden: [],
            }],
        });
        setViewport(1280, 800);
        renderProject(app, proj);
        assert(document.querySelector('[data-element-id="b1"]').style.top === '0%',
            'landscape viewport uses the primary layout');
        setViewport(800, 1280);
        app.renderCurrentPage();
        assert(document.querySelector('[data-element-id="b1"]').style.top === '60%',
            'portrait viewport uses the portrait layout');
        setViewport(1280, 800);
    },

    // No layout matches the viewport -> the primary is the answer, always.
    layout_falls_back_to_primary() {
        const app = mkApp();
        setViewport(800, 1280);
        renderProject(app, project({
            elements: [el('b1', 'button')],
            placements: { b1: { x: 7, y: 8, w: 9, h: 10 } },
        }));
        assert(document.querySelector('[data-element-id="b1"]').style.left === '7%',
            'portrait viewport with only a landscape layout still renders it');
        setViewport(1280, 800);
    },

    // A secondary layout stores deltas: what it doesn't mention follows the
    // layout it inherits from, and its hidden list applies.
    layout_inherits_merges_deltas() {
        const app = mkApp();
        setViewport(800, 1280);
        renderProject(app, project({
            elements: [el('moved', 'button'), el('stayed', 'button'), el('gone', 'label')],
            placements: {
                moved: { x: 1, y: 1, w: 10, h: 10 },
                stayed: { x: 40, y: 41, w: 12, h: 13 },
                gone: { x: 80, y: 80, w: 10, h: 10 },
            },
            extraLayouts: [{
                id: 'portrait', orientation: 'portrait', inherits: 'landscape',
                placements: { moved: { x: 90, y: 91, w: 5, h: 6 } },
                hidden: ['gone'],
            }],
        }));
        const moved = document.querySelector('[data-element-id="moved"]');
        const stayed = document.querySelector('[data-element-id="stayed"]');
        assert(moved.style.left === '90%', `delta wins, got ${moved.style.left}`);
        assert(stayed.style.left === '40%', `untouched element inherits, got ${stayed.style.left}`);
        assert(!document.querySelector('[data-element-id="gone"]'), 'hidden element is not rendered');
        setViewport(1280, 800);
    },

    // Containers are real: children render inside the container's node, so
    // their percentages are percentages of it and the group moves as one.
    layout_container_children_render_inside_parent() {
        const app = mkApp();
        renderProject(app, project({
            elements: [
                el('box', 'group'),
                Object.assign(el('inner', 'button'), { parent: 'box' }),
                el('outer', 'button'),
            ],
            placements: {
                box: { x: 10, y: 10, w: 50, h: 50 },
                inner: { x: 25, y: 50, w: 50, h: 25 },
                outer: { x: 70, y: 70, w: 10, h: 10 },
            },
        }));
        const surface = document.querySelector('#panel-root .panel-page');
        const box = surface.querySelector('[data-element-id="box"]');
        const inner = box.querySelector('[data-element-id="inner"]');
        assert(inner, 'the child renders into its container, not the page');
        assert(inner.style.left === '25%', 'the child is a percentage of the container');
        assert(box.style.overflow === 'visible', 'a container does not clip its children');
        assert(surface.querySelector(':scope > [data-element-id="outer"]'),
            'a page-level element still renders on the page');
        assert(!surface.querySelector(':scope > [data-element-id="inner"]'),
            'the child is not also a peer on the page');
    },

    // A container's box and its contents' coordinate space have to be the SAME
    // box. CSS resolves an absolutely positioned child against its ancestor's
    // padding box -- border box minus the border -- so the theme's 1px frame
    // would quietly move everything inside in by a pixel and shrink it by two,
    // while the builder measures against the rectangle it drew. An outline
    // draws the same frame and takes no space.
    layout_container_border_does_not_shift_its_contents() {
        const app = mkApp();
        renderProject(app, project({
            elements: [
                Object.assign(el('box', 'group'), { style: { border_width: 1, border_color: '#123456' } }),
                Object.assign(el('inner', 'button'), { parent: 'box' }),
                Object.assign(el('leaf', 'button'), { style: { border_width: 1, border_color: '#123456' } }),
            ],
            placements: {
                box: { x: 10, y: 10, w: 50, h: 50 },
                inner: { x: 0, y: 0, w: 100, h: 100 },
                leaf: { x: 70, y: 70, w: 10, h: 10 },
            },
        }));
        const box = document.querySelector('[data-element-id="box"]');
        const leaf = document.querySelector('[data-element-id="leaf"]');
        assert(parseFloat(box.style.borderWidth) === 0, `a container carries no border width, got ${box.style.borderWidth}`);
        assert(box.style.outline.includes('rgb(18, 52, 86)') && box.style.outline.includes('solid'),
            `the frame survives as an outline, got ${box.style.outline}`);
        assert(/^calc\(0px - /.test(box.style.outlineOffset),
            `the outline draws inside the box, got ${box.style.outlineOffset}`);
        // A leaf element's border is nobody's frame of reference, so it keeps it.
        assert(leaf.style.borderWidth && leaf.style.borderWidth !== '0',
            `a leaf keeps its border, got ${leaf.style.borderWidth}`);
        assert(!leaf.style.outline, `a leaf gets no outline, got ${leaf.style.outline}`);
    },

    // The same rule, for a border that never went through applyStyle. A theme
    // writes borders inline, but a stylesheet can put one on a container just
    // as easily -- panel-elements.css already does, and css_class plus a
    // project stylesheet is a reserved hook -- and one that isn't converted
    // shifts every child inside it by its width. This is why the conversion
    // reads computed style and runs after the page is in the document.
    layout_container_border_from_a_stylesheet_is_converted_too() {
        const sheet = document.createElement('style');
        sheet.textContent = '[data-element-id="ssbox"] { border: 3px solid rgb(1, 2, 3); }';
        document.head.appendChild(sheet);
        try {
            const app = mkApp();
            renderProject(app, project({
                elements: [
                    el('ssbox', 'group'),
                    Object.assign(el('inner', 'button'), { parent: 'ssbox' }),
                ],
                placements: {
                    ssbox: { x: 10, y: 10, w: 50, h: 50 },
                    inner: { x: 0, y: 0, w: 100, h: 100 },
                },
            }));
            const box = document.querySelector('[data-element-id="ssbox"]');
            assert(box, 'the container rendered');
            assert(window.getComputedStyle(box).borderTopWidth === '0px',
                `a stylesheet border is taken off the container too, got ${window.getComputedStyle(box).borderTopWidth}`);
            assert(box.style.outline.includes('3px') && box.style.outline.includes('rgb(1, 2, 3)'),
                `the stylesheet frame survives as an outline, got ${box.style.outline}`);
            assert(/^calc\(0px - /.test(box.style.outlineOffset),
                `the outline draws inside the box, got ${box.style.outlineOffset}`);
        } finally {
            sheet.remove();
        }
    },

    layout_containers_nest() {
        const app = mkApp();
        renderProject(app, project({
            elements: [
                el('outer', 'group'),
                Object.assign(el('middle', 'group'), { parent: 'outer' }),
                Object.assign(el('leaf', 'button'), { parent: 'middle' }),
            ],
            placements: {
                outer: { x: 0, y: 0, w: 80, h: 80 },
                middle: { x: 10, y: 10, w: 50, h: 50 },
                leaf: { x: 20, y: 20, w: 40, h: 40 },
            },
        }));
        const leaf = document.querySelector(
            '[data-element-id="outer"] [data-element-id="middle"] [data-element-id="leaf"]');
        assert(leaf, 'containers nest');
    },

    // A parent cycle is representable in a hand-edited file. The panel still
    // has to draw something rather than blow the stack.
    layout_parent_cycle_does_not_hang() {
        const app = mkApp();
        renderProject(app, project({
            elements: [
                Object.assign(el('a', 'group'), { parent: 'b' }),
                Object.assign(el('b', 'group'), { parent: 'a' }),
                el('free', 'button'),
            ],
            placements: {
                a: { x: 0, y: 0, w: 10, h: 10 },
                b: { x: 0, y: 0, w: 10, h: 10 },
                free: { x: 50, y: 50, w: 10, h: 10 },
            },
        }));
        assert(document.querySelector('[data-element-id="free"]'),
            'an unrelated element still renders when two containers name each other');
    },

    // Two controls under one id (a hand-edited or imported project): the
    // first copy is drawn, the one a press reaches, wherever the later copy
    // sits in the walk.
    layout_repeated_id_draws_its_first_copy() {
        const app = mkApp();
        renderProject(app, project({
            elements: [
                el('twin', 'button', { parent: 'box', label: 'first' }),
                el('twin', 'button', { label: 'second' }),
                el('box', 'group'),
            ],
            placements: {
                box: { x: 10, y: 10, w: 50, h: 50 },
                twin: { x: 20, y: 20, w: 40, h: 20 },
            },
        }));
        const surface = document.querySelector('#panel-root .panel-page');
        assert(surface.querySelectorAll('[data-element-id="twin"]').length === 1, 'an id is drawn once');
        assert(surface.querySelector('[data-element-id="box"] [data-element-id="twin"]'),
            'the first copy is drawn, inside its container');
        assert(!surface.querySelector(':scope > [data-element-id="twin"]'),
            'the later copy is not drawn at page level');
    },

    // An aspect-locked element holds its ratio when its box is stretched.
    layout_aspect_lock_centres_within_its_box() {
        const app = mkApp();
        renderProject(app, project({
            elements: [
                Object.assign(el('led', 'status_led'), { aspect_lock: 1 }),
                el('btn', 'button'),
            ],
            placements: {
                led: { x: 10, y: 10, w: 20, h: 8 },
                btn: { x: 50, y: 50, w: 20, h: 8 },
            },
        }));
        const surface = document.querySelector('#panel-root .panel-page');
        const box = surface.querySelector('.panel-placement[data-placement-for="led"]');
        assert(box, 'an aspect-locked element gets a placement box to shrink inside');
        assert(box.style.width === '20%' && box.style.height === '8%',
            'the placement box takes the layout rect');
        const led = box.querySelector('[data-element-id="led"]');
        assert(led, 'the element sits inside its placement box');
        assert(String(led.style.aspectRatio) === '1', `led holds 1:1, got ${led.style.aspectRatio}`);
        const btn = surface.querySelector('[data-element-id="btn"]');
        assert(!btn.style.aspectRatio, 'a button stretches freely');
        assert(!surface.querySelector('.panel-placement[data-placement-for="btn"]'),
            'an unlocked element needs no placement box');
    },

    // No per-type default in the renderer: a migrated project's elements keep
    // the rect they were authored with. The default belongs to the palette.
    layout_unlocked_elements_take_their_box() {
        const app = mkApp();
        renderProject(app, project({
            elements: [
                el('led', 'status_led'),
                Object.assign(el('zero', 'status_led'), { aspect_lock: 0 }),
            ],
            placements: {
                led: { x: 0, y: 0, w: 20, h: 8 },
                zero: { x: 0, y: 40, w: 20, h: 8 },
            },
        }));
        const led = document.querySelector('[data-element-id="led"]');
        assert(!led.style.aspectRatio, 'no ratio is invented for an unlocked element');
        assert(led.style.width === '20%', 'it takes its authored box directly');
        const zero = document.querySelector('[data-element-id="zero"]');
        assert(!zero.style.aspectRatio, 'a stored 0 never becomes aspect-ratio: 0');
        assert(zero.style.width === '20%', 'and stretches like any unlocked element');
    },

    // Overlays run the same renderer. They used to carry a second copy of the
    // placement math and were the last part of a panel measured in hard px.
    layout_overlay_uses_percentages() {
        const app = mkApp();
        const proj = project({ elements: [], placements: {} });
        proj.ui.pages.push({
            id: 'pop', name: 'Pop', page_type: 'overlay',
            overlay: { width: 40, height: 50, position: 'center' },
            snap: { enabled: false },
            elements: [el('ok', 'button')],
            layouts: [{
                id: 'landscape', orientation: 'landscape', primary: true,
                placements: { ok: { x: 10, y: 60, w: 80, h: 30 } }, hidden: [],
            }],
        });
        renderProject(app, proj);
        app.renderOverlay(proj.ui.pages[1]);
        const content = document.querySelector('.panel-overlay .overlay-content');
        assert(content.style.width === '40%', `overlay box is a viewport %, got ${content.style.width}`);
        assert(content.style.height === '50%', `overlay box height, got ${content.style.height}`);
        const surface = content.querySelector('.panel-page');
        assert(!surface.style.gridTemplateColumns, 'the overlay surface is not a grid');
        const ok = surface.querySelector('[data-element-id="ok"]');
        assert(ok.style.left === '10%' && ok.style.height === '30%',
            'overlay contents are percentages of the overlay box');
        app.dismissAllOverlays();
    },

    // Masters carry their own orientation-keyed placements, valid on every
    // page, and sit behind the page's own elements by DOM order alone.
    layout_master_elements_place_by_orientation() {
        const app = mkApp();
        const proj = project({
            elements: [el('b1', 'button')],
            placements: { b1: { x: 50, y: 50, w: 10, h: 10 } },
        });
        proj.ui.master_elements = [{
            id: 'topbar', type: 'label', text: 'Bar', pages: '*',
            placements: {
                landscape: { x: 0, y: 0, w: 100, h: 8 },
                portrait: { x: 0, y: 0, w: 100, h: 5 },
            },
        }];
        setViewport(1280, 800);
        renderProject(app, proj);
        const surface = document.querySelector('#panel-root .panel-page');
        const master = surface.querySelector('[data-element-id="topbar"]');
        assert(master.style.height === '8%', `landscape master, got ${master.style.height}`);
        assert(!master.style.zIndex,
            'a master no longer carries an inline z-index that drops it behind the page gradient');
        const kids = Array.from(surface.children);
        assert(kids.indexOf(master) < kids.indexOf(surface.querySelector('[data-element-id="b1"]')),
            'masters come first so DOM order keeps them behind page elements');
        setViewport(800, 1280);
        app.renderCurrentPage();
        assert(document.querySelector('[data-element-id="topbar"]').style.height === '5%',
            'portrait master placement');
        setViewport(1280, 800);
    },

    // The snap overlay is a ruler drawn from page.snap. Showing it, hiding it
    // or changing the increment moves nothing.
    layout_snap_overlay_follows_page_snap() {
        const app = mkApp();
        app.editMode = true;
        const proj = project({
            elements: [el('b1', 'button')],
            placements: { b1: { x: 10, y: 10, w: 10, h: 10 } },
            snap: { enabled: true, x: 8.3333, y: 12.5 },
        });
        renderProject(app, proj);
        const overlay = document.querySelector('.panel-page-snap-overlay');
        assert(overlay, 'edit mode draws the snap overlay');
        assert(overlay.style.backgroundSize === '8.3333% 12.5%',
            `overlay steps match page.snap, got ${overlay.style.backgroundSize}`);
        const before = document.querySelector('[data-element-id="b1"]').style.left;

        // Snapping off does NOT hide the ruler: the grid toggle controls what
        // you see, the snap toggle what pulls. Keying the overlay off
        // snap.enabled made the builder's grid button do nothing on a page
        // with snapping switched off.
        proj.ui.pages[0].snap = { enabled: false, x: 8.3333, y: 12.5 };
        app.renderCurrentPage();
        assert(document.querySelector('.panel-page-snap-overlay'),
            'the ruler still draws with snapping off');
        assert(document.querySelector('[data-element-id="b1"]').style.left === before,
            'turning snap off moves no element');

        // The builder's grid button is what hides it.
        app._editShowGrid = false;
        app.renderCurrentPage();
        assert(!document.querySelector('.panel-page-snap-overlay'),
            'grid toggled off draws nothing');
        app._editShowGrid = true;
        app.editMode = false;
    },

    // The migration writes rem, so the renderer has to read rem. Left as px
    // this renders a migrated project at a fourteenth of its size.
    layout_style_units_are_rem() {
        const app = mkApp();
        const node = document.createElement('div');
        paintStyle(node, {
            font_size: 24 / 14, padding: 8 / 14, border_radius: 4 / 14,
            border_width: 1 / 14, letter_spacing: 2 / 14,
        });
        assert(node.style.fontSize.endsWith('rem'), `font-size in rem, got ${node.style.fontSize}`);
        assert(node.style.padding.includes('rem'), `padding in rem, got ${node.style.padding}`);
        assert(node.style.borderRadius.endsWith('rem'), `radius in rem, got ${node.style.borderRadius}`);
        // Borders scale but never vanish: a 1px hairline would be 0.0714rem,
        // which on small glass rounds away to nothing.
        assert(node.style.borderWidth.includes('rem') && node.style.borderWidth.includes('1px'),
            `border scales with a 1px floor, got ${node.style.borderWidth}`);
        assert(node.style.letterSpacing.endsWith('rem'), `tracking in rem, got ${node.style.letterSpacing}`);
    },

    // The panel stylesheets are rem so a design scales with the glass. The
    // exceptions are deliberate and narrow -- border/outline widths and
    // anything <= 2px, which exist to be thin lines and would round away on a
    // phone; and a pixel floor beside a rem inside max(), which still scales
    // above the floor and exists because the rem alone is about eight pixels
    // on a phone held upright (the waiting screen). Anything else left in px
    // is a value that silently stops scaling.
    layout_stylesheets_are_rem_except_hairlines() {
        const offenders = [];
        // Strip comments first. Prose mentions pixel sizes ("14px at the
        // reference"), and a line-by-line skip misses the middle of a
        // multi-line comment -- which is exactly how the sweep that wrote
        // this rule managed to rewrite its own documentation.
        for (const line of css.replace(/\/\*[\s\S]*?\*\//g, '').split('\n')) {
            const decl = line.trim();
            if (!decl.includes(':')) continue;
            const prop = decl.split(':')[0].trim();
            if (/^(border|outline)(-(top|right|bottom|left))?(-width)?$/.test(prop)) continue;
            // A max() that names a rem is a floor, not a fixed size; a max()
            // without one is scanned like anything else.
            const scanned = decl.replace(/max\([^()]*rem[^()]*\)/g, '');
            for (const m of scanned.matchAll(/(?<![\w.-])(\d+(?:\.\d+)?)px/g)) {
                if (parseFloat(m[1]) > 2) offenders.push(`${prop}: ${m[0]}`);
            }
        }
        assert(offenders.length === 0,
            `panel stylesheets must be rem; found ${offenders.length}: ${offenders.slice(0, 6).join(', ')}`);
    },

    // The type scale has to land on the old base size at the reference, or
    // every rem below it is off by a constant and the migration's divide-by-14
    // stops being exact.
    layout_type_scale_calibration() {
        const root = /:root\s*\{[^}]*font-size:\s*calc\(var\(--panel-type-scale,\s*([\d.]+)\)/.exec(css);
        assert(root, 'the :root type scale rule is present');
        const scale = parseFloat(root[1]);
        // vmin at the 1280x800 reference is 8px.
        assert(Math.abs(scale * 8 - 14) < 0.001,
            `${scale}vmin must be 14px at the reference, got ${scale * 8}`);
    },

    // The builder previews an overlay page in a box the size of the overlay,
    // not the screen, so it pins the type scale to the preset's vmin.
    layout_vmin_override_hook() {
        mkApp();
        const root = document.documentElement;
        layout().applyVminOverride('8');
        assert(root.style.getPropertyValue('--panel-vmin') === '8px',
            `override sets a concrete px vmin, got ${root.style.getPropertyValue('--panel-vmin')}`);
        layout().applyVminOverride(null);
        assert(root.style.getPropertyValue('--panel-vmin') === '',
            'clearing hands the scale back to the viewport');
    },

    // --- Power-user hooks: element.css_class + ui.custom_css ----------------

    // The author's classes reach the rendered node, alongside the ones the
    // renderer puts there itself.
    power_css_class_on_element() {
        const app = mkApp();
        renderProject(app, project({
            elements: [el('tile', 'button', { css_class: 'brand-tile accent' })],
            placements: { tile: { x: 0, y: 0, w: 50, h: 50 } },
        }));
        const node = app.root.querySelector('[data-element-id="tile"]');
        assert(node, 'the element rendered');
        assert(node.classList.contains('brand-tile'), 'first authored class applied');
        assert(node.classList.contains('accent'), 'second authored class applied');
        assert(node.classList.contains('panel-element'),
            'the renderer\'s own classes survive');
    },

    // Master elements go through the same placement chokepoint, so they get the
    // hook too -- they are the page furniture most likely to want restyling.
    power_css_class_on_master() {
        const app = mkApp();
        const proj = project({ elements: [], placements: {} });
        proj.ui.master_elements = [Object.assign(
            el('logo', 'label', { css_class: 'brand-logo' }),
            { pages: '*', placements: { landscape: { x: 0, y: 0, w: 20, h: 10 } } },
        )];
        renderProject(app, proj);
        const node = app.root.querySelector('[data-element-id="logo"]');
        assert(node, 'the master element rendered');
        assert(node.classList.contains('brand-logo'), 'authored class applied to a master');
    },

    // An aspect-locked element is wrapped in a placement box. The class belongs
    // on the element that was styled, not on the box that positions it.
    power_css_class_under_aspect_lock() {
        const app = mkApp();
        renderProject(app, project({
            elements: [el('led', 'status_led', { css_class: 'brand-led', aspect_lock: 1.0 })],
            placements: { led: { x: 0, y: 0, w: 40, h: 20 } },
        }));
        const box = app.root.querySelector('.panel-placement');
        assert(box, 'the aspect-lock wrapper exists');
        assert(!box.classList.contains('brand-led'),
            'the wrapper is not what the author styled');
        const node = app.root.querySelector('[data-element-id="led"]');
        assert(node && node.classList.contains('brand-led'),
            'the element inside carries the class');
    },

    // The field is hand-written today, so it will arrive ragged. Stray
    // whitespace must not add empty classes, and an invalid name must not take
    // the whole page down.
    power_css_class_tolerates_ragged_input() {
        const app = mkApp();
        renderProject(app, project({
            elements: [el('tile', 'button', { css_class: '  spaced   out  ' })],
            placements: { tile: { x: 0, y: 0, w: 50, h: 50 } },
        }));
        const node = app.root.querySelector('[data-element-id="tile"]');
        assert(node.classList.contains('spaced') && node.classList.contains('out'),
            'both real tokens applied');
        for (const name of node.classList) {
            assert(name.trim() !== '', 'no empty class name was added');
        }
    },

    // The project stylesheet lands in the head, after the panel's own sheets so
    // it wins ties, and carries the authored text verbatim.
    power_custom_css_injected() {
        const app = mkApp();
        const proj = project({
            elements: [el('tile', 'button', { css_class: 'brand-tile' })],
            placements: { tile: { x: 0, y: 0, w: 50, h: 50 } },
        });
        proj.ui.custom_css = '.brand-tile { border-radius: 0; }';
        renderProject(app, proj);
        const style = document.getElementById('panel-custom-css');
        assert(style, 'the stylesheet node exists');
        assert(style.parentNode === document.head, 'it lives in the head');
        assert(style.textContent === '.brand-tile { border-radius: 0; }',
            `text is verbatim, got ${style.textContent}`);
        assert(document.head.lastElementChild === style,
            'it comes last so it wins ties against panel-elements.css');
    },

    // Re-rendering must not stack up style nodes, and clearing the field must
    // actually take the rules away rather than leave the last ones applied.
    power_custom_css_replaced_and_cleared() {
        const app = mkApp();
        const proj = project({ elements: [], placements: {} });
        proj.ui.custom_css = '.a { color: red; }';
        renderProject(app, proj);
        proj.ui.custom_css = '.b { color: blue; }';
        renderProject(app, proj);
        assert(document.querySelectorAll('#panel-custom-css').length === 1,
            'exactly one stylesheet node, not one per render');
        assert(document.getElementById('panel-custom-css').textContent === '.b { color: blue; }',
            'the node was updated in place');
        proj.ui.custom_css = '';
        renderProject(app, proj);
        assert(!document.getElementById('panel-custom-css'),
            'clearing the field removes the sheet');
    },

    // --- a control whose device is unreachable draws no value --------
    //
    // Measured on real hardware: an amplifier genuinely at -6.0 dB and muted,
    // with its port broken. The fader drew "0.0 dB" with the thumb at the top
    // of its travel, the mute button drew its not-muted look, and a label drew
    // "Amp draw: 0.00 A". None of those is a neutral wrong answer.

    // The photographed fader, both halves: the value it was drawing before,
    // and what it must draw once the device is known to be unreachable.
    q213_fader_draws_no_value_for_an_unreachable_device() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'gain', type: 'fader', label: 'Gain',
                min: -80, max: 0, unit: 'dB',
                bindings: { show: { value: { key: 'device.amp.gain' } } },
            }],
            placements: { gain: { x: 5, y: 5, w: 20, h: 60 } },
        });
        // 0.0 is the value the platform invented on disconnect. It is a real
        // number in state, so nothing about a null branch reaches this.
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.gain': 0.0 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="gain"]');
        const handle = el.querySelector('.fader-handle');
        const readout = el.querySelector('.fader-value');
        assert(handle.style.bottom === '100%',
            `connected: the handle draws the value it was given, got ${handle.style.bottom}`);
        assert(readout.textContent === '0.0 dB',
            `connected: and prints it, got ${readout.textContent}`);

        app.state['device.amp.connected'] = false; app.state['device.amp.presence'] = 'offline';
        app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
        assert(readout.textContent === '-- dB',
            `offline: no number, got ${readout.textContent}`);
        assert(el.classList.contains('device-offline'),
            'offline: and the control reads as unavailable');
        assert(window.getComputedStyle(handle).visibility === 'hidden',
            'offline: the handle is hidden -- a handle at the floor claims minimum');
        assert(handle.getAttribute('aria-valuenow') === null,
            'offline: and nothing is announced to a screen reader either');

        app.state['device.amp.connected'] = true; app.state['device.amp.presence'] = 'online';
        app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
        assert(readout.textContent === '0.0 dB' && handle.style.bottom === '100%',
            'reconnect: the reading comes straight back');
        assert(!el.classList.contains('device-offline'),
            'reconnect: and the mark goes');
    },

    // A device put to sleep on purpose keeps its wake button live: the press
    // goes out with the device off the network (`wake_devices`, resolved on
    // the server) and its feedback is the true "off". Every other control
    // bound to the device is marked, and a device that is merely unreachable
    // marks both.
    asleep_device_keeps_its_wake_control_live() {
        const app = mkApp();
        const proj = project({
            elements: [
                {
                    id: 'on', type: 'button', label: 'Power On',
                    bindings: {
                        show: { look: { key: 'device.tv.power', default_state: 'off',
                            states: { on: { label: 'ON' }, off: { label: 'OFF' } } } },
                        do: { press: [{ action: 'device.command', device: 'tv', command: 'power_on' }] },
                    },
                    wake_devices: ['tv'],
                },
                {
                    id: 'vol', type: 'fader', label: 'Volume', min: 0, max: 100,
                    bindings: { show: { value: { key: 'device.tv.volume' } } },
                },
            ],
            placements: { on: { x: 5, y: 5, w: 20, h: 10 }, vol: { x: 30, y: 5, w: 20, h: 60 } },
        });
        app.state = { 'device.tv.connected': true, 'device.tv.presence': 'online', 'device.tv.power': 'off', 'device.tv.volume': 20 };
        renderProject(app, proj);
        const on = app.root.querySelector('[data-element-id="on"]');
        const vol = app.root.querySelector('[data-element-id="vol"]');
        assert(app.bindings.some(b => b.elementDef?.id === 'on'),
            'the wake button reads a device key, so it has a binding to mark');

        app.state['device.tv.connected'] = false;
        app.state['device.tv.asleep'] = true; app.state['device.tv.presence'] = 'asleep';
        app.evaluateAllBindings(['device.tv.connected', 'device.tv.presence', 'device.tv.asleep']);
        assert(!on.classList.contains('device-offline'), 'asleep: the wake button stays live');
        assert(vol.classList.contains('device-offline'), 'asleep: the volume control is marked');

        app.state['device.tv.asleep'] = null; app.state['device.tv.presence'] = 'offline';
        app.evaluateAllBindings(['device.tv.asleep', 'device.tv.presence']);
        assert(on.classList.contains('device-offline'),
            'unreachable, not asleep: the wake button is marked like the rest');
        assert(vol.classList.contains('device-offline'), 'unreachable: the volume control too');
    },

    // What a device's state adds up to is the one word the server publishes,
    // device.<id>.presence. Each word alone draws what its parts drew: online
    // is up, asleep keeps the wake control's reading, every other word is
    // away. No word yet (a panel before its first snapshot) draws normally,
    // and so does a device's `connected` or `asleep` with no word beside it.
    availability_reads_the_presence_word() {
        const app = mkApp();
        const proj = project({
            elements: [
                { id: 'on', type: 'button', label: 'Power On', wake_devices: ['tv'],
                  bindings: { show: { look: { key: 'device.tv.power', default_state: 'off',
                      states: { on: { label: 'ON' }, off: { label: 'OFF' } } } } } },
                { id: 'vol', type: 'fader', label: 'Volume', min: 0, max: 100,
                  bindings: { show: { value: { key: 'device.tv.volume' } } } },
                { id: 'go', type: 'button', label: 'Go', action_devices: ['tv'] },
            ],
            placements: { on: { x: 5, y: 5, w: 20, h: 10 }, vol: { x: 30, y: 5, w: 20, h: 60 }, go: { x: 55, y: 5, w: 20, h: 10 } },
        });
        const base = { 'device.tv.power': 'off', 'device.tv.volume': 20 };
        app.state = { ...base };
        renderProject(app, proj);
        const node = (id) => app.root.querySelector(`[data-element-id="${id}"]`);
        const draw = (extra) => {
            app.state = { ...base, ...extra };
            app.evaluateAllBindings();
            return {
                offline: app.availability.deviceOffline('tv'),
                asleep: app.availability.deviceAsleep('tv'),
                wake: node('on').classList.contains('device-offline'),
                reading: node('vol').classList.contains('device-offline'),
                press: node('go').classList.contains('action-offline'),
            };
        };
        const up = { offline: false, asleep: false, wake: false, reading: false, press: false };
        const away = { offline: true, asleep: false, wake: true, reading: true, press: true };
        const expected = {
            online: up,
            disabled: away, waiting_for_driver: away, restarting: away, paused: away,
            offline: away, connecting: away,
            asleep: { offline: true, asleep: true, wake: false, reading: true, press: true },
        };
        for (const [word, want] of Object.entries(expected)) {
            const got = draw({ 'device.tv.presence': word });
            assert(JSON.stringify(got) === JSON.stringify(want),
                `${word}: want ${JSON.stringify(want)}, got ${JSON.stringify(got)}`);
        }
        const same = (label, extra, want) => {
            const got = draw(extra);
            assert(JSON.stringify(got) === JSON.stringify(want),
                `${label}: want ${JSON.stringify(want)}, got ${JSON.stringify(got)}`);
        };
        same('no word yet', {}, up);
        same('a word that is not a string', { 'device.tv.presence': null }, up);
        same('connected false with no word beside it', { 'device.tv.connected': false }, up);
        same('asleep flagged under the word offline',
            { 'device.tv.presence': 'offline', 'device.tv.asleep': true }, away);
        same('connected false under the word online',
            { 'device.tv.presence': 'online', 'device.tv.connected': false }, up);
        app.editMode = true;
        same('the design canvas, whatever the word', { 'device.tv.presence': 'offline' }, up);
    },

    // A wake press (a command that works with the device off the network,
    // `wake_devices`) goes out whatever the device's word, except under the
    // words where no command goes out at all (core/device_presence.py
    // TAKES_NO_COMMAND): a device paused for Live Test or a Device Audit,
    // turned off in the project, or waiting for its driver. A press that
    // also reaches another device is marked only when that one is away too.
    a_wake_press_is_marked_only_where_no_command_goes_out() {
        const app = mkApp();
        const wake = { action: 'device.command', device: 'tv', command: 'power_on' };
        const proj = project({
            elements: [
                { id: 'on', type: 'button', label: 'Power On', wake_devices: ['tv'],
                  bindings: { do: { press: [wake] } } },
                { id: 'all', type: 'button', label: 'All On', wake_devices: ['tv'], action_devices: ['amp'],
                  bindings: { do: { press: [wake, { action: 'device.command', device: 'amp', command: 'on' }] } } },
            ],
            placements: { on: { x: 5, y: 5, w: 20, h: 10 }, all: { x: 30, y: 5, w: 20, h: 10 } },
        });
        app.state = {};
        renderProject(app, proj);
        const marked = (id) => app.root.querySelector(`[data-element-id="${id}"]`).classList.contains('action-offline');
        const refused = new Set(['paused', 'disabled', 'waiting_for_driver']);
        const words = ['disabled', 'waiting_for_driver', 'online', 'restarting', 'asleep', 'paused', 'offline', 'connecting'];
        // Drawn whole, and as a live change of the one key, which is how a
        // pause reaches a panel that is already up.
        for (const keyed of [false, true]) {
            for (const word of words) {
                for (const amp of ['online', 'offline']) {
                    const changed = { 'device.tv.presence': word, 'device.amp.presence': amp };
                    if (keyed) {
                        Object.assign(app.state, changed);
                        app.evaluateAllBindings(Object.keys(changed));
                    } else {
                        app.state = changed;
                        app.evaluateAllBindings();
                    }
                    const want = { on: refused.has(word), all: refused.has(word) && amp !== 'online' };
                    const got = { on: marked('on'), all: marked('all') };
                    assert(JSON.stringify(got) === JSON.stringify(want),
                        `${keyed ? 'keyed' : 'whole'}: tv ${word}, amp ${amp}: want ${JSON.stringify(want)}, got ${JSON.stringify(got)}`);
                }
            }
        }
        app.state = {};
        app.evaluateAllBindings();
        assert(!marked('on') && !marked('all'), 'no word yet: nothing is marked');
    },

    // A change of the word alone redraws what reads the device: the server
    // writes it with every part it is made of, `connected` among them, and a
    // pause or a sleep moves the word without moving `connected`.
    a_change_of_presence_alone_redraws_the_device() {
        const flipped = (keys) => {
            const ids = availability().devicesFlipped(keys);
            return ids ? [...ids].sort() : null;
        };
        const cases = [
            [['device.d.presence'], ['d']],
            [['device.d.presence', 'device.e.presence', 'var.x'], ['d', 'e']],
            [['device.d.connected'], null],
            [['device.d.asleep'], null],
            [['device.d.input.1.presence'], null],
            [['device.d.input.1.connected'], null],
            [['var.d.presence', 'plugin.d.presence'], null],
            [['device..presence'], null],
            [[], null],
        ];
        for (const [keys, want] of cases) {
            const got = flipped(keys);
            assert(JSON.stringify(got) === JSON.stringify(want),
                `${JSON.stringify(keys)}: want ${JSON.stringify(want)}, got ${JSON.stringify(got)}`);
        }
        const app = mkApp();
        renderProject(app, project({
            elements: [{ id: 'vol', type: 'fader', label: 'Volume', min: 0, max: 100,
                bindings: { show: { value: { key: 'device.tv.volume' } } } }],
            placements: { vol: { x: 5, y: 5, w: 20, h: 60 } },
        }));
        app.state = { 'device.tv.presence': 'online', 'device.tv.volume': 20 };
        app.evaluateAllBindings();
        const vol = app.root.querySelector('[data-element-id="vol"]');
        assert(!vol.classList.contains('device-offline'), 'online: the reading is drawn');
        app.state['device.tv.presence'] = 'paused';
        app.evaluateAllBindings(['device.tv.presence']);
        assert(vol.classList.contains('device-offline'), 'paused: the word alone marks the reading');
        app.state['device.tv.presence'] = 'online';
        app.evaluateAllBindings(['device.tv.presence']);
        assert(!vol.classList.contains('device-offline'), 'online again: the word alone clears it');
    },

    // A fader that names no unit prints none. It used to print "%", so a dB
    // gain whose driver declared no unit read "-41.0 %"; the slider and the
    // gauge never did. A fader that names one still prints it.
    fader_with_no_unit_prints_no_unit() {
        const app = mkApp();
        const proj = project({
            elements: [
                { id: 'absent', type: 'fader', min: -100, max: 20,
                  bindings: { show: { value: { key: 'device.dsp.gain' } } } },
                { id: 'cleared', type: 'fader', min: -100, max: 20, unit: '',
                  bindings: { show: { value: { key: 'device.dsp.gain' } } } },
                { id: 'percent', type: 'fader', min: 0, max: 100, unit: '%',
                  bindings: { show: { value: { key: 'var.volume' } } } },
            ],
            placements: {
                absent: { x: 5, y: 5, w: 20, h: 60 },
                cleared: { x: 30, y: 5, w: 20, h: 60 },
                percent: { x: 55, y: 5, w: 20, h: 60 },
            },
        });
        app.state = { 'device.dsp.connected': true, 'device.dsp.presence': 'online', 'device.dsp.gain': -41, 'var.volume': 50 };
        renderProject(app, proj);
        const readout = (id) => app.root.querySelector(`[data-element-id="${id}"] .fader-value`).textContent;
        assert(readout('absent') === '-41.0', `no unit field: no unit, got ${readout('absent')}`);
        assert(readout('cleared') === '-41.0', `cleared unit: no unit, got ${readout('cleared')}`);
        assert(readout('percent') === '50.0 %', `a named unit still prints, got ${readout('percent')}`);

        app.state['device.dsp.connected'] = false; app.state['device.dsp.presence'] = 'offline';
        app.evaluateAllBindings(['device.dsp.connected', 'device.dsp.presence']);
        assert(readout('absent') === '--', `offline with no unit: just the dashes, got ${readout('absent')}`);
    },

    // The flip itself has to reach the binding. Its own key does not move when
    // a device goes away, so the incremental filter would skip it entirely --
    // the value is unchanged and what it is worth is not.
    q213_a_connectivity_flip_reaches_bindings_on_that_device() {
        const app = mkApp();
        let ran = 0;
        app.evaluateFaderValue = () => { ran++; };
        app.bindings = [{
            type: 'fader_value', element: document.createElement('div'),
            binding: { key: 'device.amp.gain' }, _fader: {},
        }];
        app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
        assert(ran === 1, 'the fader re-evaluates when its device changes reachability');
        app.evaluateAllBindings(['device.other.connected', 'device.other.presence']);
        assert(ran === 1, "but not for a device it does not read");
        app.evaluateAllBindings(['var.unrelated']);
        assert(ran === 1, 'and not for an unrelated key');
    },

    // A child key carries the device in the same second segment, so one rule
    // covers `device.<id>.<prop>` and `device.<id>.<type>.<local>.<prop>`.
    q213_child_entity_keys_belong_to_their_parent_device() {
        const app = mkApp();
        assert(availability().deviceIdForKey('device.amp.gain') === 'amp', 'device property');
        assert(availability().deviceIdForKey('device.amp.input.1.mute') === 'amp', 'child property');
        assert(availability().deviceIdForKey('var.volume') === null, 'a variable names no device');
        assert(availability().deviceIdForKey('plugin.x.y') === null, 'nor does a plugin key');
        // The platform-maintained ones describe the device rather than report
        // from it, so a panel bound to them is reporting the fault.
        for (const prop of ['connected', 'name', 'offline_reason', 'offline_detail',
            'enabled', 'paused', 'orphaned', 'orphan_reason',
            'reconnect_attempt', 'reconnect_failed']) {
            assert(availability().deviceIdForKey(`device.amp.${prop}`) === null,
                `device.<id>.${prop} keeps telling the truth when the device is gone`);
        }
    },

    // The one thing that must NOT go quiet: the controls that exist to report
    // the fault. A label bound to offline_detail and an LED bound to connected
    // are the panel's only honest voice while everything else is unknown.
    q213_the_controls_that_report_the_fault_keep_working() {
        const app = mkApp();
        const proj = project({
            elements: [
                { id: 'why', type: 'label', text: '',
                  bindings: { show: { value: { key: 'device.amp.offline_detail' } } } },
                { id: 'dot', type: 'status_led',
                  bindings: { show: { look: { key: 'device.amp.connected',
                      map: { true: '#0f0', false: '#f00' }, default: '#9E9E9E' } } } },
            ],
            placements: { why: { x: 5, y: 5, w: 30, h: 8 }, dot: { x: 40, y: 5, w: 6, h: 6 } },
        });
        app.state = {
            'device.amp.connected': false, 'device.amp.presence': 'offline',
            'device.amp.offline_detail': 'Connection refused by 192.168.4.75:4321',
        };
        renderProject(app, proj);
        const why = app.root.querySelector('[data-element-id="why"]');
        assert(why.textContent === 'Connection refused by 192.168.4.75:4321',
            `the reason still prints, got "${why.textContent}"`);
        assert(!why.classList.contains('device-offline'),
            'and is not marked unavailable -- it is the thing that works');
        const dot = app.root.querySelector('[data-element-id="dot"]');
        assert(!dot.classList.contains('device-offline'),
            'the connected LED is not blanked by the state it exists to show');
    },

    // The mute button. `evaluateFeedback` resolves a null value to
    // `default_state`, so "unknown" was rendering as whatever state was
    // nominated as the default -- the not-muted face, over a muted amplifier.
    q213_a_state_look_asserts_nothing_while_the_device_is_gone() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'mute', type: 'button', label: 'Amp mute',
                style: { bg_color: '#222222' },
                bindings: { show: { look: {
                    key: 'device.amp.input.1.mute', default_state: 'false',
                    states: {
                        true: { label: 'MUTED', bg_color: '#cc0000' },
                        false: { label: 'MUTE', bg_color: '#111111' },
                    },
                } } },
            }],
            placements: { mute: { x: 5, y: 5, w: 20, h: 10 } },
        });
        // Connected, with the child key cleared: the default state is drawn,
        // which is the documented behaviour and stays.
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online' };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        assert(el.textContent.includes('MUTE') && !el.textContent.includes('MUTED'),
            `connected: the default state is drawn, got "${el.textContent}"`);
        assert(el.style.backgroundColor === 'rgb(17, 17, 17)',
            `connected: with its colour, got ${el.style.backgroundColor}`);

        app.state['device.amp.connected'] = false; app.state['device.amp.presence'] = 'offline';
        app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
        assert(el.textContent.includes('Amp mute'),
            `offline: the button falls back to its own label, got "${el.textContent}"`);
        assert(el.style.backgroundColor === 'rgb(34, 34, 34)',
            `offline: and its own colour, asserting no state, got ${el.style.backgroundColor}`);
        assert(el.classList.contains('device-offline'), 'offline: and reads as unavailable');

        // A state's WORD is a claim too, and a control with no name of its own
        // has nothing honest to fall back to -- so it says nothing.
        const app2 = mkApp();
        const proj2 = project({
            elements: [
                { id: 'nameless', type: 'button',
                  bindings: { show: { look: { key: 'device.amp.mute_state', default_state: 'off',
                      states: { on: { label: 'MUTED' }, off: { label: 'LIVE' } } } } } },
                { id: 'lbl', type: 'label', text: 'Amplifier',
                  bindings: { show: { look: { key: 'device.amp.mute_state', default_state: 'off',
                      states: { on: { label: 'MUTED', text_color: '#f00' }, off: { label: 'LIVE' } } } } } },
            ],
            placements: { nameless: { x: 5, y: 20, w: 20, h: 10 }, lbl: { x: 30, y: 20, w: 20, h: 10 } },
        });
        app2.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.mute_state': 'on' };
        renderProject(app2, proj2);
        const nameless = app2.root.querySelector('[data-element-id="nameless"]');
        const lbl = app2.root.querySelector('[data-element-id="lbl"]');
        assert(nameless.textContent === 'MUTED', `connected, got "${nameless.textContent}"`);
        assert(lbl.textContent === 'MUTED', `connected label, got "${lbl.textContent}"`);
        app2.state['device.amp.connected'] = false; app2.state['device.amp.presence'] = 'offline';
        app2.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
        assert(nameless.textContent === '',
            `offline: a nameless button says nothing, got "${nameless.textContent}"`);
        assert(lbl.textContent === 'Amplifier',
            `offline: a label goes back to its own words, got "${lbl.textContent}"`);
        assert(lbl.style.color === '', `offline: and its own colour, got ${lbl.style.color}`);
    },

    // The photographed label: "Amp draw: 0.00 A" for an amplifier drawing
    // 0.076 A through a broken port. The sentence stays, the number goes.
    q213_a_bound_label_keeps_its_sentence_and_loses_its_number() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'draw', type: 'label', text: '',
                bindings: { show: { value: {
                    key: 'device.amp.ac_line_current', format: 'Amp draw: {value} A',
                } } },
            }],
            placements: { draw: { x: 5, y: 5, w: 30, h: 8 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.ac_line_current': 0 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="draw"]');
        assert(el.textContent === 'Amp draw: 0 A', `connected, got "${el.textContent}"`);
        app.state['device.amp.connected'] = false; app.state['device.amp.presence'] = 'offline';
        app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
        assert(el.textContent === 'Amp draw: -- A', `offline, got "${el.textContent}"`);
    },

    // A label whose words are its look's, and which has none of its own: the
    // server sends that as `text: null`, and it was drawn as the word "null".
    a_label_with_only_a_look_says_nothing_of_a_device_that_is_away() {
        const away = (over, look) => {
            const app = mkApp();
            app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.fuse': 'good' };
            renderProject(app, project({
                elements: [{ id: 'fuse', type: 'label', ...over, bindings: { show: { look: { key: 'device.amp.fuse', ...look } } } }],
                placements: { fuse: { x: 5, y: 5, w: 30, h: 8 } },
            }));
            const node = app.root.querySelector('[data-element-id="fuse"]');
            const drawn = [node.textContent];
            app.state['device.amp.connected'] = false; app.state['device.amp.presence'] = 'offline';
            app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
            drawn.push(node.textContent);
            app.state['device.amp.connected'] = true; app.state['device.amp.presence'] = 'online';
            app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
            drawn.push(node.textContent);
            return drawn;
        };
        const words = { states: { good: { label: 'Good' }, blown: { label: 'Blown' } } };
        const halves = { condition: { equals: 'good' }, label_active: 'Good', label_inactive: 'Check' };
        const colours = { states: { good: { bg_color: '#00ff00' } } };
        sameWords(away({ text: null }, words), ['Good', '--', 'Good'], 'a state names the words');
        sameWords(away({}, words), ['Good', '--', 'Good'], 'no text at all');
        sameWords(away({ text: null }, halves), ['Good', '--', 'Good'], 'the two-state form');
        sameWords(away({ text: 'Fuse' }, words), ['Good', 'Fuse', 'Good'], 'its own words come back');
        sameWords(away({ text: null }, colours), ['', '', ''], 'a look that only colours leaves it blank');
    },

    // The words on a lit row, picked to read on its fill as a lit button's
    // are: the built-in accents run from dark blue to amber.
    a_lit_list_row_is_readable_on_its_fill() {
        const rows = (m) => [...m.node().querySelectorAll('.list-item')].map((row) => row.style.color);
        const list = (style) => levelMount({ id: 'x', type: 'list', items: [{ value: 'a' }, { value: 'b' }], style }, { state: {} });
        const amber = list({ item_active_bg: '#ffa726' });
        sameWords(rows(amber), ['', ''], 'nothing lit: the list\'s own colour');
        amber.node().querySelectorAll('.list-item')[1].click();
        sameWords(rows(amber), ['', 'rgb(17, 17, 17)'], 'dark words on amber');
        amber.node().querySelectorAll('.list-item')[0].click();
        sameWords(rows(amber), ['rgb(17, 17, 17)', ''], 'and a row no longer lit goes back');
        const navy = list({ item_active_bg: '#0d47a1' });
        navy.node().querySelectorAll('.list-item')[0].click();
        sameWords(rows(navy), ['rgb(255, 255, 255)', ''], 'white words on navy');
        const named = list({ item_active_bg: 'tomato' });
        named.node().querySelectorAll('.list-item')[0].click();
        sameWords(rows(named), ['', ''], 'a fill that cannot be read keeps the list\'s own colour');
    },

    // Every other value renderer. Each of these printed something before: the
    // slider its range floor, the select its stale option, the list its last
    // lit row, the meter and gauge their frozen readings.
    q213_every_value_renderer_has_an_unknown_form() {
        const app = mkApp();
        app.state = { 'device.d.v': 42, 'device.d.connected': true, 'device.d.presence': 'online' };
        const offline = () => { app.state['device.d.connected'] = false; app.state['device.d.presence'] = 'offline'; };

        // Slider
        const { node: sliderNode, b: sb } = drawnLevel(app, {
            id: 's', type: 'slider', min: 0, max: 100, unit: '%', style: { show_value: true },
            bindings: { show: { value: { key: 'device.d.v' } } },
        });
        const input = sliderNode.querySelector('input[type=range]');
        const fill = sliderNode.querySelector('.slider-fill');
        const sliderOut = sliderNode.querySelector('.slider-value');
        app.evaluateSliderValue(sb);
        assert(sliderOut.textContent === '42 %', `slider connected, got ${sliderOut.textContent}`);
        offline();
        app.evaluateSliderValue(sb);
        assert(sliderOut.textContent === '-- %', `slider offline, got ${sliderOut.textContent}`);
        assert(fill.style.width === '0%', `slider fill emptied, got ${fill.style.width}`);

        // Select — no selection at all, not the first option
        app.state['device.d.connected'] = true; app.state['device.d.presence'] = 'online';
        const sel = document.createElement('select');
        for (const v of ['a', 'b']) { const o = document.createElement('option'); o.value = v; sel.appendChild(o); }
        app.state['device.d.input'] = 'b';
        const selB = { type: 'select_value', element: sel, elementDef: { id: 'sel' }, binding: { key: 'device.d.input' } };
        app.evaluateSelectValue(selB);
        assert(sel.value === 'b', 'select connected');
        offline();
        app.evaluateSelectValue(selB);
        assert(sel.selectedIndex === -1, `select offline shows nothing, got index ${sel.selectedIndex}`);

        // Gauge
        app.state['device.d.connected'] = true; app.state['device.d.presence'] = 'online';
        const { node: gaugeNode, b: gb } = drawnLevel(app, {
            id: 'g', type: 'gauge', min: 0, max: 100, unit: '%', zones: [],
            bindings: { show: { value: { key: 'device.d.v' } } },
        });
        const fgPath = gaugeNode.querySelector('[data-role=gauge-fg]');
        const valueText = gaugeNode.querySelector('[data-role=gauge-value]');
        app.evaluateGaugeValue(gb);
        assert(valueText.textContent === '42%', `gauge connected, got ${valueText.textContent}`);
        offline();
        app.evaluateGaugeValue(gb);
        assert(valueText.textContent === '--%', `gauge offline, got ${valueText.textContent}`);
        assert(fgPath.getAttribute('d') === '', 'gauge arc cleared');

        // Level meter
        app.state['device.d.connected'] = true; app.state['device.d.presence'] = 'online';
        const { node: meterNode, b: mb } = drawnLevel(app, {
            id: 'm', type: 'level_meter', min: 0, max: 100, style: { meter_segments: 4, show_peak: false },
            bindings: { show: { value: { key: 'device.d.v' } } },
        });
        const bar = meterNode.querySelector('.meter-bar');
        app.evaluateLevelMeterValue(mb);
        assert(bar.querySelectorAll('.lit').length > 0, 'meter connected lights segments');
        offline();
        app.evaluateLevelMeterValue(mb);
        assert(bar.querySelectorAll('.lit').length === 0, 'meter offline lights nothing');

        // Text input
        app.state['device.d.connected'] = true; app.state['device.d.presence'] = 'online';
        const ti = document.createElement('input'); ti.type = 'text';
        const tb = { type: 'text_input_value', element: ti, elementDef: { id: 't' }, binding: { key: 'device.d.name_field' } };
        app.state['device.d.name_field'] = 'Podium';
        app.evaluateTextInputValue(tb);
        assert(ti.value === 'Podium', 'text input connected');
        offline();
        app.evaluateTextInputValue(tb);
        assert(ti.value === '', 'text input offline is empty');

        // List selection
        app.state['device.d.connected'] = true; app.state['device.d.presence'] = 'online';
        const scrollArea = document.createElement('div');
        const row = document.createElement('div');
        row.className = 'list-item'; row.dataset.value = 'x';
        scrollArea.appendChild(row);
        const lb = {
            type: 'list_selected', element: document.createElement('div'), elementDef: { id: 'l' },
            binding: { key: 'device.d.sel' },
            _list: { scrollArea, itemBg: '#111', itemActiveBg: '#0af', selectedValues: new Set() },
        };
        app.state['device.d.sel'] = 'x';
        app.evaluateListSelected(lb);
        assert(row.classList.contains('active'), 'list connected lights the routed row');
        offline();
        app.evaluateListSelected(lb);
        assert(!row.classList.contains('active'), 'list offline lights nothing');
    },

    // A matrix can span several switchers, so going quiet about the live ones
    // because a third is down would be its own lie. It is marked per row.
    //
    // ALL THREE STYLES, deliberately: they are three different renderers and
    // only the tile wall has a row element that looks like a row. Covering the
    // tile wall alone is what let the crosspoint ship marking nothing at all --
    // it is a flat CSS grid, so the `closest('tr')` that found a row in a table
    // found null in a browser, silently, with this scenario green.
    q213_a_matrix_is_marked_one_destination_at_a_time() {
        const proj = (style) => project({
            elements: [{
                id: 'mx', type: 'matrix', matrix_style: style,
                matrix_config: {
                    sources: [{ value: 1, label: 'Laptop' }, { value: 2, label: 'Cam' }],
                    destinations: [
                        { value: 1, label: 'Left', route_key: 'device.sw_a.route_1' },
                        { value: 2, label: 'Right', route_key: 'device.sw_b.route_1' },
                    ],
                },
            }],
            placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
        });
        const state = () => ({
            'device.sw_a.connected': true, 'device.sw_a.presence': 'online', 'device.sw_a.route_1': 1,
            'device.sw_b.connected': false, 'device.sw_b.presence': 'offline', 'device.sw_b.route_1': 2,
        });

        // Tiles — one card per destination.
        const tilesApp = mkApp();
        tilesApp.state = state();
        renderProject(tilesApp, proj('tiles'));
        const tiles = tilesApp.root.querySelectorAll('.matrix-tile');
        assert(tiles.length === 2, `two destination tiles, got ${tiles.length}`);
        assert(!tiles[0].classList.contains('device-offline'),
            'tiles: the live switcher keeps drawing its route');
        assert(tiles[1].classList.contains('device-offline'),
            'tiles: the unreachable one is marked, and only it');
        const routed = tiles[1].querySelector('.matrix-tile-source');
        assert(!/Cam/.test(routed ? routed.textContent : ''),
            `tiles: and it does not name the source it last reported, got "${routed && routed.textContent}"`);

        // List — one row per destination.
        const listApp = mkApp();
        listApp.state = state();
        renderProject(listApp, proj('list'));
        const rows = listApp.root.querySelectorAll('.matrix-list-row');
        assert(rows.length === 2, `two list rows, got ${rows.length}`);
        assert(!rows[0].classList.contains('device-offline'), 'list: the live row is untouched');
        assert(rows[1].classList.contains('device-offline'), 'list: the dead row is marked');

        // Crosspoint — a FLAT grid with no row element at all: a destination
        // name followed by one cell per source. The whole row has to be marked
        // node by node, or a row of live-looking crosspoints sits beside a
        // name that says the device is gone.
        const crossApp = mkApp();
        crossApp.state = state();
        renderProject(crossApp, proj('crosspoint'));
        const headers = crossApp.root.querySelectorAll('.matrix-output-header[data-output-idx]');
        assert(headers.length === 2, `two destination headers, got ${headers.length}`);
        assert(!headers[0].closest('tr'),
            'the crosspoint is a CSS grid, not a table -- if this ever fails, revisit the walk');
        assert(!headers[0].classList.contains('device-offline'), 'crosspoint: live name untouched');
        assert(headers[1].classList.contains('device-offline'), 'crosspoint: dead name marked');
        const rowCells = (header) => {
            const out = [];
            let n = header.nextElementSibling;
            while (n && !n.classList.contains('matrix-output-header')) { out.push(n); n = n.nextElementSibling; }
            return out;
        };
        const live = rowCells(headers[0]);
        const dead = rowCells(headers[1]);
        assert(live.length === 2 && dead.length === 2,
            `one cell per source in each row, got ${live.length} and ${dead.length}`);
        assert(live.every(c => !c.classList.contains('device-offline')),
            'crosspoint: not one cell of the live row is marked');
        assert(dead.every(c => c.classList.contains('device-offline')),
            'crosspoint: every cell of the dead row is marked, not just its name');
    },

    // The absent case is NOT the offline case. A panel drawn before its first
    // snapshot, and the Builder canvas previewing a page with no device state
    // at all, must render normally rather than as a wall of dead controls.
    q213_no_connected_key_is_not_a_claim_that_the_device_is_down() {
        const app = mkApp();
        const b = {
            type: 'text', element: document.createElement('div'),
            elementDef: { id: 'x' }, binding: { key: 'device.amp.gain' },
        };
        app.state = {};
        assert(app.availability.readingOffline(b) === false, 'no key at all');
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online' };
        assert(app.availability.readingOffline(b) === false, 'connected');
        app.state = { 'device.amp.connected': false, 'device.amp.presence': 'offline' };
        assert(app.availability.readingOffline(b) === true, 'and only an explicit false counts');
    },

    // The design canvas never draws it. Being unreachable is a runtime
    // condition, and the treatment REPLACES the design rather than filling it
    // in -- so on a bench where the gear is not plugged in yet, an author
    // would be laying out colours and artwork they cannot see. Preview runs
    // the same renderer over a real socket and is where that question is
    // answered.
    q213_the_design_canvas_draws_the_live_look() {
        const proj = () => project({
            elements: [{
                id: 'gain', type: 'fader', label: 'Gain',
                min: -80, max: 0, unit: 'dB',
                bindings: { show: { value: { key: 'device.amp.gain' } } },
            }],
            placements: { gain: { x: 5, y: 5, w: 20, h: 60 } },
        });
        const state = { 'device.amp.connected': false, 'device.amp.presence': 'offline', 'device.amp.gain': -6.0 };

        const designer = mkApp();
        designer.editMode = true;
        designer.state = { ...state };
        renderProject(designer, proj());
        const dEl = designer.root.querySelector('[data-element-id="gain"]');
        assert(!dEl.classList.contains('device-offline'),
            'the canvas draws the control as designed, not as the room finds it');
        assert(dEl.querySelector('.fader-value').textContent === '-6.0 dB',
            `and shows the live value, got ${dEl.querySelector('.fader-value').textContent}`);
        assert(window.getComputedStyle(dEl.querySelector('.fader-handle')).visibility === 'visible',
            'with its handle, which is half of what a fader looks like');

        // Preview and the real panel are the same renderer with editMode off.
        const preview = mkApp();
        preview.state = { ...state };
        renderProject(preview, proj());
        const pEl = preview.root.querySelector('[data-element-id="gain"]');
        assert(pEl.classList.contains('device-offline'),
            'preview shows what the room sees');
        assert(pEl.querySelector('.fader-value').textContent === '-- dB',
            `including no value, got ${pEl.querySelector('.fader-value').textContent}`);
    },

    // One element can carry several bindings naming different devices. It is
    // unavailable while ANY of them is gone, and only becomes available again
    // when the last one comes back.
    q213_an_element_is_unavailable_while_any_of_its_devices_is() {
        const app = mkApp();
        const host = document.createElement('div');
        app.elementMap = { e: { el: host, elementDef: { id: 'e' } } };
        const a = { elementDef: { id: 'e' }, element: host, binding: { key: 'device.a.v' } };
        const b = { elementDef: { id: 'e' }, element: host, binding: { key: 'device.b.v' } };
        app.state = { 'device.a.presence': 'offline', 'device.b.presence': 'online' };
        app.availability.markReading(a);
        app.availability.markReading(b);
        assert(host.classList.contains('device-offline'), 'one gone is enough');
        app.state = { 'device.a.presence': 'online', 'device.b.presence': 'online' };
        app.availability.markReading(a);
        assert(!host.classList.contains('device-offline'), 'and both back clears it');
    },

    // --- a refused command leaves the operator's value standing ------
    //
    // Measured on real hardware: the fader was dragged to -40.5 dB, the command
    // was refused, the band said so and went away, and the wall kept reading
    // -40.5 dB over an amplifier at 0.0. A refusal changes no state, so there
    // is no push coming to overwrite the move -- only a reload heals it, and a
    // wall tablet is the one browser that is never reloaded.

    // the device is RIGHT THERE and has not reported this reading yet.
    //
    // A different sentence from the offline mark's "the device is unreachable", and it now
    // happens on every fresh connection: a declared state variable holds no
    // value until the device sends one, where it used to hold a number the
    // platform invented. Three renderers' null branch invented one of their own
    // on top of that -- the fader and the slider parked at their floor, the
    // select showed its first option -- which on a live device is a confident
    // wrong answer with nothing to mark it.
    q172_a_live_device_that_has_not_reported_draws_no_value() {
        const app = mkApp();
        app.state = { 'device.d.connected': true, 'device.d.presence': 'online', 'device.d.v': null };

        // Fader: no handle, no aria value, "-- dB".
        const { node: faderNode, b: fb } = drawnLevel(app, {
            id: 'f', type: 'fader', min: -80, max: 0, unit: 'dB',
            bindings: { show: { value: { key: 'device.d.v' } } },
        });
        const handle = faderNode.querySelector('.fader-handle');
        const faderOut = faderNode.querySelector('.fader-value');
        app.evaluateFaderValue(fb);
        assert(faderOut.textContent === '-- dB', `fader unreported, got ${faderOut.textContent}`);
        assert(handle.classList.contains('no-reading'), 'fader handle hidden while unreported');
        assert(!handle.hasAttribute('aria-valuenow'), 'fader announces no value while unreported');

        // Slider: empty travel, hidden thumb, "-- %".
        const { node: sliderNode, b: sb } = drawnLevel(app, {
            id: 's', type: 'slider', min: 0, max: 100, unit: '%', style: { show_value: true },
            bindings: { show: { value: { key: 'device.d.v' } } },
        });
        const input = sliderNode.querySelector('input[type=range]');
        const fill = sliderNode.querySelector('.slider-fill');
        const sliderOut = sliderNode.querySelector('.slider-value');
        app.evaluateSliderValue(sb);
        assert(sliderOut.textContent === '-- %', `slider unreported, got ${sliderOut.textContent}`);
        assert(input.classList.contains('no-reading'), 'slider thumb hidden while unreported');
        assert(fill.style.width === '0%', `slider fill emptied, got ${fill.style.width}`);

        // Select: no selection, not the first option.
        const sel = document.createElement('select');
        for (const v of ['hdmi1', 'hdmi2']) {
            const o = document.createElement('option'); o.value = v; sel.appendChild(o);
        }
        app.state['device.d.input'] = null;
        const selB = {
            type: 'select_value', element: sel, elementDef: { id: 'sel' },
            binding: { key: 'device.d.input' },
        };
        app.evaluateSelectValue(selB);
        assert(sel.selectedIndex === -1, `select unreported shows nothing, got ${sel.selectedIndex}`);

        // Gauge: no arc, "--%".
        const { node: gaugeNode, b: gb } = drawnLevel(app, {
            id: 'g', type: 'gauge', min: 0, max: 100, unit: '%', zones: [],
            bindings: { show: { value: { key: 'device.d.v' } } },
        });
        const fgPath = gaugeNode.querySelector('[data-role=gauge-fg]');
        const valueText = gaugeNode.querySelector('[data-role=gauge-value]');
        app.evaluateGaugeValue(gb);
        assert(valueText.textContent === '--%', `gauge unreported, got ${valueText.textContent}`);
        assert(fgPath.getAttribute('d') === '', 'gauge arc cleared while unreported');

        // Formatted label: the sentence keeps its shape, "Amp draw: -- A".
        // Rendered through the real page, because the label's text is written
        // on the way through renderProject rather than by a named evaluator.
        const app2 = mkApp();
        const proj = project({
            elements: [{
                id: 'draw', type: 'label', text: '',
                bindings: { show: { value: {
                    key: 'device.amp.ac_line_current', format: 'Amp draw: {value} A',
                } } },
            }],
            placements: { draw: { x: 5, y: 5, w: 30, h: 8 } },
        });
        app2.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.ac_line_current': null };
        renderProject(app2, proj);
        const labelEl = app2.root.querySelector('[data-element-id="draw"]');
        assert(labelEl.textContent === 'Amp draw: -- A',
            `label unreported, got "${labelEl.textContent}"`);
    },

    // The two states must not look the same. The offline dimmed-and-dashed mark
    // means "this control cannot be trusted"; a device that is answering and
    // has simply not sent this reading yet has not earned it, and its own CSS
    // comment says "--" alone cannot be told from "nothing reported yet" --
    // which is exactly the distinction being drawn here.
    q172_an_unreported_reading_is_not_the_unavailable_mark() {
        const app = mkApp();
        const { node: el, b } = drawnLevel(app, {
            id: 'f', type: 'fader', min: -80, max: 0, unit: 'dB',
            bindings: { show: { value: { key: 'device.d.v' } } },
        });
        const handle = el.querySelector('.fader-handle');
        const out = el.querySelector('.fader-value');

        // Live device, nothing reported: no value, no mark.
        app.state = { 'device.d.connected': true, 'device.d.presence': 'online', 'device.d.v': null };
        app.evaluateFaderValue(b);
        assert(out.textContent === '-- dB', 'unreported reads --');
        assert(!el.classList.contains('device-offline'),
            'a live device is not marked unavailable');

        // Same absent value, device now gone: the mark appears.
        app.state['device.d.connected'] = false; app.state['device.d.presence'] = 'offline';
        app.evaluateFaderValue(b);
        assert(el.classList.contains('device-offline'),
            'an unreachable device is marked unavailable');

        // And a real reading clears both.
        app.state['device.d.connected'] = true; app.state['device.d.presence'] = 'online';
        app.state['device.d.v'] = -6;
        app.evaluateFaderValue(b);
        assert(out.textContent === '-6.0 dB', `reported reads the value, got ${out.textContent}`);
        assert(!handle.classList.contains('no-reading'), 'handle returns with a reading');
        assert(!el.classList.contains('device-offline'), 'mark cleared with a reading');
    },

    // Found while writing the scenarios above, and fixed with them: the first
    // draw of a fader used an inline copy of the drag's update, missing its one
    // aria line. Nothing announced a reading until somebody dragged the handle,
    // and the arrow keys read their starting point out of that attribute -- so
    // the first press of Down on a freshly-drawn fader went to the floor.
    q206_a_fader_announces_the_value_it_is_drawing() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'gain', type: 'fader', min: -80, max: 0, unit: 'dB',
                bindings: { show: { value: { key: 'device.amp.gain' } } },
            }],
            placements: { gain: { x: 5, y: 5, w: 20, h: 60 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.gain': -6.0 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="gain"]');
        const handle = el.querySelector('.fader-handle');
        assert(handle.getAttribute('aria-valuenow') === '-6',
            `drawn without being touched, got ${handle.getAttribute('aria-valuenow')}`);

        // And a state update keeps it in step, or the next keystroke would step
        // off the value before last.
        app.state['device.amp.gain'] = -12.0;
        app.evaluateAllBindings(['device.amp.gain']);
        assert(handle.getAttribute('aria-valuenow') === '-12',
            `after a state update, got ${handle.getAttribute('aria-valuenow')}`);
        handle.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown' }));
        assert(el.querySelector('.fader-value').textContent === '-13.0 dB',
            `so an arrow key steps from where the handle is, got ${el.querySelector('.fader-value').textContent}`);
    },

    // The photographed fader. The optimistic move is the panel working; what
    // has to change is what is left on screen once the answer is "no".
    q206_a_refused_change_puts_the_fader_back() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'gain', type: 'fader', label: 'Gain',
                min: -80, max: 0, unit: 'dB',
                bindings: { show: { value: { key: 'device.amp.gain' } } },
            }],
            placements: { gain: { x: 5, y: 5, w: 20, h: 60 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.gain': -6.0 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="gain"]');
        const handle = el.querySelector('.fader-handle');
        const readout = el.querySelector('.fader-value');
        assert(readout.textContent === '-6.0 dB', `starts at the device value, got ${readout.textContent}`);

        // The press, through the real path: the keyboard arrow moves the handle
        // and sends, exactly as a drag does, without needing a layout engine.
        handle.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown' }));
        assert(readout.textContent === '-7.0 dB',
            `the control moves the moment it is touched, got ${readout.textContent}`);

        app.handleMessage({
            type: 'error', source_type: 'ui.change', element_id: 'gain',
            message: "'set_fader': 'channel' is required",
        });
        assert(readout.textContent === '-6.0 dB',
            `refused: back to the value the panel knows, got ${readout.textContent}`);
        assert(handle.style.bottom === '92.5%',
            `refused: and the handle with it, got ${handle.style.bottom}`);
        // The band is the other half and must survive the revert.
        const band = document.getElementById('panel-failure-message');
        assert(band && band.classList.contains('visible')
            && band.textContent === "'set_fader': 'channel' is required",
            'the reason is still on screen');
    },

    // Why a plain re-evaluation is not the fix, and must not be substituted for
    // one later: the state never moved, so every memoised renderer decides it
    // has nothing to do and leaves the rejected value exactly where it is.
    q206_the_memo_is_what_kept_the_wrong_value_standing() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'gain', type: 'fader', min: -80, max: 0, unit: 'dB',
                bindings: { show: { value: { key: 'device.amp.gain' } } },
            }],
            placements: { gain: { x: 5, y: 5, w: 20, h: 60 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.gain': -6.0 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="gain"]');
        const readout = el.querySelector('.fader-value');
        el.querySelector('.fader-handle')
            .dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown' }));
        assert(readout.textContent === '-7.0 dB', 'moved');

        app.evaluateAllBindings();
        assert(readout.textContent === '-7.0 dB',
            'a plain re-evaluation is a no-op here -- the memo short-circuits it');
        app._revertRefusedInteraction('gain');
        assert(readout.textContent === '-6.0 dB',
            `the revert forgets the memo first, got ${readout.textContent}`);
    },

    // The frame names the control it is about, so a slow failure from one press
    // cannot reach in and rewrite whatever was touched after it. With no name
    // on the frame -- a rate limit, an ack, a macro step -- the last thing
    // touched is the answer, which is what the failure band already assumes.
    q206_the_revert_lands_on_the_control_the_refusal_is_about() {
        const app = mkApp();
        const fader = (id, key) => ({
            id, type: 'fader', min: -80, max: 0, unit: 'dB',
            bindings: { show: { value: { key } } },
        });
        const proj = project({
            elements: [fader('a', 'device.amp.gain'), fader('b', 'device.amp.aux')],
            placements: { a: { x: 5, y: 5, w: 20, h: 60 }, b: { x: 30, y: 5, w: 20, h: 60 } },
        });
        app.state = {
            'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.gain': -6.0, 'device.amp.aux': -20.0,
        };
        renderProject(app, proj);
        const readout = (id) => app.root
            .querySelector(`[data-element-id="${id}"] .fader-value`);
        const nudge = (id) => app.root.querySelector(`[data-element-id="${id}"] .fader-handle`)
            .dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown' }));
        nudge('a');
        nudge('b');
        assert(readout('a').textContent === '-7.0 dB' && readout('b').textContent === '-21.0 dB',
            'both moved');

        app.handleMessage({ type: 'error', source_type: 'ui.change', element_id: 'a', message: 'no' });
        assert(readout('a').textContent === '-6.0 dB', 'the named control goes back');
        assert(readout('b').textContent === '-21.0 dB',
            `and nothing else does, got ${readout('b').textContent}`);

        // Unnamed: the panel last sent for 'b' (send() records it), so that is
        // the one a connection-level refusal is about.
        app.send({ type: 'ui.change', element_id: 'b', value: -21.0 });
        app.handleMessage({ type: 'error', message: 'Rate limit exceeded' });
        assert(readout('b').textContent === '-20.0 dB',
            `an unnamed refusal falls back to the last control touched, got ${readout('b').textContent}`);
    },

    slider_keeps_receiving_feedback_after_pointer_release() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'level', type: 'slider', min: 0, max: 100, unit: '%',
                send_on_release: true, style: { show_value: true },
                bindings: { show: { value: { key: 'device.amp.level' } } },
            }],
            placements: { level: { x: 5, y: 5, w: 40, h: 15 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.level': 35 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="level"]');
        const input = el.querySelector('input[type=range]');
        const readout = el.querySelector('.slider-value');
        input.focus();
        input.dispatchEvent(new window.Event('pointerdown'));
        input.value = '43';
        input.dispatchEvent(new window.Event('input'));
        app.handleMessage({ type: 'state.update', changes: { 'device.amp.level': 37 } });
        assert(readout.textContent === '43 %', 'an active drag keeps its selected value');
        input.dispatchEvent(new window.Event('change'));
        input.dispatchEvent(new window.Event('pointerup'));
        app.handleMessage({ type: 'state.update', changes: { 'device.amp.level': 27 } });
        assert(document.activeElement === input, 'release retains keyboard focus');
        assert(readout.textContent === '27 %', `released control follows the device, got ${readout.textContent}`);
        assert(input.value === '27', 'the thumb follows the external change too');
        app.handleMessage({ type: 'state.update', changes: { 'device.amp.connected': false, 'device.amp.presence': 'offline' } });
        assert(readout.textContent === '-- %', 'focus cannot preserve a reading after disconnection');
        assert(input.classList.contains('no-reading'), 'the unavailable thumb is hidden');
    },

    slider_keeps_receiving_feedback_after_keyboard_change() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'level', type: 'slider', min: 0, max: 100, unit: '%',
                send_on_release: true, style: { show_value: true },
                bindings: { show: { value: { key: 'device.amp.level' } } },
            }],
            placements: { level: { x: 5, y: 5, w: 40, h: 15 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.level': 35 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="level"]');
        const input = el.querySelector('input[type=range]');
        const readout = el.querySelector('.slider-value');
        input.focus();
        input.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowRight' }));
        input.value = '36'; // jsdom does not implement the native range default action.
        input.dispatchEvent(new window.Event('input'));
        input.dispatchEvent(new window.Event('change'));
        input.dispatchEvent(new window.KeyboardEvent('keyup', { key: 'ArrowRight' }));
        app.handleMessage({ type: 'state.update', changes: { 'device.amp.level': 36 } });
        app.handleMessage({ type: 'state.update', changes: { 'device.amp.level': 22 } });
        assert(document.activeElement === input, 'the control stays available to the keyboard');
        assert(readout.textContent === '22 %', `keyboard focus must not suppress later feedback, got ${readout.textContent}`);
        assert(input.value === '22', 'the next key press starts from the actual level');
    },

    // A range input retains focus after a drag. A refusal must restore the
    // reported value without requiring the operator to move focus elsewhere.
    q206_a_refused_slider_goes_back_even_though_it_still_has_focus() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'vol', type: 'slider', min: 0, max: 100, unit: '%',
                style: { show_value: true },
                bindings: { show: { value: { key: 'device.amp.vol' } } },
            }],
            placements: { vol: { x: 5, y: 5, w: 40, h: 10 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.vol': 30 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="vol"]');
        const input = el.querySelector('input[type=range]');
        const readout = el.querySelector('.slider-value');
        input.focus();
        input.value = '80';
        input.dispatchEvent(new window.Event('input'));
        assert(readout.textContent === '80 %', `moved, got ${readout.textContent}`);
        assert(document.activeElement === input, 'and still has focus, as a real drag leaves it');

        app.handleMessage({ type: 'error', source_type: 'ui.change', element_id: 'vol', message: 'no' });
        assert(readout.textContent === '30 %', `refused: back to 30, got ${readout.textContent}`);
        assert(input.value === '30', `and the thumb with it, got ${input.value}`);

        // The drag half of that guard still holds: a finger on the control wins.
        input.value = '80';
        input.dispatchEvent(new window.Event('input'));
        input._dragging = true;
        app.handleMessage({ type: 'error', source_type: 'ui.change', element_id: 'vol', message: 'no' });
        assert(readout.textContent === '80 %',
            `a control being dragged is left alone, got ${readout.textContent}`);
    },

    // Same rule on the fader: the release sends again, so a refusal of THAT
    // send is what puts it back. Yanking the handle away from the finger
    // holding it would be worse than the stale number.
    q206_a_control_the_operator_is_still_holding_is_left_alone() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'gain', type: 'fader', min: -80, max: 0, unit: 'dB',
                bindings: { show: { value: { key: 'device.amp.gain' } } },
            }],
            placements: { gain: { x: 5, y: 5, w: 20, h: 60 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.gain': -6.0 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="gain"]');
        const handle = el.querySelector('.fader-handle');
        const readout = el.querySelector('.fader-value');
        handle.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown' }));
        handle._dragging = true;
        app.handleMessage({ type: 'error', source_type: 'ui.change', element_id: 'gain', message: 'no' });
        assert(readout.textContent === '-7.0 dB',
            `mid-drag the value stands, got ${readout.textContent}`);
        handle._dragging = false;
        app.handleMessage({ type: 'error', source_type: 'ui.change', element_id: 'gain', message: 'no' });
        assert(readout.textContent === '-6.0 dB',
            `and the refusal of the released value puts it back, got ${readout.textContent}`);
    },

    // A dropdown left showing an input the switcher was never told to take is
    // the same lie with a name instead of a number on it.
    q206_a_refused_selection_goes_back() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'src', type: 'select',
                options: [{ value: '1', label: 'Laptop' }, { value: '2', label: 'Room PC' }],
                bindings: { show: { value: { key: 'device.sw.route_1' } } },
            }],
            placements: { src: { x: 5, y: 5, w: 30, h: 10 } },
        });
        app.state = { 'device.sw.connected': true, 'device.sw.presence': 'online', 'device.sw.route_1': '1' };
        renderProject(app, proj);
        const select = app.root.querySelector('[data-element-id="src"] select');
        assert(select.value === '1', `starts on the routed source, got ${select.value}`);
        select.value = '2';
        app.handleMessage({ type: 'error', source_type: 'ui.change', element_id: 'src', message: 'no' });
        assert(select.value === '1', `refused: back to what is actually routed, got ${select.value}`);
    },

    // The one control where focus IS the gesture. Pulling characters out from
    // under a cursor mid-sentence is its own fault, so a text box being typed
    // into is left alone until the cursor leaves it.
    q206_a_text_box_being_typed_into_is_not_yanked() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'name', type: 'text_input',
                bindings: { show: { value: { key: 'device.dsp.preset_name' } } },
            }],
            placements: { name: { x: 5, y: 5, w: 30, h: 8 } },
        });
        app.state = { 'device.dsp.connected': true, 'device.dsp.presence': 'online', 'device.dsp.preset_name': 'Meeting' };
        renderProject(app, proj);
        const input = app.root.querySelector('[data-element-id="name"] input');
        input.focus();
        input.value = 'Lecture';
        app.handleMessage({ type: 'error', source_type: 'ui.change', element_id: 'name', message: 'no' });
        assert(input.value === 'Lecture', `typing is not interrupted, got ${input.value}`);
        input.blur();
        app.handleMessage({ type: 'error', source_type: 'ui.change', element_id: 'name', message: 'no' });
        assert(input.value === 'Meeting', `and once the cursor leaves, back it goes, got ${input.value}`);
    },

    // The must-not-regress half: a command that WORKED leaves the control
    // where the operator put it. Most devices echo their new value, but a
    // polled one can take seconds, and snapping back in the meantime would
    // undo the thing that makes the panel feel like hardware.
    q206_an_accepted_command_leaves_the_control_alone() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'gain', type: 'fader', min: -80, max: 0, unit: 'dB',
                bindings: { show: { value: { key: 'device.amp.gain' } } },
            }],
            placements: { gain: { x: 5, y: 5, w: 20, h: 60 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.gain': -6.0 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="gain"]');
        const readout = el.querySelector('.fader-value');
        el.querySelector('.fader-handle')
            .dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown' }));
        // Everything a working press produces: an ack that succeeded, and
        // unrelated state moving underneath.
        app.handleMessage({ type: 'command.ack', success: true });
        app.handleMessage({ type: 'state.update', changes: { 'var.other': 1 } });
        assert(readout.textContent === '-7.0 dB',
            `nothing reverts without a refusal, got ${readout.textContent}`);
    },

    // A step that never reached its device arrives on macro.step_error rather
    // than an error frame, and nothing on it names a control -- so the revert
    // has to ride the same claim that decides whether to draw the band at all.
    // A macro this panel did not start reaches neither.
    q206_a_failed_macro_step_puts_its_control_back() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'gain', type: 'fader', min: -80, max: 0, unit: 'dB',
                bindings: {
                    show: { value: { key: 'device.amp.gain' } },
                    do: { change: [{ action: 'macro', macro: 'set_level' }] },
                },
            }],
            placements: { gain: { x: 5, y: 5, w: 20, h: 60 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.gain': -6.0 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="gain"]');
        const readout = el.querySelector('.fader-value');
        el.querySelector('.fader-handle')
            .dispatchEvent(new window.KeyboardEvent('keydown', { key: 'ArrowDown' }));
        assert(readout.textContent === '-7.0 dB', 'moved');

        // Somebody else's macro: no claim, no band, and nothing moves here.
        app.handleMessage({
            type: 'macro.step_error', macro_id: 'someone_elses', message: 'nope',
        });
        assert(readout.textContent === '-7.0 dB',
            `another panel's macro failing is not this control's business, got ${readout.textContent}`);

        app.send({ type: 'ui.change', element_id: 'gain', value: -7.0 });
        app.handleMessage({
            type: 'macro.step_error', macro_id: 'set_level',
            message: 'amp: connection refused',
        });
        assert(readout.textContent === '-6.0 dB',
            `the failed step puts the control back, got ${readout.textContent}`);
    },

    // --- a toggle button says whether it is on -------------
    //
    // Toggle mode used to be a dispatch rule and never a display rule: the
    // photographed mute button was pixel-identical muted and unmuted while
    // muting the amplifier every time.

    q209_a_toggle_button_shows_whether_it_is_on() {
        const app = mkApp();
        const proj = project({
            elements: [toggleButton('mute', 'device.amp.channel.01.mute', true)],
            placements: { mute: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.channel.01.mute': false };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        const off = el.style.backgroundColor;
        assert(!el.classList.contains('toggle-on'), 'off: not lit');

        app.state['device.amp.channel.01.mute'] = true;
        app.evaluateAllBindings(['device.amp.channel.01.mute']);
        assert(el.classList.contains('toggle-on'), 'on: the button reads as on');
        assert(el.style.backgroundColor === 'rgb(33, 150, 243)',
            `on: lit in the accent, got ${el.style.backgroundColor}`);
        assert(el.style.backgroundColor !== off,
            'on and off must not draw the same pixels — that is the whole finding');

        app.state['device.amp.channel.01.mute'] = false;
        app.evaluateAllBindings(['device.amp.channel.01.mute']);
        assert(!el.classList.contains('toggle-on'), 'off again: not lit');
        assert(el.style.backgroundColor === off,
            `off again: back to its own look, got ${el.style.backgroundColor}`);

        // A button that names no colours of its own takes them from the
        // stylesheet, and only an empty inline value lets that through -- the
        // lit colours have to be dropped rather than written over.
        const app2 = mkApp();
        const bare = toggleButton('bare', 'var.on', true);
        delete bare.style;
        const proj2 = project({ elements: [bare], placements: { bare: { x: 5, y: 5, w: 20, h: 10 } } });
        app2.state = { 'var.on': true };
        renderProject(app2, proj2);
        const el2 = app2.root.querySelector('[data-element-id="bare"]');
        assert(el2.style.backgroundColor === 'rgb(33, 150, 243)',
            `on: lit, got ${el2.style.backgroundColor}`);
        app2.state['var.on'] = false;
        app2.evaluateAllBindings(['var.on']);
        assert(el2.style.backgroundColor === '',
            `off: the lit colour is dropped, not painted over, got "${el2.style.backgroundColor}"`);
        assert(el2.style.color === '',
            `off: and so is the text colour, got "${el2.style.color}"`);
    },

    // The press half is what already worked. It has never had a test, and it
    // shares a function with the new display half.
    q209_the_press_still_picks_its_half_from_the_same_state() {
        const app = mkApp();
        const sent = [];
        app.send = (m) => sent.push(m);
        const proj = project({
            elements: [toggleButton('mute', 'device.amp.mute', true)],
            placements: { mute: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.mute': false };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        el.dispatchEvent(new window.MouseEvent('mousedown', { cancelable: true }));
        assert(sent[0] && sent[0].type === 'ui.press',
            `off -> the on action, got ${JSON.stringify(sent[0])}`);
        app.state['device.amp.mute'] = true;
        app.evaluateAllBindings(['device.amp.mute']);
        sent.length = 0;
        el.dispatchEvent(new window.MouseEvent('mousedown', { cancelable: true }));
        assert(sent[0] && sent[0].type === 'ui.toggle_off',
            `on -> the off action, got ${JSON.stringify(sent[0])}`);
    },

    // An unreachable device's last reading is not drawn: the toggle's light
    // goes out. Its press reads the same thing the light shows, so a toggle
    // drawn off sends its on action, whatever the device said before it went.
    q209_a_toggle_on_an_unreachable_device_presses_the_way_it_is_drawn() {
        const app = mkApp();
        const sent = [];
        app.send = (m) => sent.push(m);
        const proj = project({
            elements: [toggleButton('mute', 'device.amp.mute', true)],
            placements: { mute: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'device.amp.presence': 'online', 'device.amp.mute': true };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        const press = () => {
            sent.length = 0;
            el.dispatchEvent(new window.MouseEvent('mousedown', { cancelable: true }));
            el.dispatchEvent(new window.MouseEvent('mouseup', { bubbles: true, cancelable: true }));
            return sent[0] && sent[0].type;
        };
        assert(press() === 'ui.toggle_off', 'online and on: the off action');

        app.state['device.amp.presence'] = 'offline';
        app.evaluateAllBindings(['device.amp.presence']);
        assert(!el.classList.contains('toggle-on'), 'offline: drawn off');
        const offline = press();
        assert(offline === 'ui.press', `offline: the press follows the light, got ${offline}`);

        app.state['device.amp.presence'] = 'online';
        app.evaluateAllBindings(['device.amp.presence']);
        assert(press() === 'ui.toggle_off', 'back online: its reading again');
    },

    // A device asleep on purpose keeps the reading of a control whose press
    // wakes it (`wake_devices`): its light shows the real reading, and its
    // press goes by that reading too.
    q209_a_toggle_that_wakes_its_device_presses_on_its_reading() {
        const app = mkApp();
        const sent = [];
        app.send = (m) => sent.push(m);
        const btn = toggleButton('power', 'device.amp.power', 'on', { wake_devices: ['amp'] });
        const proj = project({ elements: [btn], placements: { power: { x: 5, y: 5, w: 20, h: 10 } } });
        app.state = { 'device.amp.presence': 'asleep', 'device.amp.power': 'on' };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="power"]');
        assert(el.classList.contains('toggle-on'), 'asleep, woken by this press: its reading is drawn');
        el.dispatchEvent(new window.MouseEvent('mousedown', { cancelable: true }));
        assert(sent[0] && sent[0].type === 'ui.toggle_off',
            `and pressed on that reading, got ${JSON.stringify(sent[0])}`);
        el.dispatchEvent(new window.MouseEvent('mouseup', { bubbles: true, cancelable: true }));
    },

    // A toggle with its own appearance binding draws no toggle light, and
    // its press still reads its own key the way a light would: away is off.
    q209_a_toggle_with_its_own_look_presses_off_while_its_device_is_away() {
        const app = mkApp();
        const sent = [];
        app.send = (m) => sent.push(m);
        const btn = toggleButton('mute', 'device.amp.mute', true);
        btn.bindings.show = { look: {
            key: 'device.amp.mute', default_state: 'false',
            states: { true: { label: 'MUTED' }, false: { label: 'MUTE' } },
        } };
        const proj = project({ elements: [btn], placements: { mute: { x: 5, y: 5, w: 20, h: 10 } } });
        app.state = { 'device.amp.presence': 'offline', 'device.amp.mute': true };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        el.dispatchEvent(new window.MouseEvent('mousedown', { cancelable: true }));
        assert(sent[0] && sent[0].type === 'ui.press',
            `offline: the on action, got ${JSON.stringify(sent[0])}`);
        el.dispatchEvent(new window.MouseEvent('mouseup', { bubbles: true, cancelable: true }));
    },

    // The built-in accents run from #1976D2 to #00E676, so one text colour
    // cannot serve them: white on the bright green is unreadable.
    q209_the_lit_colour_follows_the_accent_and_stays_readable() {
        const cases = [
            ['#1976D2', 'rgb(255, 255, 255)', 'rgb(25, 118, 210)'],
            ['#00E676', 'rgb(17, 17, 17)', 'rgb(0, 230, 118)'],
            ['#FFA726', 'rgb(17, 17, 17)', 'rgb(255, 167, 38)'],
        ];
        for (const [accent, text, bg] of cases) {
            document.documentElement.style.setProperty('--panel-accent', accent);
            const app = mkApp();
            const proj = project({
                elements: [toggleButton('t', 'var.on', true)],
                placements: { t: { x: 5, y: 5, w: 20, h: 10 } },
            });
            app.state = { 'var.on': true };
            renderProject(app, proj);
            const el = app.root.querySelector('[data-element-id="t"]');
            assert(el.style.backgroundColor === bg,
                `${accent}: lit in the theme accent, got ${el.style.backgroundColor}`);
            assert(el.style.color === text,
                `${accent}: text that reads on it, got ${el.style.color}`);
        }
        document.documentElement.style.removeProperty('--panel-accent');

        // An element that names its own accent lights in that one.
        const app = mkApp();
        const own = toggleButton('t', 'var.on', true);
        own.style = { accent_color: '#D4AF37' };
        const proj = project({ elements: [own], placements: { t: { x: 5, y: 5, w: 20, h: 10 } } });
        app.state = { 'var.on': true };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="t"]');
        assert(el.style.backgroundColor === 'rgb(212, 175, 55)',
            `an element's own accent wins, got ${el.style.backgroundColor}`);
        assert(el.style.color === 'rgb(17, 17, 17)',
            `and is read for contrast too, got ${el.style.color}`);
    },

    // on_label / off_label are documented in the project format and in the UI
    // Builder guide as changing the button text per state. Nothing read them.
    q209_a_toggle_says_the_words_it_was_given() {
        const app = mkApp();
        const btn = toggleButton('mute', 'device.amp.mute', true);
        btn.label = 'Mute Ch 1';
        btn.bindings.do.press[0].on_label = 'MUTED';
        btn.bindings.do.press[0].off_label = 'MUTE';
        const proj = project({ elements: [btn], placements: { mute: { x: 5, y: 5, w: 20, h: 10 } } });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.mute': false };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        assert(el.textContent === 'MUTE', `off word, got "${el.textContent}"`);
        assert(el.getAttribute('aria-label') === 'MUTE', 'accessible name follows the off label');
        app.state['device.amp.mute'] = true;
        app.evaluateAllBindings(['device.amp.mute']);
        assert(el.textContent === 'MUTED', `on word, got "${el.textContent}"`);
        assert(el.getAttribute('aria-label') === 'MUTED', 'accessible name follows the on label');

        // Only one of the two named: the other state keeps the button's name.
        const app2 = mkApp();
        const half = toggleButton('p', 'var.power', true);
        half.label = 'Power';
        half.bindings.do.press[0].on_label = 'ON';
        const proj2 = project({ elements: [half], placements: { p: { x: 5, y: 5, w: 20, h: 10 } } });
        app2.state = { 'var.power': false };
        renderProject(app2, proj2);
        const el2 = app2.root.querySelector('[data-element-id="p"]');
        assert(el2.textContent === 'Power', `no off word, so its own, got "${el2.textContent}"`);
        app2.state['var.power'] = true;
        app2.evaluateAllBindings(['var.power']);
        assert(el2.textContent === 'ON', `on word, got "${el2.textContent}"`);
    },

    // A toggle naming no words is left holding whatever it is already showing,
    // rather than having its label rewritten on every state batch -- which
    // would fight a ui.<id>.label override and rebuild an icon layout for
    // nothing.
    q209_a_toggle_naming_no_words_is_left_alone() {
        const app = mkApp();
        const proj = project({
            elements: [toggleButton('mute', 'var.on', true)],
            placements: { mute: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'var.on': false };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        app.state['ui.mute.label'] = 'From a macro';
        app.evaluateAllBindings(['ui.mute.label']);
        assert(el.textContent === 'From a macro',
            `an override still owns the words, got "${el.textContent}"`);
        app.state['var.on'] = true;
        app.evaluateAllBindings(['var.on']);
        assert(el.textContent === 'From a macro',
            `and the toggle lighting up does not take them, got "${el.textContent}"`);
        assert(el.classList.contains('toggle-on'), 'while the look still tracks the state');
        assert(el.getAttribute('aria-label') === 'From a macro', 'accessible name follows the override');
        app.state['ui.mute.label'] = '';
        app.evaluateAllBindings(['ui.mute.label']);
        assert(el.textContent === '', 'an empty override clears the visible label');
        assert(el.getAttribute('aria-label') === 'mute', 'a blank button retains its configured name');
        delete app.state['ui.mute.label'];
        app.evaluateAllBindings(['ui.mute.label']);
        assert(el.getAttribute('aria-label') === el.textContent, 'clearing the override restores both names');
    },

    // The author's own appearance binding takes the whole job. Two bindings
    // writing one element's colour and label is how the two drift apart.
    q209_an_appearance_binding_takes_the_whole_job() {
        const app = mkApp();
        const btn = toggleButton('mute', 'device.amp.mute', true);
        btn.label = 'Mute';
        btn.bindings.show = { look: {
            key: 'device.amp.mute', default_state: 'false',
            states: { true: { label: 'MUTED', bg_color: '#2e7d32' },
                      false: { label: 'MUTE', bg_color: '#c62828' } },
        } };
        const proj = project({ elements: [btn], placements: { mute: { x: 5, y: 5, w: 20, h: 10 } } });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.mute': true };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        assert(app.bindings.every(b => b.type !== 'toggle_look'),
            'a button with a look binding registers no toggle look of its own');
        assert(el.style.backgroundColor === 'rgb(46, 125, 50)',
            `the author's colour, not the accent, got ${el.style.backgroundColor}`);
        assert(el.textContent === 'MUTED', `and the author's word, got "${el.textContent}"`);
        assert(el.getAttribute('aria-label') === 'MUTED', 'appearance labels are accessible too');
        assert(!el.classList.contains('toggle-on'),
            'and no lit ring underneath it');
    },

    // The offline rule, one control further on: an unreachable device's last known
    // state is not a state to draw, and "off" is a claim.
    q209_an_unreachable_device_is_not_a_toggle_that_is_off() {
        const app = mkApp();
        const btn = toggleButton('mute', 'device.amp.mute', true);
        btn.label = 'Mute Ch 1';
        btn.bindings.do.press[0].on_label = 'MUTED';
        btn.bindings.do.press[0].off_label = 'MUTE';
        const proj = project({ elements: [btn], placements: { mute: { x: 5, y: 5, w: 20, h: 10 } } });
        app.state = { 'device.amp.connected': true, 'device.amp.presence': 'online', 'device.amp.mute': true };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        assert(el.classList.contains('toggle-on') && el.textContent === 'MUTED', 'lit while connected');

        app.state['device.amp.connected'] = false; app.state['device.amp.presence'] = 'offline';
        app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
        assert(!el.classList.contains('toggle-on'), 'offline: not lit');
        assert(el.textContent === 'Mute Ch 1',
            `offline: its own name, not "MUTE" -- which would claim it is unmuted, got "${el.textContent}"`);
        assert(el.classList.contains('device-offline'), 'offline: and reads as unavailable');
        assert(el.getAttribute('aria-label') === 'Mute Ch 1', 'offline restores the configured accessible name');

        app.state['device.amp.connected'] = true; app.state['device.amp.presence'] = 'online';
        app.evaluateAllBindings(['device.amp.connected', 'device.amp.presence']);
        assert(el.classList.contains('toggle-on') && el.textContent === 'MUTED',
            'back when the device is back');
    },

    // A frameless or image button takes its fill from artwork, so the outline
    // in panel-elements.css is the whole indication there.
    q209_a_frameless_toggle_is_ringed_rather_than_filled() {
        const app = mkApp();
        const btn = toggleButton('mute', 'var.on', true);
        btn.frameless = true;
        const proj = project({ elements: [btn], placements: { mute: { x: 5, y: 5, w: 20, h: 10 } } });
        app.state = { 'var.on': true };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="mute"]');
        assert(el.classList.contains('toggle-on'), 'a frameless toggle still reads as on');
        assert(el.style.backgroundColor === 'transparent',
            `and keeps its frameless background, got ${el.style.backgroundColor}`);
        // jsdom does not expand the shorthand, so read it as written.
        const outline = window.getComputedStyle(el).getPropertyValue('outline');
        assert(/solid/.test(outline) && /accent/.test(outline),
            `the ring in the accent is what shows it, got outline "${outline}"`);
    },

    // Without a state key there is nothing to indicate, and the press falls
    // back to tap -- so no dead ring on a button that is not really a toggle.
    q209_a_toggle_with_no_state_key_indicates_nothing() {
        const app = mkApp();
        const btn = { id: 'b', type: 'button', label: 'Go', bindings: { do: { press: [
            { action: 'macro', macro: 'go', mode: 'toggle' },
        ] } } };
        const proj = project({ elements: [btn], placements: { b: { x: 5, y: 5, w: 20, h: 10 } } });
        app.state = {};
        renderProject(app, proj);
        assert(app.bindings.every(x => x.type !== 'toggle_look'),
            'no state key, nothing to indicate');
        assert(!app.root.querySelector('[data-element-id="b"]').classList.contains('toggle-on'),
            'and no ring');
    },

    // a macro is a fact about the room, so every panel sees every
    // run of it, and no frame says which run it belongs to. Clearing the claim
    // on the first ending run threw away the press somebody is standing there
    // waiting for.
    q139_a_run_that_ends_does_not_take_another_runs_claim() {
        const app = mkApp();
        app.ws = { readyState: 1, send() {} };
        clearFailureBand();

        // A schedule is already running "System On" when somebody walks up.
        app.handleMessage({ type: 'macro.started', macro_id: 'system_on', total_steps: 2 });
        // They press the button that runs it. Through send(), which is what
        // makes the macro this panel's to report on.
        app.send({ type: 'macro.execute', macro_id: 'system_on' });
        app.handleMessage({ type: 'macro.started', macro_id: 'system_on', total_steps: 2 });
        // The schedule's run finishes first -- it started earlier.
        app.handleMessage({ type: 'macro.completed', macro_id: 'system_on' });
        // And then theirs cannot reach the projector.
        app.handleMessage({
            type: 'macro.step_error', macro_id: 'system_on',
            message: 'Ceiling Projector is not connected.',
        });

        const band = document.getElementById('panel-failure-message');
        assert(band && band.classList.contains('visible')
            && band.textContent === 'Ceiling Projector is not connected.',
            `the press still reports its own failure, got "${band && band.textContent}"`);
    },

    // The other direction, and the reason the count is not simply "never
    // forget": once the run somebody started has ended, a later failure of the
    // same macro belongs to whoever started THAT one.
    q139_a_claim_is_given_back_when_the_run_it_started_ends() {
        const app = mkApp();
        app.ws = { readyState: 1, send() {} };
        clearFailureBand();

        app.send({ type: 'macro.execute', macro_id: 'system_on' });
        app.handleMessage({ type: 'macro.started', macro_id: 'system_on', total_steps: 2 });
        app.handleMessage({ type: 'macro.completed', macro_id: 'system_on' });

        // Somebody else's run, minutes later, fails.
        app.handleMessage({ type: 'macro.started', macro_id: 'system_on', total_steps: 2 });
        app.handleMessage({
            type: 'macro.step_error', macro_id: 'system_on',
            message: 'Ceiling Projector is not connected.',
        });

        assert(!document.getElementById('panel-failure-message'),
            'a room where nobody touched anything stays quiet');
    },

    // A press whose run never starts (refused, or dropped from its queue) is
    // let go after the longest a queued start may wait. The server says how
    // long that is on ui.definition; a claim made before it has said is kept.
    macro_claim_ages_out_at_the_wait_the_server_serves() {
        withFakeTime((advance) => {
            const app = mkApp();
            app.ws = { readyState: 1, send() {} };
            const fail = (message) => app.handleMessage({ type: 'macro.step_error', macro_id: 'system_on', message });
            const band = () => document.getElementById('panel-failure-message');

            clearFailureBand();
            app.send({ type: 'macro.execute', macro_id: 'system_on' });
            advance(10 * 60 * 1000);
            fail('Kept until the server says');
            assert(band() && band().textContent === 'Kept until the server says',
                `a claim made before any wait was served is kept, got "${band() && band().textContent}"`);

            app.handleMessage({ type: 'ui.definition', ui: { pages: [] }, macro_queue_max_wait_seconds: 2 });
            clearFailureBand();
            app.send({ type: 'macro.execute', macro_id: 'system_on' });
            advance(2000);
            fail('At the served wait');
            assert(band() && band().textContent === 'At the served wait',
                `still this panel's at the served wait, got "${band() && band().textContent}"`);

            clearFailureBand();
            app.send({ type: 'macro.execute', macro_id: 'system_on' });
            advance(2001);
            fail('Past the served wait');
            assert(!band(), 'past the served wait the press is let go');
            clearFailureBand();
        });
    },

    // A label bound to a macro's progress reads the running step. A Wait Until
    // sends more progress while it waits (waiting, then satisfied or timeout)
    // with no description and no step numbers, and so do a group command's
    // result and a condition's answer: the label read "Step 1 of 0" for as
    // long as the wait lasted, in the middle of starting the room.
    macro_progress_keeps_its_step_through_a_wait() {
        const app = mkApp();
        const label = {
            id: 'status', type: 'label', text: '',
            bindings: { show: { value: { source: 'macro_progress', macro: 'system_on', idle_text: 'Ready' } } },
        };
        renderProject(app, project({ elements: [label], placements: { status: { x: 5, y: 5, w: 40, h: 10 } } }));
        const el = app.bindings.find(b => b.type === 'macro_progress').element;
        assert(el.textContent === 'Ready', `idle, got "${el.textContent}"`);

        const waiting = 'Waiting for cameras to finish waking up...';
        app.handleMessage({ type: 'macro.started', macro_id: 'system_on', total_steps: 3 });
        app.handleMessage({
            type: 'macro.progress', macro_id: 'system_on', step_index: 1, total_steps: 3,
            step_path: [1], action: 'wait_until', description: waiting, status: 'running',
        });
        assert(el.textContent === waiting, `the step, got "${el.textContent}"`);
        for (const extra of [
            { action: 'wait_until', condition_key: 'device.cam1.power', status: 'waiting', timeout: 30 },
            { action: 'wait_until', condition_key: 'device.cam1.power', status: 'satisfied', waited_seconds: 9.8 },
            { action: 'wait_until', condition_key: 'device.cam1.power', status: 'timeout', waited_seconds: 30, on_timeout: 'continue' },
            { action: 'group.command', group: 'cameras', command: 'power_on', device_results: [], status: 'group_complete' },
            { action: 'conditional', condition_result: true, branch: 'then', status: 'evaluated' },
        ]) {
            app.handleMessage({ type: 'macro.progress', macro_id: 'system_on', ...extra });
            assert(el.textContent === waiting,
                `still the step after a ${extra.status} message, got "${el.textContent}"`);
        }

        // A step with no description of its own shows its number, and keeps
        // it through a wait the same way.
        app.handleMessage({
            type: 'macro.progress', macro_id: 'system_on', step_index: 2, total_steps: 3,
            step_path: [2], action: 'wait_until', description: '', status: 'running',
        });
        assert(el.textContent === 'Step 3 of 3', `the number, got "${el.textContent}"`);
        app.handleMessage({ type: 'macro.progress', macro_id: 'system_on', action: 'wait_until', status: 'waiting' });
        assert(el.textContent === 'Step 3 of 3', `still the number, got "${el.textContent}"`);

        app.handleMessage({ type: 'macro.completed', macro_id: 'system_on' });
        assert(el.textContent === 'Ready', `idle again, got "${el.textContent}"`);
    },

    // A run whose steps are not known (a started frame without a count, a
    // progress frame before any step) never reads "of 0": it keeps the idle text.
    macro_progress_never_counts_to_zero() {
        const app = mkApp();
        const label = {
            id: 'status', type: 'label', text: '',
            bindings: { show: { value: { source: 'macro_progress', macro: 'system_on', idle_text: 'Ready' } } },
        };
        renderProject(app, project({ elements: [label], placements: { status: { x: 5, y: 5, w: 40, h: 10 } } }));
        const el = app.bindings.find(b => b.type === 'macro_progress').element;
        app.handleMessage({ type: 'macro.started', macro_id: 'system_on' });
        app.handleMessage({ type: 'macro.progress', macro_id: 'system_on', action: 'wait_until', status: 'waiting' });
        assert(el.textContent === 'Ready', `no count to show, got "${el.textContent}"`);
        app.handleMessage({ type: 'macro.completed', macro_id: 'system_on' });
    },

    // A macro's id is whatever its author called it. Kept in plain objects, a
    // macro named `__proto__` wrote its progress onto every object in the
    // panel, and one named `constructor` read as running before it ever ran.
    a_macro_named_like_an_object_built_in_is_an_ordinary_macro() {
        const proto = window.Object.prototype;
        const touched = ['running', 'description', 'step_index', 'total_steps'];
        try {
            const app = mkApp();
            app.ws = { readyState: 1, send() {} };
            // A panel that connects mid-run hears progress before any start.
            app.handleMessage({
                type: 'macro.progress', macro_id: '__proto__', step_index: 0, total_steps: 2,
                description: 'Warming up',
            });
            app.handleMessage({ type: 'macro.started', macro_id: '__proto__', total_steps: 2 });
            app.handleMessage({
                type: 'macro.progress', macro_id: '__proto__', step_index: 1, total_steps: 2,
                description: 'Lowering the screen',
            });
            for (const name of touched) {
                assert(!Object.prototype.hasOwnProperty.call(proto, name),
                    `a macro called __proto__ left "${name}" on every object`);
            }
            app.handleMessage({ type: 'macro.completed', macro_id: '__proto__' });

            const proj = project({
                elements: [{
                    id: 'btn_ctor', type: 'button', label: 'Start',
                    bindings: { do: { press: [{ action: 'macro', macro: 'constructor' }] } },
                }],
                placements: { btn_ctor: { x: 5, y: 5, w: 20, h: 10 } },
            });
            renderProject(app, proj);
            const btn = app.elementMap['btn_ctor'].el;
            app.macroRuns.showBusy('constructor');
            assert(!btn.classList.contains('macro-busy'), 'a macro called constructor is idle until it runs');
            app.handleMessage({ type: 'macro.started', macro_id: 'constructor', total_steps: 1 });
            assert(btn.classList.contains('macro-busy'), 'and busy while it runs');
            app.handleMessage({ type: 'macro.completed', macro_id: 'constructor' });
            assert(!btn.classList.contains('macro-busy'), 'and idle again once it ends');
        } finally {
            for (const name of touched) delete proto[name];
        }
    },

    // The panel only ever talks to a Programmer on its own origin. Any page can
    // frame /panel with ?preview=1; a '*' target handed that page the editor
    // messages too.
    embedded_panel_posts_only_to_its_own_origin() {
        const previousUrl = window.location.href;
        const ownParent = Object.getOwnPropertyDescriptor(window, 'parent');
        const posted = [];
        Object.defineProperty(window, 'parent', {
            value: { postMessage: (msg, target) => posted.push({ msg, target }) },
            configurable: true,
        });
        window.history.replaceState({}, '', '/panel/?preview=1');
        try {
            const app = mkApp();
            assert(app.embedded, 'a Programmer preview is embedded');
            app._postToParent({ type: 'openavc:element-error', elementId: 'x', message: 'Broken' });
            assert(posted.length === 1, `one message to the parent, got ${posted.length}`);
            assert(posted[0].target === window.location.origin,
                `addressed to "${window.location.origin}", got "${posted[0].target}"`);
        } finally {
            window.history.replaceState({}, '', previousUrl);
            if (ownParent) Object.defineProperty(window, 'parent', ownParent);
            else delete window.parent;
        }
    },

    // Rich text is written into innerHTML, from a label's text or a state
    // value. Markup in it is escaped before the bold and italic tags go in,
    // so the only elements it can make are those two.
    rich_text_escapes_markup_before_adding_its_own() {
        const app = mkApp();
        const host = document.createElement('div');
        host.innerHTML = panelModule('label.js').richText(
            '<img src=x onerror="alert(1)"> <script>bad()</script> **loud** and *soft* &amp;');
        assert(!host.querySelector('img, script'), `no element from the text, got ${host.innerHTML}`);
        const tags = [...host.querySelectorAll('*')].map(n => n.tagName).join(',');
        assert(tags === 'STRONG,EM', `only the formatting tags, got ${tags}`);
        assert(host.textContent.startsWith('<img src=x onerror="alert(1)"> <script>bad()</script> '),
            `the markup shows as text, got ${host.textContent}`);
        assert(host.textContent.endsWith('loud and soft &amp;'),
            `an entity in the text is shown as typed, got ${host.textContent}`);
    },

    // The other direction. Any page can frame /panel with ?preview=1 and is
    // then the panel's parent, so the source check alone let it hand the
    // panel a definition to draw.
    editor_messages_from_another_origin_are_ignored() {
        const app = mkApp();
        app._setupEditModeListener();
        const ui = project({ elements: [] }).ui;
        const post = (origin) => window.dispatchEvent(new window.MessageEvent('message', {
            data: { type: 'openavc:editor-project', project: { ui }, pageId: 'main' },
            origin,
            source: window.parent,
        }));
        post('https://somewhere.example');
        assert(!app.uiDef, 'a page on another origin cannot hand the panel a definition');
        post(window.location.origin);
        assert(app.uiDef === ui, "the Programmer on the panel's own origin still can");
    },

    // A list's key pattern is a glob: `*` is the only wildcard. Anything else
    // in it was handed to the regex engine as-is, so a bracket threw and broke
    // the list, and parentheses became a capture that took the item's value.
    list_key_pattern_is_literal_apart_from_the_star() {
        const app = mkApp();
        const rendered = [];
        const list = (pattern) => ({
            binding: { key_pattern: pattern },
            _list: { renderItems: (items) => rendered.push(items), staticItems: [{ label: 'None', value: '' }] },
        });
        app.state = {
            'var.zone(a).one': 'First',
            'var.zonea.two': 'Second',
            'var.room[1].three': 'Third',
            'var.lot.1': null,
            'var.lot.2': 0,
        };

        app.evaluateListItems(list('var.lot.*'));
        const [unnamed, zero] = rendered.pop();
        assert(unnamed.label === '' && unnamed.value === '1' && zero.label === '0',
            `a key with nothing in it has no words, so its row says its value, got ${JSON.stringify(unnamed)}`);

        app.evaluateListItems(list('var.zone(a).*'));
        let items = rendered.pop();
        assert(items.length === 1 && items[0].label === 'First' && items[0].value === 'one',
            `parentheses match themselves, got ${JSON.stringify(items)}`);

        app.evaluateListItems(list('var.room[1].*'));
        items = rendered.pop();
        assert(items.length === 1 && items[0].label === 'Third' && items[0].value === 'three',
            `a bracket matches itself, got ${JSON.stringify(items)}`);

        app.evaluateListItems(list('var.hall[*'));
        items = rendered.pop();
        assert(items.length === 1 && items[0].label === 'None',
            `an unmatched bracket falls back to the list's own items, got ${JSON.stringify(items)}`);
    },

    // The same count, one surface over: a button lit while its macro runs went
    // dark on the first ending run even though another was still going.
    q139_a_button_stays_busy_while_a_second_run_is_still_going() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'btn_on', type: 'button', label: 'System On',
                bindings: { do: { press: [{ action: 'macro', macro: 'system_on' }] } },
            }],
            placements: { btn_on: { x: 5, y: 5, w: 20, h: 10 } },
        });
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="btn_on"]');

        app.handleMessage({ type: 'macro.started', macro_id: 'system_on', total_steps: 2 });
        app.handleMessage({ type: 'macro.started', macro_id: 'system_on', total_steps: 2 });
        assert(el.classList.contains('macro-busy'), 'two runs, the button is busy');

        app.handleMessage({ type: 'macro.completed', macro_id: 'system_on' });
        assert(el.classList.contains('macro-busy'),
            'one has ended and the other has not, so it is still busy');

        app.handleMessage({ type: 'macro.completed', macro_id: 'system_on' });
        assert(!el.classList.contains('macro-busy'), 'both ended, and it goes dark');
    },

    // neither of a matrix's two odd frames names an element: a
    // preset sends macro.execute and a lock sends state.set. The failure band
    // would then place itself against whatever was touched before, and cover
    // the control somebody still has a finger on.
    q139_a_matrix_preset_and_lock_name_the_control_they_came_from() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        const proj = project({
            elements: [{
                id: 'mx', type: 'matrix', matrix_style: 'list',
                matrix_config: {
                    show_lock: true,
                    sources: [{ value: 1, label: 'Laptop' }],
                    destinations: [{
                        value: 1, label: 'Left', route_key: 'device.sw.route_1',
                        lock_key: 'var.left_lock',
                    }],
                    presets: [{ name: 'Presentation', macro: 'presentation' }],
                },
            }],
            placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
        });
        app.state = { 'device.sw.connected': true, 'device.sw.presence': 'online', 'device.sw.route_1': 1 };
        renderProject(app, proj);

        app._lastTouchedElementId = 'btn_somewhere_else';
        app.root.querySelector('.matrix-preset-btn')
            .dispatchEvent(new window.MouseEvent('click', { cancelable: true }));
        assert(app.ws.sent.some(m => m.type === 'macro.execute' && m.macro_id === 'presentation'),
            'the preset ran its macro');
        assert(app._lastTouchedElementId === 'mx',
            `the preset names the matrix, got "${app._lastTouchedElementId}"`);

        app._lastTouchedElementId = 'btn_somewhere_else';
        app.root.querySelector('.matrix-lock-btn')
            .dispatchEvent(new window.MouseEvent('click', { cancelable: true }));
        assert(app.ws.sent.some(m => m.type === 'state.set' && m.key === 'var.left_lock'),
            'the lock wrote its variable');
        assert(app._lastTouchedElementId === 'mx',
            `the lock names the matrix, got "${app._lastTouchedElementId}"`);
    },

    // A crosspoint gesture listens outside the element, at the document and
    // the window, so a page redraw has to end it: a finger lifted after the
    // redraw must not route a cell that is no longer on the page.
    matrix_a_redraw_ends_a_crosspoint_gesture_without_routing() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        renderProject(app, project({
            elements: [{
                id: 'mx', type: 'matrix',
                matrix_config: {
                    sources: [{ value: 1, label: 'Laptop' }],
                    destinations: [{ value: 1, label: 'Left', route_key: 'device.sw.route_1' }],
                },
            }],
            placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
        }));
        const press = (type) => new window.MouseEvent(type, { bubbles: true, clientX: 5, clientY: 5 });
        const routes = () => app.ws.sent.filter(m => m.type === 'ui.route').length;

        app.root.querySelector('.matrix-cell').dispatchEvent(press('pointerdown'));
        document.dispatchEvent(press('pointerup'));
        assert(routes() === 1, `a tap routes once, got ${routes()}`);

        app.root.querySelector('.matrix-cell').dispatchEvent(press('pointerdown'));
        app.renderCurrentPage();
        document.dispatchEvent(press('pointerup'));
        assert(routes() === 1, `a gesture the redraw ended still routed (${routes()} routes)`);
    },

    // Two fingers down on the crosspoints, lifted in either order: one route
    // goes out, the first finger's, when the first finger lifts. A matrix is
    // routed one crosspoint at a time, so a second press while the first is
    // held is ignored, and its lift ends nothing.
    matrix_two_fingers_on_the_crosspoints_send_one_route() {
        for (const firstLiftsFirst of [true, false]) {
            const order = firstLiftsFirst ? 'the first finger lifted first' : 'the second finger lifted first';
            const { app, cell, routes } = twoByTwoMatrix();
            const first = pointer({ pointerId: 2 }), second = pointer({ pointerId: 3, primary: false });
            first(cell(1, 11), 'pointerdown', 5, 5);
            second(cell(2, 12), 'pointerdown', 5, 5);
            if (!firstLiftsFirst) {
                second(document, 'pointerup', 5, 5);
                assert(routes().length === 0, `${order}: its lift sent ${JSON.stringify(routes())}`);
            }
            first(document, 'pointerup', 5, 5);
            if (firstLiftsFirst) second(document, 'pointerup', 5, 5);
            assert(JSON.stringify(routes()) === JSON.stringify(
                [{ type: 'ui.route', element_id: 'mx', input: 1, output: 11 }]),
                `${order}: two fingers sent ${JSON.stringify(routes())}`);
            // The matrix takes the next press, once.
            second(cell(2, 12), 'pointerdown', 5, 5); second(document, 'pointerup', 5, 5);
            assert(routes().length === 2 && routes()[1].input === 2 && routes()[1].output === 12,
                `${order}: the next press after both lifted sent ${JSON.stringify(routes().slice(1))}`);
            app.ws.sent.length = 0;
        }
    },

    // A tile wall follows the arrangement being drawn: on a portrait page its
    // eight tiles are two across and four down, on a landscape one four across.
    matrix_a_tile_wall_takes_the_shape_of_the_page_it_is_drawn_on() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'mx', type: 'matrix', matrix_style: 'tiles',
                matrix_config: {
                    sources: [{ value: 1, label: 'Laptop' }],
                    destinations: Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `D${i + 1}` })),
                },
            }],
            placements: { mx: { x: 0, y: 0, w: 100, h: 100 } },
            extraLayouts: [{
                id: 'portrait', orientation: 'portrait', inherits: 'landscape',
                placements: { mx: { x: 0, y: 0, w: 100, h: 100 } }, hidden: [],
            }],
        });
        const shape = () => {
            const wall = app.root.querySelector('.matrix-tiles');
            return [wall.style.gridTemplateColumns.split(',')[0], wall.style.gridTemplateRows.split(',')[0]];
        };
        try {
            setViewport(1280, 800);
            renderProject(app, proj);
            assert(JSON.stringify(shape()) === '["repeat(4","repeat(2"]', `landscape wall drew ${shape()}`);
            setViewport(800, 1280);
            app.renderCurrentPage();
            assert(JSON.stringify(shape()) === '["repeat(2","repeat(4"]', `portrait wall drew ${shape()}`);
        } finally {
            setViewport(1280, 800);
        }
    },

    // A bar bound to a macro and the button that runs it say the same thing
    // while the panel cannot hear the run: nobody would tell it the end.
    a_dropped_connection_reads_no_macro_running() {
        const app = mkApp();
        renderProject(app, project({ elements: [{ id: 'go', type: 'button', label: 'On',
            bindings: { do: { press: [{ action: 'macro', macro: 'system_on' }] } } }], placements: { go: { x: 0, y: 0, w: 20, h: 20 } } }));
        const keys = () => ['running', 'progress', 'step'].map((name) => app.state[`system.macro.system_on.${name}`]);
        app.handleMessage({ type: 'macro.started', macro_id: 'system_on', total_steps: 2 });
        app.handleMessage({ type: 'state.update', changes: {
            'system.macro.system_on.running': true, 'system.macro.system_on.progress': 50, 'system.macro.system_on.step': 'Warming up' } });
        app.macroRuns.forgetRuns();
        assert(!app.root.querySelector('.macro-busy'), 'the button is not busy');
        assert(JSON.stringify(keys()) === '[false,0,""]', `and the keys agree, not ${JSON.stringify(keys())}`);
    },

    // A macro's progress sends nothing more once it is back at 0: the peak has
    // to fall by itself.
    a_held_peak_falls_without_another_reading() {
        withFakeTime((advance) => {
            const app = mkApp();
            renderProject(app, project({ elements: [{ id: 'lm', type: 'level_meter', min: 0, max: 100,
                bindings: { show: { value: { key: 'system.macro.m.progress' } } } }], placements: { lm: { x: 0, y: 0, w: 50, h: 20 } } }));
            const reads = (value) => app.handleMessage({ type: 'state.update', changes: { 'system.macro.m.progress': value } });
            const segments = () => [...app.root.querySelectorAll('.meter-segment')];
            const peak = () => segments().findIndex((node) => node.classList.contains('peak'));
            reads(100);
            advance(1000);
            reads(0);
            assert(peak() === segments().length - 1, `held for its time, not ${peak()}`);
            advance(1000);
            assert(peak() < 1, `and let go of, not left at ${peak()}`);
        });
    },

    // The color zones are in dB: on a meter from 0 to 100, both under its
    // range, they drew every segment red.
    a_level_meter_whose_zones_are_all_under_its_range_is_one_color() {
        const app = mkApp();
        const zones = (def) => {
            renderProject(app, project({ elements: [{ id: 'lm', type: 'level_meter', ...def }], placements: { lm: { x: 0, y: 0, w: 50, h: 20 } } }));
            return [...new Set([...app.root.querySelectorAll('.meter-segment')].map((node) => node.dataset.zone))].join();
        };
        assert(zones({ min: 0, max: 100 }) === 'green', 'a progress bar');
        assert(zones({}) === 'green,yellow,red', 'an audio level');
        assert(zones({ min: 0, max: 100, style: { green_to: 60, yellow_to: 80 } }) === 'green,yellow,red', 'zones of its own');
    },

    // A dialog opened while the connection is lost takes touches as the page
    // under it does: none under the cover, and the project's own way without it.
    an_overlay_opened_while_disconnected_takes_touches_only_without_the_cover() {
        const touches = (settings) => {
            const app = mkApp();
            const proj = project({ elements: [] });
            proj.ui.pages.push({ ...proj.ui.pages[0], id: 'help', name: 'Help', page_type: 'overlay', overlay: {} });
            proj.ui.settings = settings;
            renderProject(app, proj);
            app.setConnectionStatus(false);
            app.navigateToPage('help');
            const overlay = document.querySelector('.panel-overlay');
            assert(overlay, 'the dialog opened');
            const taken = overlay.style.pointerEvents !== 'none';
            overlay.remove();
            document.getElementById('offline-overlay')?.classList.remove('visible');
            return taken;
        };
        assert(touches({}) === false, 'none under the cover');
        assert(touches({ auto_offline_cover: false }) === true, 'taken when the project shows it its own way');
    },

    // A tile's source chooser lives on document.body, outside the element, so
    // a page redraw has to take it down: it would otherwise route a tile that
    // is no longer on the page.
    matrix_a_redraw_takes_down_an_open_chooser() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        renderProject(app, project({
            elements: [{
                id: 'mx', type: 'matrix', matrix_style: 'tiles',
                matrix_config: {
                    sources: [{ value: 1, label: 'Laptop' }],
                    destinations: [{ value: 1, label: 'Left', route_key: 'device.sw.route_1' }],
                },
            }],
            placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
        }));
        app.root.querySelector('.matrix-tile')
            .dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }));
        assert(document.querySelectorAll('.matrix-chooser').length === 1, 'the tile opened its chooser');
        app.renderCurrentPage();
        assert(document.querySelectorAll('.matrix-chooser').length === 0, 'a redraw left the chooser open');
    },

    // The chooser is outside the matrix's own node, so what is off for the
    // matrix is written on it too: the stylesheet reads it there.
    matrix_a_chooser_has_the_touch_effects_its_matrix_has() {
        const app = mkApp();
        const offOn = (automatic) => {
            renderProject(app, project({
                elements: [{
                    id: 'mx', type: 'matrix', matrix_style: 'tiles', automatic,
                    matrix_config: {
                        sources: [{ value: 1, label: 'Laptop' }],
                        destinations: [{ value: 1, label: 'Left', route_key: 'device.sw.route_1' }],
                    },
                }],
                placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
            }));
            app.root.querySelector('.matrix-tile')
                .dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }));
            return document.querySelector('.matrix-chooser').getAttribute('data-auto-off');
        };
        assert(offOn({ touch_effects: false }) === 'touch-effects', 'off on the matrix is off on its chooser');
        assert(offOn(undefined) === null, 'and nothing is written on one that changes nothing');
    },

    // A lock is watched by its own key, so a lock variable that changes on
    // its own -- another panel pressed it -- redraws the lock here.
    matrix_a_lock_variable_alone_redraws_the_lock() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(m) { this.sent.push(JSON.parse(m)); } };
        app.state = { 'device.sw.route_1': 1 };
        renderProject(app, project({
            elements: [{
                id: 'mx', type: 'matrix', matrix_style: 'list',
                matrix_config: {
                    show_lock: true,
                    sources: [{ value: 1, label: 'Laptop' }],
                    destinations: [{
                        value: 1, label: 'Left', route_key: 'device.sw.route_1',
                        lock_key: 'var.left_lock',
                    }],
                },
            }],
            placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
        }));
        const lock = app.root.querySelector('.matrix-lock-btn');
        assert(!lock.classList.contains('locked'), 'the lock starts open');
        app.state['var.left_lock'] = true;
        app.evaluateAllBindings(['var.left_lock']);
        assert(lock.classList.contains('locked'), 'the lock did not follow its variable');
        assert(app.root.querySelector('.matrix-list-select').disabled, 'a locked row keeps its dropdown');
    },

    // The Programmer session bridge: the token the IDE keeps in sessionStorage
    // rides on every /api call as a Bearer header and on the socket as the
    // auth.bearer subprotocol, the two channels the IDE itself uses. This is
    // what keeps the Builder's Preview working on an instance with a password,
    // now that the panel gate refuses a socket with no credential and no cookie.
    async bridge_sends_the_programmer_session_as_a_bearer_token() {
        window.sessionStorage.setItem('openavc.programmer.session', 'tok-abc_123');
        window.__fetchCalls.length = 0;
        try {
            await patchedFetch('/api/status');
            const call = window.__fetchCalls[0];
            assert(call, 'the patched fetch reached the underlying one');
            const header = call.init && call.init.headers
                && call.init.headers.get('Authorization');
            assert(header === 'Bearer tok-abc_123',
                `expected the token as a Bearer header, got "${header}"`);
            assert(window.__openavcGetAuthSubprotocol() === 'auth.bearer.tok-abc_123',
                'the socket offers the same token as its subprotocol');
        } finally {
            window.sessionStorage.removeItem('openavc.programmer.session');
        }
    },

    // Guards the guard: no session must still mean no header, or the one above
    // would pass against a build that always attached one. The key the IDE
    // stopped writing, a JSON blob holding the password, is not read either.
    async bridge_attaches_nothing_without_a_session() {
        window.sessionStorage.removeItem('openavc.programmer.session');
        window.sessionStorage.setItem(
            'openavc.programmer.auth', JSON.stringify({ user: 'admin', pass: 'secret' }),
        );
        window.__fetchCalls.length = 0;
        try {
            await patchedFetch('/api/status');
            const call = window.__fetchCalls[0];
            assert(call, 'the request still went through');
            assert(!(call.init && call.init.headers && call.init.headers.get('Authorization')),
                'no session, no Authorization header');
            assert(window.__openavcGetAuthSubprotocol() === null, 'no session, no subprotocol');
        } finally {
            window.sessionStorage.removeItem('openavc.programmer.auth');
        }
    },

    // The bridge pinned whole: every way a request can be asked for (a path,
    // a URL, a Request, something else), every form its headers can take, the
    // addresses that do and do not count as the API, and the session there,
    // absent, empty or unreadable; what reached the real fetch, what the
    // caller's own objects were left as, and the socket's subprotocol.
    // Compared with panel_session_pins.json, recorded from the code before it
    // moved.
    async session_bridge_carries_the_sign_in_as_today() {
        const got = {};
        const KEY = 'openavc.programmer.session';
        const storage = window.Storage.prototype;
        const realGetItem = storage.getItem;
        const sessions = {
            token: () => window.sessionStorage.setItem(KEY, 'tok-abc_123'),
            none: () => window.sessionStorage.removeItem(KEY),
            empty: () => window.sessionStorage.setItem(KEY, ''),
            unreadable: () => {
                window.sessionStorage.setItem(KEY, 'tok-abc_123');
                storage.getItem = function () { throw new Error('storage refused'); };
            },
        };
        const request = (url, headers) => Object.assign(new window.Request(), {
            url, headers: new window.Headers(headers),
        });
        const headersOf = (h) => (h instanceof window.Headers ? ['Headers', [...h.entries()]] : ['raw', JSON.stringify(h)]);
        const snapshot = (v) => {
            if (v === undefined) return 'undefined';
            if (v === null || typeof v !== 'object') return JSON.stringify(v);
            if (v instanceof window.Headers) return headersOf(v);
            const out = {};
            for (const k of Object.keys(v)) out[k] = snapshot(v[k]);
            return out;
        };
        const cases = () => [
            ['path', '/api/status'],
            ['bare_path', 'api/status'],
            ['tunnel', '/tunnel/abc/api/x'],
            ['api_end', '/api'],
            ['api_query', '/api?x=1'],
            ['apis', '/apis/x'],
            ['myapi', '/myapi/x'],
            ['panel', '/panel/index.html'],
            ['other_host', 'http://other.host/api/x'],
            ['query_names_api', '/panel/x?next=/api/'],
            ['fragment_names_api', '/panel#/api/x'],
            ['host_named_api', 'http://api/x'],
            ['url_api', new window.URL('http://localhost:8080/api/status')],
            ['url_panel', new window.URL('http://localhost:8080/panel/')],
            ['request', request('/api/x', { 'X-A': '1' })],
            ['request_own_auth', request('/api/x', { Authorization: 'Bearer other', 'X-A': '1' })],
            ['request_null_headers', request('/api/x', { 'X-A': '1' }), { headers: null }],
            ['request_empty_headers', request('/api/x', { 'X-A': '1' }), { headers: {} }],
            ['request_panel', request('/panel/x', { 'X-A': '1' })],
            ['lower_auth', '/api/x', { headers: { authorization: 'Basic x' } }],
            ['array_headers', '/api/x', { headers: [['X-B', '2']] }],
            ['headers_object', '/api/x', { headers: new window.Headers({ 'X-C': '3' }) }],
            ['other_fields', '/api/x', { method: 'POST', body: 'b', cache: 'no-store' }],
            ['fields_after_headers', '/api/x', { headers: { 'X-D': '4' }, method: 'PUT' }],
            ['empty_init', '/api/x', {}],
            ['headers_empty_string', '/api/x', { headers: '' }],
            ['headers_zero', '/api/x', { headers: 0 }],
            ['headers_false', '/api/x', { headers: false }],
            ['null_init', '/api/x', null],
            ['null_input', null],
            ['undefined_input', undefined],
            ['plain_object', {}],
            ['url_object_not_request', { url: '/api/x', headers: new window.Headers({ 'X-E': '5' }) }],
            ['number', 42],
        ];
        try {
            for (const [state, enter] of Object.entries(sessions)) {
                enter();
                const row = { subprotocol: window.__openavcGetAuthSubprotocol() };
                for (const [name, input, ...rest] of cases()) {
                    const init = rest[0];
                    const before = snapshot(init);
                    const inputBefore = snapshot(input);
                    window.__fetchCalls.length = 0;
                    const r = {};
                    let pending;
                    let answered;
                    try { pending = rest.length ? patchedFetch(input, init) : patchedFetch(input); }
                    catch (e) { r.threw = String(e && e.message); }
                    if (pending) {
                        r.promise = pending instanceof window.Promise || pending instanceof Promise;
                        try { answered = await pending; } catch (e) { r.rejected = String(e && e.message); }
                    }
                    r.calls = window.__fetchCalls.length;
                    const call = window.__fetchCalls[0];
                    if (call) {
                        // What the caller got back is what the real fetch answered.
                        r.sameResponse = answered === call.response;
                        r.input = call.input === input ? 'same' : snapshot(call.input);
                        if (call.init === init && init !== undefined) r.init = 'same';
                        else r.init = snapshot(call.init);
                        if (init && call.init && init.headers !== undefined) {
                            r.headersSame = call.init.headers === init.headers;
                        }
                    }
                    r.callerInitKept = JSON.stringify(snapshot(init)) === JSON.stringify(before);
                    r.callerInputKept = JSON.stringify(snapshot(input)) === JSON.stringify(inputBefore);
                    row[name] = r;
                }
                // The socket: the subprotocol rides as the only one offered, or
                // the socket is opened with no protocol argument at all.
                const realWS = window.WebSocket;
                const opened = [];
                window.WebSocket = class { constructor(...a) { opened.push(a.length === 1 ? [a.length] : [a.length, a[1]]); this.readyState = 0; } close() {} send() {} };
                try { mkApp().connect(); } finally { window.WebSocket = realWS; }
                row.socket = opened;
                got[state] = row;
                storage.getItem = realGetItem;
            }
            got.installed = {
                global: typeof window.__openavcGetAuthSubprotocol,
                patched: patchedFetch !== window.__harnessFetch,
            };
        } finally {
            storage.getItem = realGetItem;
            window.sessionStorage.removeItem(KEY);
            window.__fetchCalls.length = 0;
        }
        comparePins('session', got, SESSION_PINS.session);
    },

    // --- Panel access: the check-in comes first, and a refusal waits --------

    // Even on an instance that admits anyone, the check-in is the first
    // request the page makes: then the plugin list, then the socket.
    // The check-in names the zone this screen's browser runs in: from the
    // system's own screen, the server sets its clock by it.
    async access_the_check_in_names_the_screens_time_zone() {
        clearAccessOverlay();
        const rig = accessRig([{ access: 'open' }]);
        try {
            const app = mkApp();
            app.start();
            await rig.settle();
            const first = rig.calls.find((c) => c.url && c.url.includes('/api/panel/access'));
            const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
            assert(first, 'the check-in was made');
            assert(first.url.endsWith(`/api/panel/access?time_zone=${encodeURIComponent(zone)}`),
                `the check-in names ${zone}, got ${first.url}`);
        } finally {
            rig.restore();
            clearAccessOverlay();
        }
    },

    async access_the_check_in_comes_before_everything_else() {
        clearAccessOverlay();
        const rig = accessRig([{ access: 'open' }]);
        try {
            const app = mkApp();
            app.start();
            await rig.settle();
            const order = rig.calls.map((c) => (c.ws ? 'ws' : c.url));
            assert(order[0] && order[0].split('?')[0].endsWith('/api/panel/access'),
                `the check-in is first, got ${JSON.stringify(order)}`);
            assert(order[1] && order[1].endsWith('/api/plugins/extensions'),
                `the plugin list is second, got ${JSON.stringify(order)}`);
            assert(order[2] === 'ws', `the socket opens last, got ${JSON.stringify(order)}`);
            assert(!document.getElementById('panel-access-overlay'),
                'an instance open to anyone shows no waiting screen');
        } finally {
            rig.restore();
        }
    },

    // A device that is not approved sees the sentence, the space and the code,
    // and nothing else happens: no plugin list, no socket. The poll that
    // answers "approved" lets it in without a reload.
    async access_a_waiting_device_sees_its_code_and_is_let_in_on_approval() {
        clearAccessOverlay();
        const rig = accessRig([PENDING_ANSWER]);
        try {
            const app = mkApp();
            app.start();
            await rig.settle();
            const overlay = document.getElementById('panel-access-overlay');
            assert(overlay, 'the waiting screen is up');
            assert(overlay.querySelector('.panel-access-title').textContent === 'Waiting for approval',
                'the title');
            const text = overlay.querySelector('.panel-access-message').textContent;
            assert(text === 'This panel needs approval before it can control Executive Boardroom. '
                + 'Ask your AV administrator to approve code 482-915.',
            `the sentence, got "${text}"`);
            assert(overlay.querySelector('.panel-access-code').textContent === '482-915',
                'the code stands on its own');
            assert(!rig.calls.some((c) => c.ws), 'no socket is opened while waiting');
            assert(!rig.calls.some((c) => c.url && c.url.includes('/api/plugins/extensions')),
                'nothing else is fetched while waiting');
            assert(document.getElementById('loading-state').style.display === 'none',
                'the loading text is hidden');
            assert(document.getElementById('connection-status').classList.contains('hidden'),
                'the connection pill is hidden');
            assert(!document.getElementById('offline-overlay').classList.contains('visible'),
                'the offline overlay is not shown');
            const link = overlay.querySelector('.panel-access-claim-link');
            assert(link && !link.hidden && link.textContent === 'Approve with the admin password',
                'the password route is offered');

            // The programmer approves it. The next poll says so and the page
            // goes on exactly as an open one does.
            rig.answers = [APPROVED_ANSWER];
            app.access.wake();
            await rig.settle();
            assert(!document.getElementById('panel-access-overlay'), 'the waiting screen is gone');
            assert(!document.getElementById('connection-status').classList.contains('hidden'),
                'the connection pill is back');
            assert(rig.calls.some((c) => c.url && c.url.includes('/api/plugins/extensions')),
                'the plugin list is fetched once admitted');
            assert(rig.calls.some((c) => c.ws), 'the socket opens once admitted');
        } finally {
            clearAccessOverlay();
            rig.restore();
        }
    },

    // A denied device and one the system had no room for are told what to do.
    // The password route stays open to a denied device (the admin can still
    // approve it); when the system is full there is nothing to approve.
    access_denied_and_unavailable_say_what_to_do() {
        clearAccessOverlay();
        const app = mkApp();
        try {
            app.access.showWaiting({ access: 'approved', status: 'denied' });
            let overlay = document.getElementById('panel-access-overlay');
            assert(overlay.querySelector('.panel-access-title').textContent === 'Not approved',
                'the denied title');
            assert(overlay.querySelector('.panel-access-message').textContent
                === 'This panel was not approved. Ask your AV administrator if you need to use it.',
            'the denied sentence');
            assert(!overlay.querySelector('.panel-access-claim-link').hidden,
                'a denied device may still be approved with the password');

            app.access.showWaiting({ access: 'approved', status: 'unavailable' });
            overlay = document.getElementById('panel-access-overlay');
            assert(document.querySelectorAll('#panel-access-overlay').length === 1,
                'one screen, refilled, never stacked');
            assert(overlay.querySelector('.panel-access-title').textContent === 'Not accepting new panels',
                'the unavailable title');
            assert(overlay.querySelector('.panel-access-message').textContent
                === 'This system is not accepting new panels right now. Ask your AV administrator.',
            'the unavailable sentence');
            assert(overlay.querySelector('.panel-access-claim-link').hidden
                && overlay.querySelector('.panel-access-claim').hidden,
            'nothing to approve when the system is full');

            app.access.hide();
            assert(!document.getElementById('panel-access-overlay'), 'gone once the page may connect');
        } finally {
            clearAccessOverlay();
        }
    },

    // The server accepts the socket and closes it with 4010 when the device is
    // not approved, which is also what a revoke does to a connected panel. The
    // page stops reconnecting and asks again, and the waiting screen carries
    // whatever the check-in answers (a new code after a revoke). Every other
    // close code reconnects as it always did.
    async access_a_4010_close_asks_again_instead_of_reconnecting() {
        clearAccessOverlay();
        const rig = accessRig([{ ...PENDING_ANSWER, code: '111-222' }]);
        const realSetTimeout = window.setTimeout;
        try {
            const app = mkApp();
            app.connect();
            const scheduled = [];
            window.setTimeout = (fn, ms) => { scheduled.push(ms); return 0; };
            try {
                app.ws.onclose({ code: 4010 });
            } finally {
                window.setTimeout = realSetTimeout;
            }
            assert(scheduled.length === 0,
                `a refusal schedules no reconnect, got ${JSON.stringify(scheduled)}`);
            assert(app.reconnectAttempts === 0, 'a refusal is not a reconnect attempt');
            await rig.settle();
            const overlay = document.getElementById('panel-access-overlay');
            assert(overlay, 'the waiting screen is up after 4010');
            assert(overlay.querySelector('.panel-access-code').textContent === '111-222',
                'with the code the check-in answered');
            assert(!document.getElementById('offline-overlay').classList.contains('visible'),
                'the offline overlay is not shown over it');

            // A plain drop still reconnects.
            const dropped = mkApp();
            dropped.connect();
            const scheduledAfterDrop = [];
            window.setTimeout = (fn, ms) => { scheduledAfterDrop.push(ms); return 0; };
            try {
                dropped.ws.onclose({ code: 1006 });
            } finally {
                window.setTimeout = realSetTimeout;
            }
            assert(scheduledAfterDrop.includes(1000),
                `a dropped socket schedules the reconnect, got ${JSON.stringify(scheduledAfterDrop)}`);
            assert(dropped.reconnectAttempts === 1, 'a drop counts as an attempt');

            // Approval ends the wait and the refused page connects again.
            rig.answers = [APPROVED_ANSWER];
            app.access.wake();
            await rig.settle();
            assert(!document.getElementById('panel-access-overlay'), 'the waiting screen is gone');
            assert(rig.calls.filter((c) => c.ws).length === 3,
                `the refused page opened a new socket, got ${rig.calls.filter((c) => c.ws).length}`);
        } finally {
            window.setTimeout = realSetTimeout;
            clearAccessOverlay();
            rig.restore();
        }
    },

    // "Approve with the admin password": the link reveals the form, the
    // password goes to the claim route once as HTTP Basic, a wrong one is
    // said on the screen (never by a browser dialog), and a right one wakes
    // the poll so the page connects at once.
    async access_the_admin_password_approves_from_the_panel() {
        clearAccessOverlay();
        const rig = accessRig([PENDING_ANSWER]);
        try {
            const app = mkApp();
            app.access.showWaiting(PENDING_ANSWER);
            const overlay = document.getElementById('panel-access-overlay');
            const link = overlay.querySelector('.panel-access-claim-link');
            const form = overlay.querySelector('.panel-access-claim');
            assert(form.hidden, 'the form waits behind the link');
            link.click();
            assert(link.hidden && !form.hidden, 'the link reveals the form');
            const user = form.querySelector('input[name="username"]');
            const pass = form.querySelector('input[name="password"]');
            assert(user.value === 'admin', 'the username is prefilled as first-run setup offers it');
            assert(pass.value === '' && pass.getAttribute('autocomplete') === 'new-password',
                'the password field starts empty and is not autofilled');

            let woke = 0;
            app.access.wake = () => { woke++; };
            pass.value = 'wr\u00f6ng';
            form.dispatchEvent(new window.Event('submit', { cancelable: true }));
            await rig.settle();
            const claim = rig.calls.find((c) => c.url && c.url.endsWith('/api/panel/access/claim'));
            assert(claim && claim.init.method === 'POST', 'the password goes to the claim route');
            const header = claim.init.headers && claim.init.headers.Authorization;
            assert(header === 'Basic ' + Buffer.from('admin:wr\u00f6ng', 'utf8').toString('base64'),
                `as HTTP Basic, UTF-8 encoded, got "${header}"`);
            assert(form.querySelector('.panel-access-error').textContent === 'That password is not correct.',
                'a wrong password says so on the screen');
            assert(pass.value === '', 'and clears the field');
            assert(woke === 0, 'nothing wakes the poll on a refusal');

            rig.claim = { status: 200, body: APPROVED_ANSWER };
            pass.value = 'right';
            form.dispatchEvent(new window.Event('submit', { cancelable: true }));
            await rig.settle();
            assert(woke === 1, 'a successful claim wakes the poll so the page connects at once');
            assert(form.querySelector('.panel-access-error').textContent === '',
                'no error left standing');
        } finally {
            clearAccessOverlay();
            rig.restore();
        }
    },

    // The design canvas has no socket and the Preview is parent-driven with
    // the Programmer's session on its socket, so neither checks in: a
    // programmer never sees the waiting screen inside the IDE.
    async access_the_designer_and_the_preview_skip_the_check_in() {
        clearAccessOverlay();
        const rig = accessRig([PENDING_ANSWER]);
        const statusEl = document.getElementById('connection-status');
        const offline = document.getElementById('offline-overlay');
        // Edit mode announces itself with console.log, which jsdom forwards to
        // stdout, where the results JSON goes. Keep it off the wire.
        const realLog = window.console.log;
        try {
            const designer = mkApp();
            designer.editMode = true;
            designer.embedded = true;
            window.console.log = () => {};
            try {
                designer.start();
                await rig.settle();
            } finally {
                window.console.log = realLog;
            }
            assert(!rig.calls.some((c) => c.url && c.url.includes('/api/panel/access')),
                'the designer never checks in');
            assert(!rig.calls.some((c) => c.ws), 'and opens no socket');

            rig.calls.length = 0;
            window.sessionStorage.setItem('openavc.programmer.session', 'tok-preview');
            const preview = mkApp();
            preview.embedded = true;
            preview.start();
            await rig.settle();
            assert(!rig.calls.some((c) => c.url && c.url.includes('/api/panel/access')),
                'the preview never checks in');
            const ws = rig.calls.find((c) => c.ws);
            assert(ws && ws.protocols && ws.protocols[0] === 'auth.bearer.tok-preview',
                `the preview socket carries the session, got ${JSON.stringify(ws)}`);
            assert(!document.getElementById('panel-access-overlay'), 'no waiting screen in the IDE');
        } finally {
            window.console.log = realLog;
            window.sessionStorage.removeItem('openavc.programmer.session');
            // Edit mode removes the pill and hides the offline overlay; the
            // scenarios after this one expect both where the document put them.
            if (!document.getElementById('connection-status')) document.body.appendChild(statusEl);
            offline.style.display = '';
            clearAccessOverlay();
            rig.restore();
        }
    },

    // --- Remote Access: a session that ended says so ------------------------

    // Every answer in the case file the cloud gives a session that is gone
    // ends it: a 404 once it was closed or timed out, a 401 for an access
    // token missing or expired, and a 403 saying remote access ended.
    async remote_session_the_clouds_refusals_end_it() {
        const app = mkApp();
        await atPath('/tunnel/t1/panel/', async () => {
            for (const c of REMOTE_SESSION_CASES.answers.filter((c) => c.ended)) {
                assert(await app.access.isEndedRemoteSession(replyFor(c)), `${c.name} ends the session`);
            }
        });
    },

    // Every other answer in the case file leaves the session standing: the
    // system's own errors, JSON whatever else its content type says, the
    // cloud's 403 for a request outside the session's scope, its 502 while
    // the system is not connected; and any answer at all on a panel opened on
    // the system's own address.
    async remote_session_other_answers_leave_it_standing() {
        const app = mkApp();
        await atPath('/tunnel/t1/panel/', async () => {
            for (const c of REMOTE_SESSION_CASES.answers.filter((c) => !c.ended)) {
                assert(!(await app.access.isEndedRemoteSession(replyFor(c))),
                    `${c.name} leaves the session standing`);
            }
        });
        await atPath('/panel/', async () => {
            for (const c of REMOTE_SESSION_CASES.answers.filter((c) => c.ended)) {
                assert(!(await app.access.isEndedRemoteSession(replyFor(c))),
                    `on the system's own address, ${c.name} ends nothing`);
            }
        });
    },

    // How the panel's socket closed, by the case file: the cloud's own code
    // for an ended session says so, and no other code does; on the system's
    // own address no code does.
    // A panel opened through Remote Access says somebody is at it, on its
    // socket, when they touch or type on it, once a minute
    // (modules/person_here.js); one on the system's own address says nothing,
    // and the Builder's canvas or Preview hands it to the Programmer instead.
    async person_here_through_remote_access() {
        const watched = async (path, setUp) => {
            const sent = [];
            const posted = [];
            await atPath(path, async () => {
                const app = mkApp();
                app.ws = { readyState: 1, send: (raw) => sent.push(JSON.parse(raw)), close() {} };
                app._postToParent = (msg) => posted.push(msg);
                if (setUp) setUp(app);
                app._watchForPerson();
                try {
                    window.dispatchEvent(new window.Event('pointerdown'));
                    window.dispatchEvent(new window.KeyboardEvent('keydown', { key: 'a' }));
                    window.dispatchEvent(new window.Event('mousemove'));
                } finally {
                    if (app._personWatch) app._personWatch.stop();
                }
            });
            return { sent, posted };
        };
        const remote = await watched('/tunnel/t1/panel/');
        assert(JSON.stringify(remote.sent) === JSON.stringify([{ type: 'person.here' }]),
            `one note on the socket, got ${JSON.stringify(remote.sent)}`);
        assert(remote.posted.length === 0, 'nothing posted to a parent');
        const local = await watched('/panel/');
        assert(local.sent.length === 0 && local.posted.length === 0,
            `nothing on the system's own address, got ${JSON.stringify(local)}`);
        const framed = await watched('/tunnel/t1/panel/', (app) => { app.embedded = true; });
        assert(framed.sent.length === 0, 'a framed panel sends nothing on its socket');
        assert(JSON.stringify(framed.posted) === JSON.stringify([{ type: 'openavc:person-here' }]),
            `a framed panel tells the Programmer once, got ${JSON.stringify(framed.posted)}`);

        // A person working inside a control the panel hosts (a custom control,
        // a plugin panel) reaches no listener out here; the frame's message
        // counts while that frame has focus, as it does for the idle timer.
        const viaFrame = async (focused) => {
            const sent = [];
            await atPath('/tunnel/t1/panel/', async () => {
                const app = mkApp();
                app.ws = { readyState: 1, send: (raw) => sent.push(JSON.parse(raw)), close() {} };
                app._frameHasFocus = () => focused;
                app._watchForPerson();
                try {
                    app._frameHost().noteActivity({});
                } finally {
                    app._personWatch.stop();
                }
            });
            return sent;
        };
        const focusedFrame = await viaFrame(true);
        assert(JSON.stringify(focusedFrame) === JSON.stringify([{ type: 'person.here' }]),
            `a focused frame's message tells the session, got ${JSON.stringify(focusedFrame)}`);
        assert((await viaFrame(false)).length === 0, "a frame without focus tells nothing");
    },

    async remote_session_the_case_files_closes() {
        const app = mkApp();
        await atPath('/tunnel/t1/panel/', async () => {
            for (const c of REMOTE_SESSION_CASES.closes) {
                assert(app.access.isEndedRemoteClose(c.code) === c.ended,
                    `${c.name} (${c.code}): ${c.ended ? 'ended' : 'not by itself'}`);
            }
        });
        await atPath('/panel/', async () => {
            for (const c of REMOTE_SESSION_CASES.closes) {
                assert(app.access.isEndedRemoteClose(c.code) === false,
                    `on the system's own address, ${c.code} ends nothing`);
            }
        });
    },

    // The cloud's close for an ended session puts the sentence in place of
    // the panel at once: nothing is asked and nothing is scheduled, and the
    // reconnect a caller makes opens nothing.
    async remote_session_the_clouds_close_ends_it_at_once() {
        clearAccessOverlay();
        const rig = remoteRig(reply(200, '{"access":"open"}', true));
        const app = mkApp();
        const closing = REMOTE_SESSION_CASES.closes.find((c) => c.ended);
        try {
            await atPath('/tunnel/t1/panel/', async () => {
                app.connect();
                served(app);
                const scheduled = dropSocket(app, closing.code, closing.reason);
                assert(scheduled.length === 0, `nothing scheduled, got ${JSON.stringify(scheduled)}`);
                assert(rig.fetched.length === 0, `nothing asked, got ${JSON.stringify(rig.fetched)}`);
                const overlay = document.getElementById('panel-access-overlay');
                assert(overlay && overlay.dataset.status === 'ended', 'the ended screen is up');
                assert(!document.getElementById('offline-overlay').classList.contains('visible'),
                    'the offline overlay is not shown over it');
                app.connect();
                assert(rig.sockets === 1, 'a reconnect opens nothing');
            });
        } finally {
            resetAfterDrop(app);
            rig.restore();
        }
    },

    // A dropped socket under Remote Access asks the panel's check-in once.
    // The cloud's refusal puts the sentence in place of the panel and stops
    // reconnecting: the reconnect already scheduled opens no socket, and a
    // late close schedules nothing and asks nothing.
    async remote_session_a_drop_asks_once_and_stops_reconnecting() {
        clearAccessOverlay();
        const rig = remoteRig(reply(404, REMOTE_ACCESS_ENDED));
        const app = mkApp();
        try {
            await atPath('/tunnel/t1/panel/', async () => {
                app.connect();
                assert(rig.sockets === 1, 'the panel opened its socket');
                dropSocket(app, 1006);
                assert(JSON.stringify(rig.fetched) === '["/tunnel/t1/api/panel/access"]',
                    `one question, to the panel's check-in, got ${JSON.stringify(rig.fetched)}`);
                await rig.settle();

                const overlay = document.getElementById('panel-access-overlay');
                assert(overlay && overlay.dataset.status === 'ended', 'the ended screen is up');
                assert(overlay.querySelector('.panel-access-title').textContent === 'Remote session ended',
                    'the title');
                const text = overlay.querySelector('.panel-access-message').textContent;
                assert(text === 'This remote session has ended. Open it again from the portal.',
                    `the Programmer's sentence, got "${text}"`);
                assert(overlay.querySelector('.panel-access-claim-link').hidden
                    && overlay.querySelector('.panel-access-claim').hidden,
                'no admin password: it cannot bring the session back');
                assert(!document.getElementById('offline-overlay').classList.contains('visible'),
                    'the offline overlay is not shown over it');

                app.connect();
                assert(rig.sockets === 1, 'the reconnect scheduled before the answer opens nothing');
                const scheduled = dropSocket(app, 1006);
                assert(scheduled.length === 0,
                    `a late close schedules nothing, got ${JSON.stringify(scheduled)}`);
                assert(rig.fetched.length === 1, 'and asks nothing more');
            });
        } finally {
            resetAfterDrop(app);
            rig.restore();
        }
    },

    // A drop that is not the session ending reconnects as it always did: the
    // cloud's 502 while the system is away, a probe that cannot reach
    // anything, and a panel on the system's own address, which never asks.
    async remote_session_a_drop_that_is_not_the_end_reconnects() {
        clearAccessOverlay();
        const rig = remoteRig(reply(502, 'Agent not connected to tunnel'));
        const apps = [];
        try {
            await atPath('/tunnel/t1/panel/', async () => {
                for (const answer of [rig.answer, new Error('network down')]) {
                    rig.answer = answer;
                    rig.fetched.length = 0;
                    const app = mkApp();
                    apps.push(app);
                    app.connect();
                    const scheduled = dropSocket(app, 1006);
                    await rig.settle();
                    assert(rig.fetched.length === 1, `one question after the drop (${answer.status || answer})`);
                    assert(scheduled.includes(1000), `the reconnect is scheduled (${answer.status || answer})`);
                    assert(!document.getElementById('panel-access-overlay'),
                        `no ended screen (${answer.status || answer})`);
                    const before = rig.sockets;
                    app.connect();
                    assert(rig.sockets === before + 1, `the reconnect opens a socket (${answer.status || answer})`);
                }
            });
            await atPath('/panel/', async () => {
                rig.answer = reply(404, REMOTE_ACCESS_ENDED);
                rig.fetched.length = 0;
                const app = mkApp();
                apps.push(app);
                app.connect();
                const scheduled = dropSocket(app, 1006);
                await rig.settle();
                assert(rig.fetched.length === 0, "a panel on the system's own address asks nothing");
                assert(scheduled.includes(1000), 'and reconnects');
            });
        } finally {
            for (const app of apps) resetAfterDrop(app);
            rig.restore();
        }
    },

    // A dropped socket reconnects a little later each time, up to 30 s, and
    // says which attempt it is on; a served socket and a refusal (4010) each
    // start the count again.
    async reconnect_backs_off_counts_its_attempts_and_starts_over() {
        clearAccessOverlay();
        const rig = remoteRig(reply(200, '{"access":"open"}', true));
        const info = document.createElement('div');
        info.id = 'reconnect-info';
        document.body.appendChild(info);
        const realSetTimeout = window.setTimeout;
        const scheduled = [];
        window.setTimeout = (fn, ms) => { scheduled.push({ fn, ms }); return 0; };
        const app = mkApp();
        const drop = (code) => {
            scheduled.length = 0;
            app.ws.onclose({ code });
            return scheduled.map((t) => t.ms);
        };
        try {
            app.connect();
            const delays = [];
            for (let i = 0; i < 12; i++) {
                delays.push(...drop(1006));
                scheduled[0].fn();
            }
            assert(JSON.stringify(delays) === JSON.stringify([1000, 1500, 2250, 3375, 5062.5, 7593.75,
                11390.625, 17085.9375, 25628.90625, 30000, 30000, 30000]),
            `each retry half as long again, up to 30 s, got ${JSON.stringify(delays)}`);
            assert(info.textContent === 'Reconnecting (attempt 12)...', `got "${info.textContent}"`);
            assert(rig.sockets === 13, `each retry opens a socket, got ${rig.sockets}`);

            served(app);
            assert(info.textContent === '', 'a served socket clears the attempt line');
            assert(JSON.stringify(drop(1006)) === '[1000]' && info.textContent === 'Reconnecting (attempt 1)...',
                `a served socket starts the count again, got "${info.textContent}"`);

            drop(1006); drop(1006);
            assert(JSON.stringify(drop(4010)) === '[]', 'a refusal schedules no retry');
            await rig.settle();
            assert(rig.sockets === 14, `the refused page connects once admitted, got ${rig.sockets}`);
            assert(JSON.stringify(drop(1006)) === '[1000]' && info.textContent === 'Reconnecting (attempt 1)...',
                `a refusal starts the count again, got "${info.textContent}"`);
        } finally {
            window.setTimeout = realSetTimeout;
            info.remove();
            resetAfterDrop(app);
            rig.restore();
        }
    },

    // A server not ready for the socket (still starting, failed to start,
    // stopping) accepts it and closes it at once with 4503, the phase as the
    // reason. The panel stays down through the handshake (no flash of the
    // room between the two), asks a start again every second, and backs off
    // from a stop as from any drop; the server's first message is what
    // brings it up.
    async reconnect_a_server_not_ready_keeps_the_panel_down() {
        clearAccessOverlay();
        const rig = remoteRig(reply(200, '{"access":"open"}', true));
        const realSetTimeout = window.setTimeout;
        const scheduled = [];
        window.setTimeout = (fn, ms) => { scheduled.push({ fn, ms }); return 0; };
        const app = mkApp();
        const turnedAway = (reason) => {
            scheduled.length = 0;
            if (app.ws.onopen) app.ws.onopen();
            assert(app._status.lost, `a socket the server has not served is not a connection (${reason})`);
            app.ws.onclose({ code: 4503, reason });
            const delays = scheduled.map((t) => t.ms);
            scheduled[0].fn();
            return delays;
        };
        try {
            app.setConnectionStatus(false);
            app.connect();
            const starting = [turnedAway('starting'), turnedAway('starting'), turnedAway('starting')].flat();
            assert(JSON.stringify(starting) === '[1000,1000,1000]',
                `a start is asked again every second, got ${JSON.stringify(starting)}`);
            const stopping = [turnedAway('stopping'), turnedAway('stopping'), turnedAway('stopping')].flat();
            assert(JSON.stringify(stopping) === '[1000,1500,2250]',
                `a stop backs off, got ${JSON.stringify(stopping)}`);
            assert(rig.fetched.length === 0, 'the server said why: no question about the session');
            assert(rig.sockets === 7, `each retry opens a socket, got ${rig.sockets}`);

            served(app);
            assert(!app._status.lost, 'the first message brings the panel up');
        } finally {
            window.setTimeout = realSetTimeout;
            resetAfterDrop(app);
            rig.restore();
        }
    },

    // A start that failed has its reason, its countdown and Start again on
    // the server's own page, which the server serves at every page's address
    // until a start succeeds, and which reloads itself onto the panel then.
    // So a panel turned away for a failed start loads its page again, once,
    // and asks nothing more. Two panels keep reconnecting instead: the
    // Builder's own frame (the Programmer around it says why), and a panel
    // opened through Remote Access (the page's questions go to the system's
    // own address, which the cloud does not forward).
    async reconnect_a_failed_start_shows_the_servers_page() {
        clearAccessOverlay();
        const rig = remoteRig(reply(200, '{"access":"open"}', true));
        const realSetTimeout = window.setTimeout;
        const scheduled = [];
        window.setTimeout = (fn, ms) => { scheduled.push({ fn, ms }); return 0; };
        const turnAway = (app, reason) => {
            scheduled.length = 0;
            let loaded = 0;
            app.showServerPage = () => { loaded++; };
            app.connect();
            app.ws.onclose({ code: 4503, reason });
            return { loaded, delays: scheduled.map((t) => t.ms) };
        };
        const apps = [];
        const made = (setUp) => { const app = mkApp(); setUp(app); apps.push(app); return app; };
        try {
            const room = turnAway(made(() => {}), 'failed');
            assert(room.loaded === 1, `a failed start loads the server's page once, got ${room.loaded}`);
            assert(room.delays.length === 0,
                `and schedules no reconnect, got ${JSON.stringify(room.delays)}`);
            assert(rig.fetched.length === 0, 'the server said why: no question about the session');

            for (const reason of ['starting', 'stopping']) {
                const other = turnAway(made(() => {}), reason);
                assert(other.loaded === 0, `a server ${reason} is not a failed start`);
                assert(other.delays.length === 1, `a server ${reason} is asked again`);
            }
            const drop = mkApp();
            apps.push(drop);
            drop.showServerPage = () => { throw new Error('a dropped socket is not a failed start'); };
            drop.connect();
            assert(JSON.stringify(dropSocket(drop, 1006)) === '[1000]', 'a drop reconnects');

            const preview = turnAway(made((app) => { app.embedded = true; }), 'failed');
            assert(preview.loaded === 0, "the Builder's frame is left to the Programmer");
            assert(JSON.stringify(preview.delays) === '[1000]',
                `the Builder's frame backs off, got ${JSON.stringify(preview.delays)}`);

            const remote = await atPath('/tunnel/t1/panel/', async () => turnAway(made(() => {}), 'failed'));
            assert(remote.loaded === 0, 'a panel opened through Remote Access keeps reconnecting');
            assert(JSON.stringify(remote.delays) === '[1000]',
                `through Remote Access it backs off, got ${JSON.stringify(remote.delays)}`);
        } finally {
            window.setTimeout = realSetTimeout;
            for (const app of apps) resetAfterDrop(app);
            rig.restore();
        }
    },

    // With HTTPS on and a cloud certificate active, the system's plain port
    // sends every page to the certificate's name and answers a panel's
    // socket with 4302, the address moved. A panel left open on the plain
    // address loads its page again, once, which the plain port sends on to
    // the certified name, and schedules no reconnect. The Builder's own frame
    // (the Programmer around it moves) and a panel opened through Remote
    // Access (which never reaches the plain port) back off as after any drop.
    async reconnect_a_moved_address_loads_the_page_again() {
        clearAccessOverlay();
        const rig = remoteRig(reply(200, '{"access":"open"}', true));
        const realSetTimeout = window.setTimeout;
        const scheduled = [];
        window.setTimeout = (fn, ms) => { scheduled.push({ fn, ms }); return 0; };
        const turnAway = (app) => {
            scheduled.length = 0;
            let loaded = 0;
            app.showServerPage = () => { loaded++; };
            app.connect();
            app.ws.onclose({ code: 4302, reason: 'moved' });
            return { loaded, delays: scheduled.map((t) => t.ms) };
        };
        const apps = [];
        const made = (setUp) => { const app = mkApp(); setUp(app); apps.push(app); return app; };
        try {
            const room = turnAway(made(() => {}));
            assert(room.loaded === 1, `a moved address loads the page again once, got ${room.loaded}`);
            assert(room.delays.length === 0,
                `and schedules no reconnect, got ${JSON.stringify(room.delays)}`);
            assert(rig.fetched.length === 0, 'the server said why: no question about the session');

            const preview = turnAway(made((app) => { app.embedded = true; }));
            assert(preview.loaded === 0, "the Builder's frame is left to the Programmer");
            assert(JSON.stringify(preview.delays) === '[1000]',
                `the Builder's frame backs off, got ${JSON.stringify(preview.delays)}`);

            const remote = await atPath('/tunnel/t1/panel/', async () => turnAway(made(() => {})));
            assert(remote.loaded === 0, 'a panel opened through Remote Access keeps reconnecting');
            assert(JSON.stringify(remote.delays) === '[1000]',
                `through Remote Access it backs off, got ${JSON.stringify(remote.delays)}`);
        } finally {
            window.setTimeout = realSetTimeout;
            for (const app of apps) resetAfterDrop(app);
            rig.restore();
        }
    },

    // With HTTPS on and only the self-signed certificate, the plain port
    // answers a panel's socket with 4303 and the HTTPS port. A reload would
    // land on the certificate's warning, so a panel left open on the plain
    // address says where it is served now in place of "Reconnecting", keeps
    // asking (HTTPS may be turned off again), and puts its own words back
    // once a socket is served. A reason that is not a port is a plain drop.
    async reconnect_https_on_says_where_the_panel_is_served_now() {
        clearAccessOverlay();
        const rig = remoteRig(reply(200, '{"access":"open"}', true));
        const overlay = document.getElementById('offline-overlay');
        const savedOverlay = overlay.innerHTML;
        overlay.innerHTML = '<div class="offline-message" id="offline-reason">Reconnecting...</div>'
            + '<div id="reconnect-info"></div>';
        const reason = () => document.getElementById('offline-reason').textContent;
        const info = () => document.getElementById('reconnect-info');
        const app = mkApp();
        try {
            app.showServerPage = () => { throw new Error('the self-signed address is not loaded again'); };
            app.connect();
            const delays = dropSocket(app, 4303, '8443');
            assert(delays.length === 1, `it keeps asking, got ${JSON.stringify(delays)}`);
            assert(reason() === 'HTTPS was turned on for this system.Open the panel at https://localhost:8443/panel',
                `got ${reason()}`);
            const link = document.querySelector('#offline-reason a');
            assert(link && link.href === 'https://localhost:8443/panel', `got ${link && link.href}`);
            assert(info().textContent === '', `no attempt count beside it, got ${info().textContent}`);

            app.connect();
            dropSocket(app, 4303, '8443');
            assert(info().textContent === '', `still no attempt count, got ${info().textContent}`);
            assert(reason().startsWith('HTTPS was turned on'), `got ${reason()}`);

            app.connect();
            served(app);
            assert(reason() === 'Reconnecting...', `its own words come back, got ${reason()}`);
            assert(info().textContent === '', `got ${info().textContent}`);

            app.connect();
            dropSocket(app, 4303, 'not a port');
            assert(reason() === 'Reconnecting...', `a reason that is not a port is a drop, got ${reason()}`);
            assert(info().textContent === 'Reconnecting (attempt 1)...', `got ${info().textContent}`);
        } finally {
            overlay.innerHTML = savedOverlay;
            resetAfterDrop(app);
            rig.restore();
        }
    },

    // The panel app answers for the system's own certificate when a request
    // meets it, never when the socket does, so over HTTPS a panel left open
    // through a certificate signed again could not reconnect. Each reconnect
    // there asks the server something first and opens the socket once that is
    // answered, whatever the answer. A plain address has no certificate.
    async reconnect_over_https_asks_the_server_before_the_socket() {
        const secure = reconnectRig('https://localhost:8443/panel');
        try {
            secure.drop();
            assert(JSON.stringify(secure.calls) === '["/api/health"]',
                `the request goes first, got ${JSON.stringify(secure.calls)}`);
            secure.answer({ ok: false, status: 503 });
            await secure.settle();
            assert(JSON.stringify(secure.calls) === '["/api/health","socket"]',
                `an answer of any kind opens the socket, once, got ${JSON.stringify(secure.calls)}`);

            secure.drop();
            secure.refuse();
            await secure.settle();
            assert(JSON.stringify(secure.calls) === '["/api/health","socket","/api/health","socket"]',
                `and so does a server not reached, got ${JSON.stringify(secure.calls)}`);
        } finally {
            secure.restore();
        }
        const plain = reconnectRig('http://localhost/panel');
        try {
            plain.drop();
            assert(JSON.stringify(plain.calls) === '["socket"]',
                `a plain address opens the socket at once, got ${JSON.stringify(plain.calls)}`);
        } finally {
            plain.restore();
        }
    },

    // A network that swallows the request must not hold the socket back: past
    // its limit the request is given up and the socket opens.
    async reconnect_over_https_goes_on_without_an_answer() {
        const rig = reconnectRig('https://localhost:8443/panel');
        try {
            rig.drop();
            await rig.settle();
            assert(JSON.stringify(rig.calls) === '["/api/health"]',
                `the socket waits for the answer, got ${JSON.stringify(rig.calls)}`);
            rig.limit();
            await rig.settle();
            assert(JSON.stringify(rig.calls) === '["/api/health","given up","socket"]',
                `got ${JSON.stringify(rig.calls)}`);
        } finally {
            rig.restore();
        }
    },

    // A panel page outlives a restart: its socket comes back by itself, and
    // after an update the page would draw the new server's project with the
    // code it loaded before. The server names the panel code it serves in
    // every ui.definition. The first name a page hears is its own; another
    // one later loads the page again, once, and the project that came with
    // it is not drawn by the old code. The same name, no name (an older
    // server) and the Builder's own frame load nothing.
    async panel_code_another_loads_the_page_again() {
        const definition = (code, label) => ({
            type: 'ui.definition',
            ui: { pages: [{ id: 'main', elements: [{ id: 'title', type: 'label', text: label }] }] },
            ...(code === undefined ? {} : { panel_code: code }),
        });
        const made = (setUp = () => {}) => {
            const app = mkApp();
            setUp(app);
            app.loads = 0;
            app.loadServedCode = () => { app.loads++; };
            app.snapshotReceived = true;
            return app;
        };
        const room = made();
        room.handleMessage(definition('aaaa', 'Before'));
        assert(room.loads === 0, 'the first name a page hears is its own');
        assert(room.uiDef.pages[0].elements[0].text === 'Before', 'and its project is taken');
        room.handleMessage(definition('aaaa', 'Saved'));
        assert(room.loads === 0, 'the same code again (a save, a reconnect) loads nothing');
        assert(room.uiDef.pages[0].elements[0].text === 'Saved', 'and the project is taken');
        room.handleMessage(definition(undefined, 'Older server'));
        room.handleMessage(definition('', 'Nothing to serve'));
        assert(room.loads === 0, 'a server that names no code loads nothing');
        room.handleMessage(definition('bbbb', 'After the update'));
        assert(room.loads === 1, `other code loads the page again, got ${room.loads}`);
        assert(room.uiDef.pages[0].elements[0].text === 'Nothing to serve',
            'and the old code does not draw the project that came with it');

        const late = made();
        late.handleMessage(definition(undefined, 'Older server'));
        late.handleMessage(definition('bbbb', 'First name'));
        assert(late.loads === 0, 'a page that heard no name takes the first one as its own');

        const builder = made((app) => { app.embedded = true; });
        builder.handleMessage(definition('aaaa', 'Before'));
        builder.handleMessage(definition('bbbb', 'After'));
        assert(builder.loads === 0, "the Builder's frame is left to the Programmer");

        const remote = await atPath('/tunnel/t1/panel/', async () => {
            const app = made();
            app.handleMessage(definition('aaaa', 'Before'));
            app.handleMessage(definition('bbbb', 'After'));
            return app;
        });
        assert(remote.loads === 1, 'a panel opened through Remote Access loads its page again too');
    },

    // The check-in, the Remote Access probe and the admin password ask the
    // server every time, never a cache, and the password asks for JSON back.
    async access_requests_ask_the_server_not_a_cache() {
        clearAccessOverlay();
        const rig = accessRig([PENDING_ANSWER]);
        try {
            const app = mkApp();
            app.start();
            await rig.settle();
            const checkIn = rig.calls.find((c) => c.url && c.url.includes('/api/panel/access'));
            assert(checkIn && checkIn.init.cache === 'no-store', `the check-in, got ${JSON.stringify(checkIn)}`);
            const form = document.querySelector('.panel-access-claim');
            form.querySelector('input[name="password"]').value = 'x';
            form.dispatchEvent(new window.Event('submit', { cancelable: true }));
            await rig.settle();
            const claim = rig.calls.find((c) => c.url && c.url.endsWith('/api/panel/access/claim'));
            assert(claim && claim.init.cache === 'no-store' && claim.init.method === 'POST'
                && claim.init.headers.Accept === 'application/json',
            `the admin password, got ${JSON.stringify(claim && claim.init)}`);
        } finally {
            clearAccessOverlay();
            rig.restore();
        }
        const probes = [];
        const savedFetch = window.fetch;
        const savedWS = window.WebSocket;
        window.fetch = async (u, init) => { probes.push({ u: String(u), init }); return reply(502, 'away'); };
        window.WebSocket = FakeWS;
        const app = mkApp();
        try {
            await atPath('/tunnel/t1/panel/', async () => {
                app.connect();
                dropSocket(app, 1006);
                await Promise.resolve();
            });
            assert(probes.length === 1 && probes[0].init && probes[0].init.cache === 'no-store',
                `the Remote Access probe, got ${JSON.stringify(probes)}`);
        } finally {
            window.fetch = savedFetch;
            window.WebSocket = savedWS;
            resetAfterDrop(app);
        }
    },

    // A socket the server closes with 4013 (this interface is turned off),
    // 4014 (Preview without a Programmer session) or 4015 (a page at an
    // address the server does not take for its own) puts the reason in place
    // of the panel with a way to try again, and does not reconnect or ask
    // anything, even under Remote Access. The panel goes offline first, so
    // the screen is what shows, not the offline overlay.
    async access_a_refusing_close_says_why_and_offers_try_again() {
        const sentences = {
            4013: ['OpenAVC interface disabled', 'This interface is disabled in product management.'],
            4014: ['Preview sign-in required', 'Sign in to the Programmer to use Preview.'],
            4015: ['Address not accepted', 'This system did not accept a panel opened at this address. If a proxy is in front of it, the proxy has to pass on the address the panel was opened at.'],
        };
        for (const code of [4013, 4014, 4015]) {
            clearAccessOverlay();
            const rig = remoteRig(reply(404, REMOTE_ACCESS_ENDED));
            const app = mkApp();
            const hold = window.setInterval(() => {}, 100000);
            try {
                await atPath('/tunnel/t1/panel/', async () => {
                    app.connect();
                    app.holdTimers = { held: hold };
                    const scheduled = dropSocket(app, code);
                    await rig.settle();
                    assert(scheduled.length === 0, `${code} schedules no reconnect, got ${JSON.stringify(scheduled)}`);
                    assert(app.reconnectAttempts === 0, `${code} is not a reconnect attempt`);
                    assert(rig.fetched.length === 0, `${code} asks nothing, got ${JSON.stringify(rig.fetched)}`);
                    assert(Object.keys(app.holdTimers).length === 0, `${code} ends every hold-repeat`);
                    const overlay = document.getElementById('panel-access-overlay');
                    assert(overlay, `${code} puts a screen up`);
                    assert(overlay.dataset.status === 'unavailable',
                        `${code} screen status, got ${overlay.dataset.status}`);
                    assert(overlay.querySelector('.panel-access-title').textContent === sentences[code][0],
                        `${code} title, got "${overlay.querySelector('.panel-access-title').textContent}"`);
                    assert(overlay.querySelector('.panel-access-message').textContent === sentences[code][1],
                        `${code} sentence, got "${overlay.querySelector('.panel-access-message').textContent}"`);
                    assert(overlay.querySelector('.panel-access-claim-link').hidden
                        && overlay.querySelector('.panel-access-claim').hidden,
                    `${code}: no admin password route`);
                    const retry = overlay.querySelectorAll('.panel-access-container > button.panel-access-submit');
                    assert(retry.length === 1 && retry[0].textContent === 'Try again',
                        `${code}: one Try again button, got ${retry.length}`);
                    assert(typeof retry[0].onclick === 'function', `${code}: Try again does something`);
                    const status = document.getElementById('connection-status');
                    assert(status.textContent === 'Disconnected' && status.classList.contains('hidden'),
                        `${code}: offline, with the pill hidden under the screen`);
                    assert(!document.getElementById('offline-overlay').classList.contains('visible'),
                        `${code}: the offline overlay is not over the screen`);
                    assert(app.root.style.pointerEvents === 'none', `${code}: the panel takes no touches`);
                });
            } finally {
                window.clearInterval(hold);
                resetAfterDrop(app);
                rig.restore();
            }
        }
        // The Remote Access ended screen is the only other one with its own
        // status, and nothing but these two closes carries a Try again button.
        clearAccessOverlay();
        const app = mkApp();
        app.access.showWaiting({ status: 'pending', code: '1', space: 'x' });
        assert(!document.querySelector('.panel-access-container > button.panel-access-submit'),
            'the waiting screen has no Try again button');
        clearAccessOverlay();
    },

    // The check-in reads an answer only when it is an object the server sent
    // with a success status; anything else, including no network, is no
    // answer. A screen whose zone cannot be read asks without one.
    async access_a_check_in_with_no_usable_answer_is_null() {
        const app = mkApp();
        const savedFetch = window.fetch;
        const savedIntl = window.Intl;
        const urls = [];
        const answer = (value) => { window.fetch = async (u) => { urls.push(String(u)); return value(); }; };
        try {
            answer(() => { throw new Error('network down'); });
            assert(await app.access.fetchAccess() === null, 'no network is no answer');
            answer(() => ({ ok: true, status: 200, json: async () => 'approved' }));
            assert(await app.access.fetchAccess() === null, 'a string is no answer');
            answer(() => ({ ok: true, status: 200, json: async () => null }));
            assert(await app.access.fetchAccess() === null, 'null is no answer');
            answer(() => ({ ok: true, status: 200, json: async () => { throw new Error('not JSON'); } }));
            assert(await app.access.fetchAccess() === null, 'a body that is not JSON is no answer');
            answer(() => ({ ok: false, status: 500, json: async () => ({ access: 'open' }) }));
            assert(await app.access.fetchAccess() === null, 'an error status is no answer, whatever it says');
            answer(() => ({ ok: true, status: 200, json: async () => ({ access: 'open' }) }));
            const got = await app.access.fetchAccess();
            assert(got && got.access === 'open', 'an object is the answer');

            urls.length = 0;
            window.Intl = { DateTimeFormat: () => ({ resolvedOptions: () => ({ timeZone: '' }) }) };
            await app.access.fetchAccess();
            window.Intl = { DateTimeFormat: () => { throw new Error('no Intl'); } };
            await app.access.fetchAccess();
            window.Intl = { DateTimeFormat: () => ({ resolvedOptions: () => ({ timeZone: 'America/New_York' }) }) };
            await app.access.fetchAccess();
            assert(JSON.stringify(urls) === JSON.stringify([
                '/api/panel/access', '/api/panel/access',
                '/api/panel/access?time_zone=America%2FNew_York',
            ]), `a screen with no zone asks without one, got ${JSON.stringify(urls)}`);
        } finally {
            window.fetch = savedFetch;
            window.Intl = savedIntl;
        }
    },

    // After a refusal the page keeps asking through no answer, a few seconds
    // apart; a denied or full system is asked again a minute apart; and the
    // first approval ends the wait. Two callers share the one loop.
    async access_after_a_refusal_it_keeps_asking_at_its_own_pace() {
        clearAccessOverlay();
        const rig = accessRig([null, { access: 'approved', status: 'denied' },
            { access: 'approved', status: 'unavailable' }, { access: 'approved', status: 'something-new' },
            PENDING_ANSWER, APPROVED_ANSWER]);
        const realSetTimeout = window.setTimeout;
        const waits = [];
        window.setTimeout = (fn, ms) => { waits.push(ms); return 0; };
        try {
            const app = mkApp();
            const first = app.access.waitForAccess({ afterRefusal: true });
            const second = app.access.waitForAccess();
            assert(first === second, 'a second caller joins the loop in flight');
            let done = false;
            first.then(() => { done = true; });
            const statuses = [];
            for (let i = 0; i < 5; i++) {
                await rig.settle();
                const overlay = document.getElementById('panel-access-overlay');
                statuses.push(overlay ? overlay.dataset.status : null);
                app.access.wake();
            }
            await rig.settle();
            // A status the panel does not know is drawn as waiting, and asked
            // about as often: the pace follows the screen drawn.
            assert(JSON.stringify(waits) === JSON.stringify([3000, 60000, 60000, 3000, 3000]),
                `no answer, pending and unknown wait 3 s, denied and full 60 s, got ${JSON.stringify(waits)}`);
            assert(JSON.stringify(statuses) === JSON.stringify([null, 'denied', 'unavailable', 'pending', 'pending']),
                `the screen follows each answer, got ${JSON.stringify(statuses)}`);
            assert(done, 'approval ends the wait');
            assert(!document.getElementById('panel-access-overlay'), 'and takes the screen down');
            const later = app.access.waitForAccess();
            assert(later !== first, 'the loop is gone once it ends: a later caller starts its own');
            await rig.settle();

            // While the waiting screen is up, no answer keeps it asking even
            // on the first load.
            waits.length = 0;
            rig.answers = [PENDING_ANSWER];
            const app2 = mkApp();
            app2.access.waitForAccess();
            await rig.settle();
            rig.answers = [null];
            app2.access.wake();
            await rig.settle();
            assert(JSON.stringify(waits) === JSON.stringify([3000, 3000]),
                `the screen stays and it asks again, got ${JSON.stringify(waits)}`);
            assert(document.getElementById('panel-access-overlay'), 'the waiting screen stays up');

            // Once a screen has come down it is gone: a later first load with
            // no answer goes on at once rather than waiting behind it.
            rig.answers = [APPROVED_ANSWER];
            app2.access.wake();
            await rig.settle();
            assert(!document.getElementById('panel-access-overlay'), 'approved, the screen is down');
            waits.length = 0;
            rig.answers = [null];
            let went = false;
            app2.access.waitForAccess().then(() => { went = true; });
            await rig.settle();
            assert(went && waits.length === 0,
                `no answer on a first load goes on at once, waited ${JSON.stringify(waits)}`);
        } finally {
            window.setTimeout = realSetTimeout;
            clearAccessOverlay();
            rig.restore();
        }
    },

    // A refusal's Try again belongs to its screen: a second refusal has one,
    // and the screen filled again for anything else (the session ended, a
    // check-in's answer) has none.
    async access_a_refusals_try_again_goes_with_its_screen() {
        const retries = () => document.querySelectorAll(
            '#panel-access-overlay .panel-access-container > button.panel-access-submit').length;
        const wrong = [];
        await atPath('/tunnel/t1/panel/', async () => {
            clearAccessOverlay();
            const app = mkApp();
            app.access.showRefusal(4013);
            app.access.showRefusal(4014);
            if (retries() !== 1) wrong.push(`two refusals: ${retries()} Try again buttons`);
            app.access.showRemoteSessionEnded();
            if (retries() !== 0) wrong.push(`the session ended over a refusal: ${retries()} Try again buttons`);
            clearAccessOverlay();
            const app2 = mkApp();
            app2.access.showRefusal(4013);
            app2.access.showWaiting(PENDING_ANSWER);
            if (retries() !== 0) wrong.push(`waiting over a refusal: ${retries()} Try again buttons`);
            resetAfterDrop(app);
            resetAfterDrop(app2);
        });
        assert(wrong.length === 0, wrong.join(' ;; '));
    },

    // Through Remote Access, a check-in the cloud refuses because the session
    // has ended puts up the ended screen and stops asking; and a session the
    // socket's probe found ended while the check-ins ran is not drawn over by
    // the next answer.
    async access_a_refused_page_stops_asking_once_its_remote_session_ends() {
        const realSetTimeout = window.setTimeout;
        const waits = [];
        const wrong = [];
        await atPath('/tunnel/t1/panel/', async () => {
            clearAccessOverlay();
            const rig = remoteRig(reply(404, 'Not Found'));
            window.setTimeout = (fn, ms) => { waits.push(ms); return 0; };
            const app = mkApp();
            try {
                let done = false;
                app.access.waitForAccess({ afterRefusal: true }).then(() => { done = true; });
                await rig.settle();
                const overlay = document.getElementById('panel-access-overlay');
                if (!app.access.ended) wrong.push('the refused check-in did not end the session');
                if (overlay?.dataset.status !== 'ended') wrong.push(`the screen reads ${overlay?.dataset.status}`);
                if (rig.fetched.length !== 1) wrong.push(`asked ${rig.fetched.length} times`);
                if (waits.length) wrong.push(`waited to ask again: ${JSON.stringify(waits)}`);
                if (!done) wrong.push('the check-in never ended');
            } finally {
                window.setTimeout = realSetTimeout;
                resetAfterDrop(app);
                rig.restore();
            }

            const rig2 = remoteRig(reply(200, JSON.stringify(PENDING_ANSWER), true));
            waits.length = 0;
            window.setTimeout = (fn, ms) => { waits.push(ms); return 0; };
            const app2 = mkApp();
            try {
                app2.access.waitForAccess({ afterRefusal: true });
                await rig2.settle();
                app2.access.showRemoteSessionEnded();
                app2.access.wake();
                await rig2.settle();
                const overlay = document.getElementById('panel-access-overlay');
                if (overlay?.dataset.status !== 'ended') wrong.push(`probe then answer: the screen reads ${overlay?.dataset.status}`);
                if (rig2.fetched.length !== 1) wrong.push(`probe then answer: asked ${rig2.fetched.length} times`);
            } finally {
                window.setTimeout = realSetTimeout;
                resetAfterDrop(app2);
                rig2.restore();
            }
        });
        assert(wrong.length === 0, wrong.join(' ;; '));
    },

    // A waiting screen the server named no space or code for still reads as
    // a sentence; an answer with any other status reads as waiting.
    access_the_waiting_screen_fills_in_what_the_answer_left_out() {
        clearAccessOverlay();
        const app = mkApp();
        try {
            app.access.showWaiting({ access: 'approved', status: 'pending' });
            let overlay = document.getElementById('panel-access-overlay');
            assert(overlay.querySelector('.panel-access-message').textContent
                === 'This panel needs approval before it can control this space. '
                    + 'Ask your AV administrator to approve code .',
            `got "${overlay.querySelector('.panel-access-message').textContent}"`);
            app.access.showWaiting({ access: 'approved', status: 'something-new', space: 7, code: 12 });
            overlay = document.getElementById('panel-access-overlay');
            assert(overlay.dataset.status === 'pending', 'an unknown status waits');
            assert(overlay.querySelector('.panel-access-title').textContent === 'Waiting for approval',
                'with the waiting title');
            assert(overlay.querySelector('.panel-access-space').textContent === '7'
                && overlay.querySelector('.panel-access-code').textContent === '12',
            'names and codes are drawn as text');
            // A form already opened stays open when the screen is refilled.
            overlay.querySelector('.panel-access-claim-link').click();
            app.access.showWaiting({ access: 'approved', status: 'denied' });
            assert(overlay.querySelector('.panel-access-claim-link').hidden
                && !overlay.querySelector('.panel-access-claim').hidden,
            'an opened form is not folded back behind its link');
            // A full system takes an opened form away too: nothing to approve.
            app.access.showWaiting({ access: 'approved', status: 'unavailable' });
            assert(overlay.querySelector('.panel-access-claim-link').hidden
                && overlay.querySelector('.panel-access-claim').hidden,
            'a full system hides an opened form');
            // A screen taken off the page by something else is drawn again,
            // not refilled where nobody can see it.
            overlay.remove();
            app.access.showWaiting({ access: 'approved', status: 'denied' });
            const again = document.getElementById('panel-access-overlay');
            assert(again && again !== overlay, 'a new screen goes up');
            assert(again.querySelector('.panel-access-title').textContent === 'Not approved',
                'and it says the answer');
        } finally {
            clearAccessOverlay();
        }
    },

    // The screen covers the loading text, and gives it back when it goes only
    // while nothing has been drawn: a panel that has its page keeps it.
    access_the_screen_takes_the_loading_text_and_gives_it_back_before_a_first_draw() {
        clearAccessOverlay();
        const loading = document.getElementById('loading-state');
        const before = loading.style.display;
        try {
            for (const [drawn, after] of [[false, 'flex'], [true, 'none']]) {
                const app = mkApp();
                app.snapshotReceived = drawn;
                loading.style.display = 'flex';
                app.access.showWaiting(PENDING_ANSWER);
                assert(loading.style.display === 'none', 'the loading text goes under the screen');
                app.access.hide();
                assert(loading.style.display === after,
                    `${drawn ? 'drawn' : 'not drawn yet'}: the loading text is ${loading.style.display}, want ${after}`);
            }
        } finally {
            loading.style.display = before;
            clearAccessOverlay();
        }
    },

    // What the panel says when the admin password does not approve it: the
    // server's own sentence where it gave one, else a plain one, and a
    // separate one when the system cannot be reached. One submit, one try.
    async access_the_admin_password_refusals_say_what_happened() {
        const app = mkApp();
        const savedFetch = window.fetch;
        const claim = async (res) => {
            window.fetch = async () => { if (res instanceof Error) throw res; return res; };
            return app.access.claimWithPassword('admin', 'x');
        };
        const json = (status, body) => ({ ok: status < 300, status, json: async () => body });
        const notJson = (status) => ({ ok: status < 300, status, json: async () => { throw new Error('html'); } });
        try {
            const cases = [
                [json(200, {}), { ok: true }],
                [json(401, { detail: 'Bad credentials' }), { ok: false, message: 'That password is not correct.' }],
                [notJson(401), { ok: false, message: 'That password is not correct.' }],
                [json(403, { detail: 'Panel approval is turned off.' }),
                    { ok: false, message: 'Panel approval is turned off.' }],
                [json(409, { detail: '' }), { ok: false, message: 'This panel could not be approved. Try again.' }],
                [json(409, { detail: { code: 'x' } }),
                    { ok: false, message: 'This panel could not be approved. Try again.' }],
                [notJson(500), { ok: false, message: 'This panel could not be approved. Try again.' }],
                [new Error('offline'), { ok: false, message: "Can't reach the system. Try again." }],
            ];
            for (const [res, want] of cases) {
                const got = await claim(res);
                assert(JSON.stringify(got) === JSON.stringify(want),
                    `${res.status || res} answered ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
            }

            // Enter and the button both fire: one attempt while one is out.
            clearAccessOverlay();
            let claims = 0;
            let release;
            window.fetch = async () => {
                claims++;
                await new Promise((r) => { release = r; });
                return json(401, {});
            };
            app.access.showWaiting(PENDING_ANSWER);
            const form = document.querySelector('.panel-access-claim');
            const submit = form.querySelector('button.panel-access-submit');
            form.dispatchEvent(new window.Event('submit', { cancelable: true }));
            form.dispatchEvent(new window.Event('submit', { cancelable: true }));
            await Promise.resolve();
            assert(claims === 1, `one claim while one is out, got ${claims}`);
            assert(submit.disabled, 'the button is off while it is out');
            release();
            for (let i = 0; i < 8; i++) await new Promise((r) => setTimeout(r, 0));
            assert(!submit.disabled, 'and back once it answered');
        } finally {
            window.fetch = savedFetch;
            clearAccessOverlay();
        }
    },

    // A held button presses again on a timer until it is let go. Every way a
    // press can lose its release ends that timer: the pointer leaving, the
    // panel going to the background, the socket dropping, a new page, and the
    // overlay it sits on closing (which ends that overlay's holds only).
    hold_repeat_presses_until_let_go_and_stops_when_the_release_cannot_come() {
        const realSet = window.setInterval;
        const realClear = window.clearInterval;
        const realSetTimeout = window.setTimeout;
        const timers = new Map();
        let next = 0;
        window.setInterval = (fn) => { timers.set(++next, fn); return next; };
        window.clearInterval = (id) => { timers.delete(id); };
        const tick = () => [...timers.values()].forEach((fn) => fn());
        const held = (id) => el(id, 'button', {
            bindings: { do: { press: [{ action: 'macro', macro: 'm1', mode: 'hold_repeat', hold_repeat_ms: 50 }] } },
        });
        const pages = ['home', 'help'].map(startupPage);
        pages[0].elements.push(held('h1'));
        pages[0].layouts[0].placements.h1 = { x: 0, y: 0, w: 10, h: 10 };
        pages[1].page_type = 'overlay';
        pages[1].elements.push(held('h2'));
        pages[1].layouts[0].placements.h2 = { x: 0, y: 0, w: 10, h: 10 };
        const app = openingPanel(pages);
        const sent = [];
        const recordSends = () => {
            app.ws.send = (raw) => {
                const msg = JSON.parse(raw);
                sent.push(`${msg.type}:${msg.element_id || msg.page_id}`);
                if (msg.type === 'ui.page') app.handleMessage({ type: 'ui.navigate', page_id: msg.page_id });
            };
        };
        app.ws = { readyState: 1 };
        recordSends();
        const button = (id) => document.querySelector(`[data-element-id="${id}"]`);
        const press = (id) => button(id).dispatchEvent(new window.MouseEvent('mousedown', { bubbles: true, cancelable: true }));
        const letGo = () => window.dispatchEvent(new window.MouseEvent('mouseup', { bubbles: true }));
        try {
            press('h1');
            tick(); tick();
            assert(sent.join() === 'ui.press:h1,ui.press:h1,ui.press:h1',
                `a press, then one per tick while held, got ${sent.join()}`);
            button('h1').dispatchEvent(new window.MouseEvent('mouseup', { bubbles: true, cancelable: true }));
            tick();
            assert(sent.join() === 'ui.press:h1,ui.press:h1,ui.press:h1,ui.release:h1',
                `letting go stops it, got ${sent.join()}`);
            assert(timers.size === 0 && !('h1' in app.holdTimers), 'no timer left');

            press('h1');
            button('h1').dispatchEvent(new window.MouseEvent('mouseleave'));
            assert(timers.size === 0, 'the pointer leaving ends the hold');
            letGo();

            press('h1');
            Object.defineProperty(document, 'hidden', { value: true, configurable: true });
            document.dispatchEvent(new window.Event('visibilitychange'));
            delete document.hidden;
            assert(timers.size === 0, 'going to the background ends the hold');
            letGo();

            press('h1');
            document.dispatchEvent(new window.Event('visibilitychange'));
            assert(timers.size === 1, 'coming back to the front is not a release');
            app.renderCurrentPage();
            assert(timers.size === 0, 'a new page ends the hold');
            letGo();

            press('h1');
            app.navigateToPage('help');
            press('h2');
            assert(timers.size === 2, 'two buttons held, one under the overlay');
            app.dismissOverlay();
            assert(timers.size === 1 && !('h2' in app.holdTimers) && ('h1' in app.holdTimers),
                'closing the overlay ends its own hold and leaves the page underneath alone');
            letGo();

            window.WebSocket = FakeWS;
            app.connect();
            recordSends();
            press('h1');
            dropSocket(app, 1006);
            assert(timers.size === 0, 'a dropped socket ends the hold');
            letGo();
        } finally {
            window.setInterval = realSet;
            window.clearInterval = realClear;
            window.setTimeout = realSetTimeout;
            resetAfterDrop(app);
            app.dismissAllOverlays();
        }
    },

    // The ended screen is drawn once and ends every hold-repeat.
    remote_session_ended_is_drawn_once_and_ends_the_holds() {
        clearAccessOverlay();
        const rig = remoteRig(reply(200, '{}', true));
        const app = mkApp();
        const hold = window.setInterval(() => {}, 100000);
        try {
            app.holdTimers = { held: hold };
            app.access.showRemoteSessionEnded();
            assert(Object.keys(app.holdTimers).length === 0, 'every hold-repeat ends');
            app.connect();
            assert(rig.sockets === 0, 'the panel does not connect once its session is over');
            const overlay = document.getElementById('panel-access-overlay');
            overlay.querySelector('.panel-access-title').textContent = 'touched';
            app.access.showRemoteSessionEnded();
            assert(overlay.querySelector('.panel-access-title').textContent === 'touched',
                'a second call draws nothing');
            assert(document.querySelectorAll('#panel-access-overlay').length === 1, 'one screen');
        } finally {
            window.clearInterval(hold);
            clearAccessOverlay();
            rig.restore();
        }
    },

    // Every address the panel builds for its own server keeps the path it
    // was opened under, so it works through Remote Access as it does on the
    // system's own address. Read when it is asked, not when the panel starts.
    async every_server_address_follows_the_path_the_panel_was_opened_under() {
        const savedFetch = window.fetch;
        const savedWS = window.WebSocket;
        const seen = [];
        window.fetch = async (u) => {
            seen.push(String(u));
            return { ok: false, status: 404, json: async () => ({}) };
        };
        class UrlWS extends FakeWS { constructor(url) { super(); seen.push(String(url)); } }
        UrlWS.OPEN = 1;
        window.WebSocket = UrlWS;
        const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
        const addresses = async (app) => {
            seen.length = 0;
            app.uiSettings = { lock_enabled: true };
            app._pluginExtensions = {};
            await app._loadPluginExtensions();
            await app._fetchPluginExtToken('p 1');
            app.uiDef = { pages: [] };          // the designer's fetch draws nothing on its own
            app._fetchProjectAndRender();
            await Promise.resolve();
            app.connect();
            await app.lock.check('1234');
            await app.access.fetchAccess();
            await app.access.claimWithPassword('admin', 'x');
            app.theme.current = null; app.theme.inline = null;
            app.theme.apply({ theme_id: 'slate blue' });
            await app.access.probeRemoteSession();
            const built = [
                soundAddress(app, { url: '/api/x.mp3' }),
                soundAddress(app, { sound: 'chime 1' }),
                assetUrl('assets://a b.png'),
                panelModule('words.js').iconNode('play').querySelector('use').getAttribute('href'),
                app.renderCustomElement({ id: 'c', type: 'custom', custom_file: 'map/index.html' })
                    ._pluginIframe.getAttribute('src'),
                app.renderPluginElement({ id: 'p', type: 'plugin', plugin_id: 'clock', plugin_type: 'face' })
                    ._pluginIframe.getAttribute('src'),
            ];
            return seen.concat(built);
        };
        const want = (base) => [
            `${base}/api/plugins/extensions`,
            `${base}/api/plugins/p%201/ext-token`,
            `${base}/api/ui/resolved`,
            `ws://localhost:8080${base}/ws?client=panel&peers=named&namespaces=device,var,ui,system,plugin,isc`,
            `${base}/api/panel/unlock`,
            `${base}/api/panel/access?time_zone=${encodeURIComponent(zone)}`,
            `${base}/api/panel/access/claim`,
            `${base}/api/themes/slate%20blue?written=true`,
            `${base}/api/panel/access`,
            // A custom control's frame asks for its own file first, to say
            // so when it is missing (modules/frames.js, the file check).
            `${base}/api/projects/default/ui/map/index.html`,
            `${base}/api/x.mp3`,
            `${base}/api/plugins/audio_player/files/sounds/chime%201.mp3`,
            `${base}/api/projects/default/assets/a%20b.png`,
            `${base}/panel/icons.svg#play`,
            `${base}/api/projects/default/ui/map/index.html`,
            `${base}/api/plugins/clock/panel/face.html`,
        ];
        const realWarn = window.console.warn;
        window.console.warn = () => {};
        try {
            for (const [path, base] of [['/tunnel/t1/panel/', '/tunnel/t1'], ['/panel', ''],
                ['/tunnel/t1/panel/index.html?x=1', '/tunnel/t1']]) {
                const got = await atPath(path, async () => addresses(mkApp()));
                assert(JSON.stringify(got) === JSON.stringify(want(base)),
                    `under ${path}:\n got  ${JSON.stringify(got)}\n want ${JSON.stringify(want(base))}`);
            }
        } finally {
            window.console.warn = realWarn;
            window.fetch = savedFetch;
            window.WebSocket = savedWS;
            for (const id of ['c', 'p']) document.querySelectorAll(`[data-element-id="${id}"]`).forEach((n) => n.remove());
        }
    },

    // the band carries failures of things people did. A frame
    // with no source_type is the connection refusing a message before anything
    // was read off it, so it cannot name what failed; "Rate limit exceeded" in
    // front of a room is a fact about our protocol nobody there can act on.
    q139_a_connection_level_refusal_is_not_put_on_the_glass() {
        const app = mkApp();
        clearFailureBand();

        app.handleMessage({ type: 'error', message: 'Rate limit exceeded' });
        assert(!document.getElementById('panel-failure-message'),
            'the protocol keeps its complaints to the console');

        // And the rule is narrow: a refusal of something somebody pressed
        // still says so.
        app.handleMessage({
            type: 'error', source_type: 'ui.press', element_id: 'btn_on',
            message: 'Ceiling Projector is not connected.',
        });
        const band = document.getElementById('panel-failure-message');
        assert(band && band.classList.contains('visible')
            && band.textContent === 'Ceiling Projector is not connected.',
            `a named failure is still drawn, got "${band && band.textContent}"`);
    },

    // --- A theme override has to reach the page, not just the elements ------

    // Every built-in theme paints the page with `var(panel_bg)`, and that
    // reference is resolved in JS rather than by CSS. Resolved against the
    // theme's OWN variables it could never see the project's override, so the
    // page stayed the theme's colour while every element on it moved.
    theme_override_moves_the_page_background() {
        const app = mkApp();
        app.theme.inline = themeWithPageDefaults();
        try {
            renderProject(app, themedProject({ theme_overrides: { panel_bg: '#0e1216' } }));
            const surface = document.querySelector('#panel-root .panel-page');
            assert(surface.style.backgroundColor === 'rgb(14, 18, 22)',
                `the page paints the override, got ${surface.style.backgroundColor}`);
            assert(document.documentElement.style.getPropertyValue('--panel-bg') === '#0e1216',
                'the elements were already honouring it -- the page is what was not');
        } finally {
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    // Guards the guard: with nothing overridden the reference still resolves,
    // or the test above would pass against a build that had lost page_defaults
    // altogether and simply painted whatever it was handed.
    theme_with_no_override_paints_its_own_page_colour() {
        const app = mkApp();
        app.theme.inline = themeWithPageDefaults();
        try {
            renderProject(app, themedProject());
            const surface = document.querySelector('#panel-root .panel-page');
            assert(surface.style.backgroundColor === 'rgb(30, 42, 58)',
                `the theme's own panel_bg, got ${surface.style.backgroundColor}`);
        } finally {
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    // --- A saved theme changing on the server (themes.changed) -------------

    // The theme in hand is used again while the definition names it, so a
    // wall panel kept drawing a theme saved in the Theme Studio, or swapped
    // in with another project, until somebody reloaded it.
    async theme_change_fetches_the_theme_drawn_again() {
        const changed = { ...themeWithPageDefaults(), variables: { panel_bg: '#334455', accent: '#1976D2' } };
        const rig = remoteRig(reply(200, JSON.stringify(changed), true));
        const app = mkApp();
        app.theme.current = themeWithPageDefaults();
        try {
            renderProject(app, themedProject());
            app.theme.firstSettled = true;
            rig.fetched.length = 0;
            app.handleMessage({ type: 'themes.changed', theme_id: 'slate' });
            await rig.settle();
            assert(rig.fetched.length === 1 && rig.fetched[0].endsWith('/api/themes/slate?written=true'),
                `the theme drawn fetched once more, got ${JSON.stringify(rig.fetched)}`);
            const surface = document.querySelector('#panel-root .panel-page');
            assert(surface.style.backgroundColor === 'rgb(51, 68, 85)',
                `the page painted from the theme as saved, got ${surface.style.backgroundColor}`);
            assert(document.documentElement.style.getPropertyValue('--panel-bg') === '#334455',
                'the elements read the saved theme too');
        } finally {
            rig.restore();
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    // Every theme in the project may have changed (a replace of the whole
    // project): the frame names none, and the theme drawn is fetched again.
    async theme_change_naming_no_theme_fetches_the_theme_drawn_again() {
        const rig = remoteRig(reply(200, JSON.stringify(themeWithPageDefaults()), true));
        const app = mkApp();
        app.theme.current = themeWithPageDefaults();
        try {
            renderProject(app, themedProject());
            app.theme.firstSettled = true;
            rig.fetched.length = 0;
            app.handleMessage({ type: 'themes.changed' });
            await rig.settle();
            assert(rig.fetched.length === 1 && rig.fetched[0].endsWith('/api/themes/slate?written=true'),
                `the theme drawn fetched once more, got ${JSON.stringify(rig.fetched)}`);
        } finally {
            rig.restore();
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    async theme_change_of_another_theme_fetches_nothing() {
        const rig = remoteRig(reply(200, JSON.stringify(themeWithPageDefaults()), true));
        const app = mkApp();
        app.theme.current = themeWithPageDefaults();
        try {
            renderProject(app, themedProject());
            app.theme.firstSettled = true;
            rig.fetched.length = 0;
            app.handleMessage({ type: 'themes.changed', theme_id: 'other' });
            await rig.settle();
            assert(rig.fetched.length === 0, `nothing fetched, got ${JSON.stringify(rig.fetched)}`);
            assert(app.theme.current && app.theme.current.id === 'slate', 'the theme in hand is kept');
        } finally {
            rig.restore();
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    // The Theme Studio's preview draws the working copy it sends, which a
    // save of the same theme elsewhere must not take away mid-edit.
    async theme_change_keeps_the_studio_working_copy() {
        const rig = remoteRig(reply(200, JSON.stringify(themeWithPageDefaults()), true));
        const app = mkApp();
        const working = themeWithPageDefaults();
        app.theme.inline = working;
        try {
            renderProject(app, themedProject());
            app.theme.firstSettled = true;
            rig.fetched.length = 0;
            app.handleMessage({ type: 'themes.changed', theme_id: 'slate' });
            await rig.settle();
            assert(rig.fetched.length === 0, `nothing fetched, got ${JSON.stringify(rig.fetched)}`);
            assert(app.theme.inline === working, 'the working copy is kept');
        } finally {
            rig.restore();
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    // The Builder's canvas and Preview take their theme from the Builder.
    async theme_change_embedded_fetches_nothing() {
        const rig = remoteRig(reply(200, JSON.stringify(themeWithPageDefaults()), true));
        const app = mkApp();
        app.embedded = true;
        app.theme.current = themeWithPageDefaults();
        try {
            renderProject(app, themedProject());
            app.theme.firstSettled = true;
            rig.fetched.length = 0;
            app.handleMessage({ type: 'themes.changed', theme_id: 'slate' });
            await rig.settle();
            assert(rig.fetched.length === 0, `nothing fetched, got ${JSON.stringify(rig.fetched)}`);
            assert(app.theme.current && app.theme.current.id === 'slate', 'the theme in hand is kept');
        } finally {
            rig.restore();
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    // The first draw fetches the theme itself, and nothing is drawn before
    // the state is here: a frame before it fetches and draws nothing, even
    // with a theme in hand.
    async theme_change_before_the_first_draw_fetches_nothing() {
        const rig = remoteRig(reply(200, JSON.stringify(themeWithPageDefaults()), true));
        const app = mkApp();
        app.theme.current = themeWithPageDefaults();
        app.uiDef = themedProject().ui;
        let drawn = 0;
        app.renderCurrentPage = () => { drawn += 1; };
        try {
            app.handleMessage({ type: 'themes.changed', theme_id: 'slate' });
            await rig.settle();
            assert(rig.fetched.length === 0, `nothing fetched, got ${JSON.stringify(rig.fetched)}`);
            assert(drawn === 0, `nothing drawn, drew ${drawn} time(s)`);
        } finally {
            rig.restore();
        }
    },

    // The theme the project names was not there (the panel drew the
    // fallback) and is then imported under that id: the panel draws it.
    async theme_change_brings_a_theme_that_was_missing() {
        const rig = remoteRig(reply(404, '{}', true));
        const app = mkApp();
        try {
            renderProject(app, themedProject());
            app.theme.firstSettled = true;
            await rig.settle();
            assert(app.theme.current === null, 'the panel drew the fallback first');
            rig.answer = reply(200, JSON.stringify(themeWithPageDefaults()), true);
            rig.fetched.length = 0;
            app.handleMessage({ type: 'themes.changed', theme_id: 'slate' });
            await rig.settle();
            assert(rig.fetched.length === 1 && rig.fetched[0].endsWith('/api/themes/slate?written=true'),
                `the theme named fetched, got ${JSON.stringify(rig.fetched)}`);
            assert(app.theme.current && app.theme.current.id === 'slate', 'the imported theme is drawn');
        } finally {
            rig.restore();
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    // The Builder's canvas has no socket to hear themes.changed on: the
    // Builder's count of saved-theme changes rides on its editor messages,
    // and a new count lets the theme in hand go, so the next draw fetches it.
    async theme_saved_count_lets_the_canvas_fetch_the_theme_again() {
        const rig = remoteRig(reply(200, JSON.stringify(themeWithPageDefaults()), true));
        const app = mkApp();
        app.theme.current = themeWithPageDefaults();
        try {
            app._takeEditorView({ themesVersion: 0 });
            app._takeEditorView({ themesVersion: 0 });
            app._takeEditorView({ showGrid: true });
            assert(app.theme.current && app.theme.current.id === 'slate',
                'the first count, the same count and a message without one keep the theme');
            app._takeEditorView({ themesVersion: 1 });
            assert(app.theme.current === null, 'a new count lets it go');
            rig.fetched.length = 0;
            renderProject(app, themedProject());
            await rig.settle();
            assert(rig.fetched.length === 1 && rig.fetched[0].endsWith('/api/themes/slate?written=true'),
                `the next draw fetches the theme, got ${JSON.stringify(rig.fetched)}`);
            const working = themeWithPageDefaults();
            app.theme.inline = working;
            app._takeEditorView({ themesVersion: 2 });
            assert(app.theme.inline === working, 'the working copy stays');
        } finally {
            rig.restore();
            document.documentElement.style.removeProperty('--panel-bg');
        }
    },

    // Both ends of a page gradient go through the same resolver, so both have
    // to see the same variables -- and settings.accent_color is an override
    // too, applied after theme_overrides and on top of them.
    theme_page_defaults_references_read_one_set_of_variables() {
        const app = mkApp();
        app.theme.inline = themeWithPageDefaults({
            background_gradient: { from: 'var(panel_bg)', to: 'var(accent)', angle: 90 },
        });
        try {
            renderProject(app, themedProject({
                theme_overrides: { panel_bg: '#0e1216', accent: '#ff0000' },
                accent_color: '#00e676',
            }));
            const layer = document.querySelector('#panel-root .panel-page-bg-gradient');
            assert(layer, 'the page drew a gradient layer');
            const painted = layer.style.background || layer.style.backgroundImage;
            assert(painted.includes('#0e1216'),
                `the from end takes the override, got ${painted}`);
            assert(painted.includes('#00e676'),
                `accent_color outranks the theme_override, got ${painted}`);
        } finally {
            document.documentElement.style.removeProperty('--panel-bg');
            document.documentElement.style.removeProperty('--panel-accent');
        }
    },

    // --- a look that goes inactive lets go of its colours ------------------
    //
    // applyStyle writes only what it is given, so a look whose inactive half
    // names no colour used to leave the active colour standing: an input
    // picker showed several inputs lit at once, and a Blank All button stayed
    // orange after the screens were restored.

    look_with_no_inactive_colour_lets_go_of_the_active_one() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'blank', type: 'button', label: 'Blank All',
                bindings: { show: { look: {
                    key: 'var.blanked', condition: { equals: true },
                    style_active: { bg_color: '#ff9800', text_color: '#000000' },
                } } },
            }],
            placements: { blank: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'var.blanked': false };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="blank"]');
        app.state['var.blanked'] = true;
        app.evaluateAllBindings(['var.blanked']);
        assert(el.style.backgroundColor === 'rgb(255, 152, 0)',
            `blanked: lit, got ${el.style.backgroundColor}`);
        app.state['var.blanked'] = false;
        app.evaluateAllBindings(['var.blanked']);
        assert(el.style.backgroundColor === '',
            `restored: the orange is dropped, got "${el.style.backgroundColor}"`);
        assert(el.style.color === '',
            `restored: and so is the text colour, got "${el.style.color}"`);
    },

    input_picker_lights_only_the_current_input() {
        const app = mkApp();
        const input = (n) => ({
            id: `in${n}`, type: 'button', label: `Input ${n}`,
            bindings: { show: { look: {
                key: 'var.input', condition: { equals: n },
                style_active: { bg_color: '#4caf50' },
            } } },
        });
        const proj = project({
            elements: [input(1), input(2), input(3)],
            placements: {
                in1: { x: 5, y: 5, w: 20, h: 10 },
                in2: { x: 30, y: 5, w: 20, h: 10 },
                in3: { x: 55, y: 5, w: 20, h: 10 },
            },
        });
        app.state = { 'var.input': 1 };
        renderProject(app, proj);
        const lit = () => [1, 2, 3].filter(n =>
            app.root.querySelector(`[data-element-id="in${n}"]`).style.backgroundColor
                === 'rgb(76, 175, 80)');
        for (const n of [1, 2, 3, 1]) {
            app.state['var.input'] = n;
            app.evaluateAllBindings(['var.input']);
            const on = lit();
            assert(on.length === 1 && on[0] === n,
                `input ${n} selected: exactly it is lit, got [${on}]`);
        }
    },

    state_naming_no_colour_drops_the_last_states_colour_and_opacity() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'pwr', type: 'button', label: 'Power',
                bindings: { show: { look: {
                    key: 'device.proj.power', default_state: 'off',
                    states: {
                        on: { label: 'Power ON', bg_color: '#4caf50' },
                        warming: { label: 'Warming', bg_color: '#ff9800', opacity: 0.6 },
                        off: { label: 'Power OFF' },
                    },
                } } },
            }],
            placements: { pwr: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'device.proj.connected': true, 'device.proj.presence': 'online', 'device.proj.power': 'off' };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="pwr"]');
        const go = (v) => {
            app.state['device.proj.power'] = v;
            app.evaluateAllBindings(['device.proj.power']);
        };
        go('on');
        assert(el.style.backgroundColor === 'rgb(76, 175, 80)', `on: green, got ${el.style.backgroundColor}`);
        go('off');
        assert(el.style.backgroundColor === '', `off: no colour of its own, got "${el.style.backgroundColor}"`);
        go('warming');
        assert(el.style.opacity === '0.6', `warming: dimmed, got "${el.style.opacity}"`);
        go('off');
        assert(el.style.backgroundColor === '' && el.style.opacity === '',
            `off again: neither colour nor dimming stays, got "${el.style.backgroundColor}" / "${el.style.opacity}"`);
        go('standby');
        assert(el.style.backgroundColor === '' && el.textContent.includes('Power OFF'),
            `an unlisted value falls to the default state, clean, got "${el.style.backgroundColor}"`);
    },

    // Most element types take their theme colour inline rather than from CSS,
    // so letting go of a state's colour has to put the theme's back.
    themed_element_returns_to_its_theme_colour() {
        const app = mkApp();
        app.theme.elementDefaults = { camera_preset: { bg_color: '#2a2a4a', text_color: '#e0e0e0' } };
        const proj = project({
            elements: [{
                id: 'cam', type: 'camera_preset', label: 'Wide', preset_number: 1,
                bindings: { show: { look: {
                    key: 'var.preset', condition: { equals: 1 },
                    style_active: { bg_color: '#ff0000' },
                } } },
            }],
            placements: { cam: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'var.preset': 1 };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="cam"]');
        assert(el.style.backgroundColor === 'rgb(255, 0, 0)', `active: red, got ${el.style.backgroundColor}`);
        app.state['var.preset'] = 2;
        app.evaluateAllBindings(['var.preset']);
        assert(el.style.backgroundColor === 'rgb(42, 42, 74)',
            `inactive: back to the theme's colour, got ${el.style.backgroundColor}`);
    },

    label_look_lets_go_of_its_colour() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'st', type: 'label', text: 'Status',
                bindings: { show: { look: { key: 'var.s', states: {
                    alarm: { label: 'ALARM', text_color: '#ff0000', opacity: 0.5 },
                    ok: { label: 'OK' },
                } } } },
            }],
            placements: { st: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'var.s': 'alarm' };
        renderProject(app, proj);
        const el = app.root.querySelector('[data-element-id="st"]');
        assert(el.style.color === 'rgb(255, 0, 0)', `alarm: red, got ${el.style.color}`);
        app.state['var.s'] = 'ok';
        app.evaluateAllBindings(['var.s']);
        assert(el.style.color === '' && el.style.opacity === '',
            `ok: no colour or dimming left over, got "${el.style.color}" / "${el.style.opacity}"`);
    },

    // Which appearance a look picks for a state value, through every control
    // that has a look of its own. One table, five controls: the same value
    // must pick the same entry everywhere.
    look_picks_the_same_state_on_a_label() { checkLookTable('evaluateLabelLook', 'label'); },
    look_picks_the_same_state_on_an_image() { checkLookTable('evaluateImageLook', 'image'); },
    look_picks_the_same_state_on_a_page_nav() { checkLookTable('evaluateNavLook', 'page_nav'); },
    look_picks_the_same_state_on_a_container() { checkLookTable('evaluateGroupLook', 'group'); },
    look_picks_the_same_state_on_a_button() { checkLookTable('evaluateFeedback', 'button'); },

    // A device that cannot be reached claims no state: every look draws the
    // control's own look, whatever its key says. A page nav with no key has no
    // state to show and keeps the words it already had.
    a_look_shows_nothing_for_an_unreachable_device_or_a_missing_key() {
        const away = { key: 'device.amp.mute', default_state: 'off', states: { on: LOOK_ENTRIES.A, off: LOOK_ENTRIES.B } };
        const gone = { 'device.amp.connected': false, 'device.amp.presence': 'offline' };
        for (const [method, type] of [['evaluateLabelLook', 'label'], ['evaluateImageLook', 'image'],
            ['evaluateNavLook', 'page_nav'], ['evaluateGroupLook', 'group'], ['evaluateFeedback', 'button']]) {
            const r = runLook(method, type, away, 'on', { state: gone, live: true });
            assert(r.bg === LOOK_OWN_BG, `${type}, device away: its own colour, got ${r.bg}`);
            const live = runLook(method, type, away, 'on', { state: { 'device.amp.connected': true, 'device.amp.presence': 'online' }, live: true });
            assert(live.bg === LOOK_BG.A, `${type}, device back: the state's colour, got ${live.bg}`);
        }
        const keyless = { default_state: 'off', states: { on: LOOK_ENTRIES.A, off: LOOK_ENTRIES.B } };
        const r = runLook('evaluateNavLook', 'page_nav', keyless, undefined);
        assert(r.bg === LOOK_OWN_BG && r.text === 'Own' && r.path === null,
            `page nav, no key: its own look and words, nothing recorded, got ${JSON.stringify(r)}`);
    },

    // The two-state form's own words: a label or page nav takes label_active /
    // label_inactive whenever one is set, an empty one included; a button takes
    // one only when it has words, and otherwise the state's own label.
    two_state_words_on_a_label_page_nav_and_button() {
        const binding = {
            key: 'var.v', condition: { equals: 'on' },
            style_active: { label: 'Style on' }, style_inactive: { label: 'Style off' },
            label_active: 'Word on', label_inactive: '',
        };
        const run = (method, type, value) => {
            const r = runLook(method, type, binding, value);
            return [r.text, r.path];
        };
        const same = (got, want, what) => assert(JSON.stringify(got) === JSON.stringify(want),
            `${what}: want ${JSON.stringify(want)}, got ${JSON.stringify(got)}`);
        const word = (w) => ['bindings', 'show', 'look', w];
        same(run('evaluateLabelLook', 'label', 'on'), ['Word on', word('label_active')], 'label, on');
        same(run('evaluateLabelLook', 'label', 'off'), ['', word('label_inactive')], 'label, off');
        same(run('evaluateNavLook', 'page_nav', 'on'), ['Word on', word('label_active')], 'nav, on');
        same(run('evaluateNavLook', 'page_nav', 'off'), ['', word('label_inactive')], 'nav, off');
        same(run('evaluateFeedback', 'button', 'on'), ['Word on', word('label_active')], 'button, on');
        same(run('evaluateFeedback', 'button', 'off'),
            ['Style off', [...word('style_inactive'), 'label']], 'button, off');
        // A button whose own style carries its words, under a state that
        // names none: the words are its own style's.
        const plain = { key: 'var.v', condition: { equals: 'on' }, style_active: { bg_color: '#110000' } };
        const own = runLook('evaluateFeedback', 'button', plain, 'on', { ownStyle: { label: 'Styled' } });
        same([own.text, own.path], ['Styled', ['style', 'label']], 'button, words in its own style');
    },

    // applyStyle decides background-image on every call (the gradient, or
    // nothing), and a button's own image lives in the same property, so every
    // look or toggle pass used to wipe it.
    looks_and_toggles_keep_the_buttons_own_image() {
        const PIXEL = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
        const mount = (def, state) => {
            const app = mkApp();
            renderProject(app, project({
                elements: [def], placements: { [def.id]: { x: 5, y: 5, w: 20, h: 10 } },
            }));
            app.state = state;
            app.evaluateAllBindings(Object.keys(state));
            return { app, el: app.root.querySelector(`[data-element-id="${def.id}"]`) };
        };
        const flip = (app, key, value) => {
            app.state[key] = value;
            app.evaluateAllBindings([key]);
        };
        const base = { type: 'button', label: 'Cam', display_mode: 'image_text', button_image: PIXEL };
        const look = { key: 'var.s', default_state: 'off', states: {
            on: { label: 'ON', bg_color: '#ff0000' }, off: { label: 'OFF' } } };
        const toggle = { do: { press: [{ action: 'state.set', key: 'var.on', value: true,
            mode: 'toggle', toggle_key: 'var.on', toggle_value: true }] } };

        let m = mount({ id: 'a', ...base, bindings: { show: { look } } }, { 'var.s': 'off' });
        flip(m.app, 'var.s', 'on');
        assert(m.el.style.backgroundImage.includes('url('), `look on: image kept, got "${m.el.style.backgroundImage}"`);
        flip(m.app, 'var.s', 'off');
        assert(m.el.style.backgroundImage.includes('url('), `look off: image kept, got "${m.el.style.backgroundImage}"`);

        m = mount({ id: 'b', ...base, bindings: toggle }, { 'var.on': false });
        flip(m.app, 'var.on', true);
        assert(m.el.style.backgroundImage.includes('url('), `toggle on: image kept, got "${m.el.style.backgroundImage}"`);
        flip(m.app, 'var.on', false);
        assert(m.el.style.backgroundImage.includes('url('), `toggle off: image kept, got "${m.el.style.backgroundImage}"`);

        m = mount({ id: 'c', ...base, frameless: true, bindings: toggle }, { 'var.on': false });
        flip(m.app, 'var.on', true);
        assert(m.el.style.backgroundImage.includes('url('),
            `frameless toggle: image kept, got "${m.el.style.backgroundImage}"`);

        m = mount({ id: 'd', ...base, style: { background_gradient: { from: '#e74c3c', to: '#8e44ad', angle: 180 } },
            bindings: { show: { look } } }, { 'var.s': 'off' });
        flip(m.app, 'var.s', 'on');
        const both = m.el.style.backgroundImage;
        assert(both.includes('url(') && both.includes('linear-gradient'),
            `gradient and image both survive a look, got "${both}"`);

        // A masked image is drawn as a coloured layer; with no state colour it
        // must take the text colour, not go transparent.
        m = mount({ id: 'e', ...base, display_mode: 'image', image_blend_mode: 'mask', bindings: toggle },
            { 'var.on': true });
        flip(m.app, 'var.on', false);
        const layer = m.el.querySelector('.panel-button-image-layer');
        assert(layer, 'masked toggle off: the image layer is still there');
        assert(layer.style.backgroundColor !== '',
            `masked toggle off: the layer keeps a fill, got "${layer.style.backgroundColor}"`);
    },

    // --- clearing a ui.<id>.* override hands the element back to its look ---
    //
    // What came back used to be a snapshot of the element as the panel first
    // drew it, so a Blank All button lit orange by its look, coloured by a
    // script, then uncoloured, went back to the grey it had before the
    // screens were blanked.

    cleared_override_returns_to_what_the_look_shows_now() {
        const app = mkApp();
        const proj = project({
            elements: [{
                id: 'blank', type: 'button', label: 'Blank All',
                bindings: { show: { look: {
                    key: 'var.blanked', condition: { equals: true },
                    style_active: { bg_color: '#ff9800', text_color: '#000000' },
                    label_active: 'Blanked',
                } } },
            }],
            placements: { blank: { x: 5, y: 5, w: 20, h: 10 } },
        });
        app.state = { 'var.blanked': false };
        renderProject(app, proj);
        app.evaluateAllBindings();
        const el = app.root.querySelector('[data-element-id="blank"]');
        const set = (key, value) => {
            if (value === undefined) delete app.state[key]; else app.state[key] = value;
            app.evaluateAllBindings([key]);
        };
        const ORANGE = 'rgb(255, 152, 0)';

        set('var.blanked', true);
        assert(el.style.backgroundColor === ORANGE, `blanked: lit, got ${el.style.backgroundColor}`);
        set('ui.blank.bg_color', '#ff0000');
        set('ui.blank.text_color', '#ffffff');
        set('ui.blank.label', 'Busy');
        assert(el.style.backgroundColor === 'rgb(255, 0, 0)', `override: red, got ${el.style.backgroundColor}`);
        set('ui.blank.bg_color', undefined);
        assert(el.style.backgroundColor === ORANGE,
            `override cleared: back to the look's orange, got "${el.style.backgroundColor}"`);
        assert(el.style.color === 'rgb(255, 255, 255)',
            `the text colour override still set is still drawn, got "${el.style.color}"`);
        assert(el.textContent.includes('Busy'),
            `the label override still set is still drawn, got "${el.textContent}"`);
        set('ui.blank.text_color', undefined);
        set('ui.blank.label', undefined);
        assert(el.style.color === 'rgb(0, 0, 0)',
            `text colour cleared: the look's black, got "${el.style.color}"`);
        assert(el.textContent.includes('Blanked'),
            `label cleared: the look's word, got "${el.textContent}"`);

        // The look moves while the override covers it: what comes back is
        // where the look is now, not where it was when the override was set.
        set('ui.blank.bg_color', '#ff0000');
        set('var.blanked', false);
        assert(el.style.backgroundColor === 'rgb(255, 0, 0)',
            `the override outranks the look, got ${el.style.backgroundColor}`);
        set('ui.blank.bg_color', undefined);
        assert(el.style.backgroundColor === '',
            `override cleared after restore: no colour of its own, got "${el.style.backgroundColor}"`);
        assert(el.textContent.includes('Blank All'),
            `and its own label, got "${el.textContent}"`);
    },

    // --- a PIN pad shows a dot per digit, and sends the digits ---------------

    masked_keypad_draws_dots_and_sends_the_digits() {
        const mount = (extra) => {
            const app = mkApp();
            const sent = [];
            app.send = (m) => sent.push(m);
            renderProject(app, project({
                elements: [Object.assign({ id: 'pin', type: 'keypad', label: 'PIN', digits: 4 }, extra)],
                placements: { pin: { x: 5, y: 5, w: 25, h: 60 } },
            }));
            const el = app.root.querySelector('[data-element-id="pin"]');
            const press = (k) => [...el.querySelectorAll('.keypad-key')]
                .find(b => b.getAttribute('aria-label') === k).click();
            return { el, sent, press, display: () => el.querySelector('.keypad-display').textContent };
        };

        let m = mount({ mask_display: true });
        for (const k of ['Key 1', 'Key 2', 'Key 3']) m.press(k);
        assert(m.display() === '•••',
            `masked: a dot per digit, got "${m.display()}"`);
        m.press('Clear');
        assert(m.display() === '', `masked: Clear empties it, got "${m.display()}"`);
        for (const k of ['Key 4', 'Key 2']) m.press(k);
        m.press('Enter');
        const submit = m.sent.find(s => s.type === 'ui.submit');
        assert(submit && submit.value === '42',
            `masked: the digits are what is sent, got ${JSON.stringify(m.sent)}`);
        assert(m.display() === '', `masked: empty after sending, got "${m.display()}"`);

        m = mount({});
        for (const k of ['Key 1', 'Key 2']) m.press(k);
        assert(m.display() === '12', `not masked: the digits, got "${m.display()}"`);
    },

    // --- every control takes a macro's overrides, and gives them back --------
    //
    // The picker offers ui.<id>.* for every control on every page, and the
    // panel answered them on ten of the nineteen types. On the captioned ones
    // it did answer, a label override added its words beside the caption, and
    // clearing it left the caption drawn twice.

    every_control_takes_its_overrides_and_gives_them_back() {
        const defs = [
            { type: 'button', label: 'Cap' }, { type: 'label', text: 'Cap' },
            { type: 'status_led', label: 'Cap' }, { type: 'slider', label: 'Cap' },
            { type: 'page_nav', label: 'Cap', target_page: 'main' },
            { type: 'select', label: 'Cap', options: [{ label: 'A', value: 'a' }] },
            { type: 'text_input', label: 'Cap' }, { type: 'image', label: 'Cap' },
            { type: 'camera_preset', label: 'Cap', preset_number: 1 },
            { type: 'list', label: 'Cap', items: [{ label: 'Row', value: 'r' }] },
            { type: 'matrix', label: 'Cap' }, { type: 'gauge', label: 'Cap' },
            { type: 'level_meter', label: 'Cap' }, { type: 'fader', label: 'Cap' },
            { type: 'group', label: 'Cap' }, { type: 'clock' }, { type: 'keypad', label: 'Cap' },
            { type: 'plugin', label: 'Cap' }, { type: 'custom', label: 'Cap' },
        ];
        // A control with no words of its own for the label override to replace.
        const wordless = new Set(['image', 'clock', 'plugin', 'custom']);
        const text = (el) => el.textContent.replace(/\s+/g, ' ').trim();
        for (const d of defs) {
            const app = mkApp();
            const id = `x_${d.type}`;
            renderProject(app, project({
                elements: [Object.assign({ id }, d)],
                placements: { [id]: { x: 5, y: 5, w: 30, h: 30 } },
            }));
            app.state = {};
            app.evaluateAllBindings();
            const el = app.root.querySelector(`[data-element-id="${id}"]`);
            const keys = ['bg_color', 'visible', 'label'].map(k => `ui.${id}.${k}`);
            const before = { bg: el.style.backgroundColor, display: el.style.display, words: text(el) };

            app.state[keys[0]] = '#ff0000';
            app.state[keys[1]] = false;
            app.state[keys[2]] = 'OVR';
            app.evaluateAllBindings(keys);
            assert(el.style.backgroundColor === 'rgb(255, 0, 0)',
                `${d.type}: the colour override is drawn, got "${el.style.backgroundColor}"`);
            assert(el.style.display === 'none', `${d.type}: the visible override hides it`);
            if (wordless.has(d.type)) {
                assert(text(el) === before.words,
                    `${d.type}: no words to replace, so none are added, got "${text(el)}"`);
            } else {
                assert(text(el).includes('OVR') && !text(el).includes('Cap'),
                    `${d.type}: the label override replaces its words, got "${text(el)}"`);
            }

            for (const k of keys) delete app.state[k];
            app.evaluateAllBindings(keys);
            assert(el.style.backgroundColor === before.bg && el.style.display === before.display,
                `${d.type}: cleared, its own colour and display come back, got "${el.style.backgroundColor}" / "${el.style.display}"`);
            assert(text(el) === before.words,
                `${d.type}: cleared, its own words come back once, got "${text(el)}" for "${before.words}"`);
        }
    },

    // A control with an icon keeps its words in a span beside it, and a label
    // drawn as rich text keeps some of them in <strong> and <em>. Clearing a
    // label override read only the text sitting directly in the control, so
    // the button came back as an icon with no words and the label lost its
    // bold run.
    a_cleared_label_override_gives_back_the_words_it_covered() {
        const defs = [
            { id: 'icon_left', type: 'button', label: 'Power', icon: 'power' },
            { id: 'icon_right', type: 'button', label: 'Next', icon: 'arrow-right', icon_position: 'right' },
            { id: 'icon_top', type: 'button', label: 'Mute', icon: 'volume-x', icon_position: 'top' },
            { id: 'nav', type: 'page_nav', label: 'Home', target_page: 'main', icon: 'house' },
            { id: 'cam', type: 'camera_preset', label: 'Wide', preset_number: 2, icon: 'camera' },
            { id: 'rich', type: 'label', text: '**Room** is *ready*', style: { white_space: 'pre-wrap' } },
        ];
        const text = (el) => el.textContent.replace(/\s+/g, ' ').trim();
        for (const d of defs) {
            const app = mkApp();
            renderProject(app, project({
                elements: [d],
                placements: { [d.id]: { x: 5, y: 5, w: 30, h: 30 } },
            }));
            app.state = {};
            app.evaluateAllBindings();
            const el = app.root.querySelector(`[data-element-id="${d.id}"]`);
            const drawn = el.innerHTML;
            // Where the icon sits against the words; bold and italic runs are words.
            const order = () => [...el.children].filter(c => !['STRONG', 'EM'].includes(c.tagName))
                .map(c => c.tagName.toLowerCase()).join(',');
            const layout = order();
            const key = `ui.${d.id}.label`;

            app.state[key] = 'OVR';
            app.evaluateAllBindings([key]);
            assert(text(el) === 'OVR', `${d.id}: the override is all the words, got "${text(el)}"`);
            assert(order() === layout,
                `${d.id}: the icon stays where it was drawn, got [${order()}] for [${layout}]`);

            delete app.state[key];
            app.evaluateAllBindings([key]);
            assert(el.innerHTML === drawn,
                `${d.id}: cleared, it draws what it drew before, got ${el.innerHTML} for ${drawn}`);
        }
    },

    // The unavailable mark is styled on the control's box (.panel-element), so
    // a mark on the part a binding draws into (an LED's dot, a slider's track,
    // a dropdown's list) was never drawn.
    the_unavailable_mark_goes_on_the_control_itself() {
        const app = mkApp();
        renderProject(app, project({
            elements: [
                { id: 'led', type: 'status_led', label: 'LED',
                    bindings: { show: { look: { key: 'device.d.power', states: { on: { color: '#4caf50' } } } } } },
                { id: 'sld', type: 'slider', label: 'Volume',
                    bindings: { show: { value: { key: 'device.d.volume' } } } },
                { id: 'sel', type: 'select', label: 'Input', options: [{ label: 'A', value: 'a' }],
                    bindings: { show: { value: { key: 'device.d.input' } } } },
                { id: 'txt', type: 'text_input', label: 'Title',
                    bindings: { show: { value: { key: 'device.d.title' } } } },
                { id: 'cam', type: 'camera_preset', label: 'Wide', preset_number: 1,
                    action_devices: ['d'],
                    bindings: { do: { press: [{ action: 'device.command', device: 'd', command: 'recall' }] } } },
            ],
            placements: {
                led: { x: 5, y: 5, w: 20, h: 10 }, sld: { x: 30, y: 5, w: 30, h: 10 },
                sel: { x: 5, y: 30, w: 30, h: 10 }, txt: { x: 5, y: 55, w: 30, h: 10 },
                cam: { x: 40, y: 30, w: 20, h: 10 },
            },
        }));
        app.state = { 'device.d.connected': false, 'device.d.presence': 'offline', 'device.d.volume': 40, 'device.d.input': 'a',
            'device.d.title': 'Lecture' };
        app.evaluateAllBindings();
        const box = (id) => app.root.querySelector(`[data-element-id="${id}"]`);
        for (const id of ['led', 'sld', 'sel', 'txt']) {
            assert(box(id).classList.contains('device-offline'),
                `${id}: the reading mark is on the control, got "${box(id).className}"`);
        }
        assert(box('cam').classList.contains('action-offline'),
            `cam: a preset whose camera is away is marked, got "${box('cam').className}"`);
        app.state['device.d.connected'] = true; app.state['device.d.presence'] = 'online';
        app.evaluateAllBindings(['device.d.connected', 'device.d.presence']);
        for (const id of ['led', 'sld', 'sel', 'txt', 'cam']) {
            assert(!box(id).classList.contains('device-offline') && !box(id).classList.contains('action-offline'),
                `${id}: back, and unmarked, got "${box(id).className}"`);
        }
    },

    // Preview draws the Builder's copy of the page, which never carries
    // action_devices: only the server's resolved definition does. So Preview
    // takes them from the ui.definition the socket brings, by element id, and
    // the button and the camera preset are marked as /panel marks them.
    preview_marks_a_press_the_server_says_cannot_land() {
        const app = mkApp();
        app.embedded = true;
        app.editMode = false;
        const press = { do: { press: [{ action: 'device.command', device: 'd', command: 'on' }] } };
        const builderCopy = project({
            elements: [
                { id: 'btn', type: 'button', label: 'Display On', bindings: press },
                { id: 'cam', type: 'camera_preset', label: 'Wide', preset_number: 1, bindings: press },
                { id: 'lbl', type: 'label', text: 'Room' },
            ],
            placements: {
                btn: { x: 5, y: 5, w: 20, h: 10 }, cam: { x: 30, y: 5, w: 20, h: 10 },
                lbl: { x: 5, y: 30, w: 20, h: 10 },
            },
        });
        renderProject(app, builderCopy);
        app.state = { 'device.d.connected': false, 'device.d.presence': 'offline' };
        app.evaluateAllBindings();
        const box = (id) => app.root.querySelector(`[data-element-id="${id}"]`);
        assert(!box('btn').classList.contains('action-offline'),
            'nothing is known about the press before the server says');

        const served = (ids) => {
            const ui = JSON.parse(JSON.stringify(builderCopy.ui));
            for (const element of ui.pages[0].elements) {
                if (ids.includes(element.id)) element.action_devices = ['d'];
            }
            return ui;
        };
        app.handleMessage({ type: 'ui.definition', ui: served(['btn', 'cam']) });
        assert(app.uiDef === builderCopy.ui, "the Builder's copy is still the page drawn");
        for (const id of ['btn', 'cam']) {
            assert(box(id).classList.contains('action-offline'),
                `${id}: marked as soon as the server's definition arrives, got "${box(id).className}"`);
        }
        assert(!box('lbl').classList.contains('action-offline'), 'a label reaches nothing');

        app.state['device.d.connected'] = true; app.state['device.d.presence'] = 'online';
        app.evaluateAllBindings(['device.d.connected', 'device.d.presence']);
        assert(!box('btn').classList.contains('action-offline'), 'the device is back: unmarked');

        // The press is re-pointed in the Builder and saved: the next
        // definition says the button reaches nothing, and its mark goes.
        app.state['device.d.connected'] = false; app.state['device.d.presence'] = 'offline';
        app.evaluateAllBindings(['device.d.connected', 'device.d.presence']);
        assert(box('btn').classList.contains('action-offline'), 'marked again');
        app.handleMessage({ type: 'ui.definition', ui: served(['cam']) });
        assert(!box('btn').classList.contains('action-offline'),
            `a button that now reaches nothing loses its mark, got "${box('btn').className}"`);
        assert(box('cam').classList.contains('action-offline'), 'the preset keeps its mark');
    },

    // The design canvas never marks a control (its handles and artwork stay
    // visible), whatever reaches it.
    the_design_canvas_takes_no_press_marks_from_the_server() {
        const app = mkApp();
        app.embedded = true;
        app.editMode = true;
        const builderCopy = project({
            elements: [{ id: 'btn', type: 'button', label: 'Display On',
                bindings: { do: { press: [{ action: 'device.command', device: 'd', command: 'on' }] } } }],
            placements: { btn: { x: 5, y: 5, w: 20, h: 10 } },
        });
        renderProject(app, builderCopy);
        app.state = { 'device.d.connected': false, 'device.d.presence': 'offline' };
        const ui = JSON.parse(JSON.stringify(builderCopy.ui));
        ui.pages[0].elements[0].action_devices = ['d'];
        app.handleMessage({ type: 'ui.definition', ui });
        app.evaluateAllBindings();
        const btn = app.root.querySelector('[data-element-id="btn"]');
        assert(!btn.classList.contains('action-offline'), `the canvas is unmarked, got "${btn.className}"`);
        assert(!app.availability.servedActionDevices, 'the canvas keeps nothing from the server');
    },

    // A signage player or a dashboard card that frames /panel gets an ordinary
    // panel. Only the Programmer's Preview and design canvas, which mark the
    // URL they open, are embedded (a preview socket, the Builder's definition).
    only_the_programmers_frames_are_embedded() {
        const previousUrl = window.location.href;
        // jsdom keeps `parent` on the window itself: put back exactly that.
        const ownParent = Object.getOwnPropertyDescriptor(window, 'parent');
        const opened = (framed, query) => {
            if (framed) {
                Object.defineProperty(window, 'parent', { value: { postMessage() {} }, configurable: true });
            }
            window.history.replaceState({}, '', '/panel/' + query);
            try {
                return mkApp();
            } finally {
                window.history.replaceState({}, '', previousUrl);
                if (framed) {
                    if (ownParent) Object.defineProperty(window, 'parent', ownParent);
                    else delete window.parent;
                }
            }
        };
        assert(!opened(true, '').embedded, 'a page framing /panel gets a panel');
        assert(!opened(true, '?page=main').embedded, 'a page link alone is a panel');
        assert(opened(true, '?preview=1&page=main').embedded, 'the Builder Preview is embedded');
        assert(opened(true, '?preview=1&page=main&edit=1').embedded, 'the design canvas is embedded');
        assert(opened(true, '?page=main&edit=1').embedded, 'a preview frame is embedded');
        assert(!opened(false, '?preview=1').embedded, 'a tab is never embedded');
        assert(window.parent === window, 'the harness window is its own parent again');
    },

    // Simulation stays on through a restart until somebody stops it, so the
    // panel marks it in a corner while the devices are on simulators.
    simulation_tag_shows_while_the_devices_are_simulated() {
        const shown = () => {
            const tag = document.getElementById('simulation-tag');
            return !!tag && tag.classList.contains('visible')
                && window.getComputedStyle(tag).display !== 'none';
        };
        const old = document.getElementById('simulation-tag');
        if (old) old.remove();
        const app = mkApp();
        app.handleMessage({ type: 'state.snapshot', state: {} });
        assert(!shown(), 'no tag while nothing is simulated');
        app.handleMessage({ type: 'state.update', changes: { 'system.simulation_active': true } });
        assert(shown(), 'the tag appears when simulation starts');
        const tag = document.getElementById('simulation-tag');
        assert(tag.textContent === 'Simulated', `tag reads "${tag.textContent}"`);
        assert(window.getComputedStyle(tag).pointerEvents === 'none',
            'a tap goes through the tag to the control under it');
        app.handleMessage({ type: 'state.update', changes: { 'system.simulation_active': false } });
        assert(!shown(), 'the tag goes when simulation stops');
        app.handleMessage({ type: 'state.snapshot', state: { 'system.simulation_active': true } });
        assert(shown(), 'a reconnect snapshot of a simulating system draws it');
        app.handleMessage({ type: 'state.delete', keys: ['system.simulation_active'] });
        assert(!shown(), 'a deleted key is not simulating');
        document.getElementById('simulation-tag').remove();
    },

    simulation_tag_is_never_drawn_in_the_ide_preview() {
        const old = document.getElementById('simulation-tag');
        if (old) old.remove();
        const previousUrl = window.location.href;
        const ownParent = Object.getOwnPropertyDescriptor(window, 'parent');
        Object.defineProperty(window, 'parent', { value: { postMessage() {} }, configurable: true });
        window.history.replaceState({}, '', '/panel/?preview=1&page=main');
        let app;
        try {
            app = mkApp();
        } finally {
            window.history.replaceState({}, '', previousUrl);
            if (ownParent) Object.defineProperty(window, 'parent', ownParent);
            else delete window.parent;
        }
        assert(app.embedded, 'the harness built an embedded preview');
        app.handleMessage({ type: 'state.snapshot', state: { 'system.simulation_active': true } });
        assert(!document.getElementById('simulation-tag'), 'the IDE says it in its own bar');
    },

    // The panel being tried out in the Programmer (modules/tryout.js): each case
    // comes through the door a real one does, so it follows the project's
    // switches, and nothing is sent anywhere.
    async tried_out_panel_shows_each_case_and_sends_nothing() {
        const page = { elements: [
            { id: 'go', type: 'button', label: 'On', bindings: { do: { press: [{ action: 'macro', macro: 'on' }] } } },
            { id: 'vol', type: 'slider', label: 'Volume', min: 0, max: 100, bindings: {
                show: { value: { key: 'device.amp.level' } }, do: { change: [{ action: 'device.command', device: 'amp', command: 'level' }] } } },
        ] };
        const tried = triedOut();
        const node = (id) => document.querySelector(`[data-element-id="${id}"]`);
        const show = (showAs, settings = {}, state = { 'device.amp.level': 40 }) => {
            const proj = project(page);
            proj.ui.settings = { ...proj.ui.settings, ...settings };
            tried.app._takeEditorProject({ project: proj, pageId: 'main', demoState: state, showAs });
        };
        try {
            assert(tried.app.tryout, 'the frame is being tried out');
            tried.app._setupEditModeListener = () => {}; // it would outlive this scenario
            await tried.app.start();
            show('normal');
            assert(!node('go').classList.contains('macro-busy'), 'nothing runs at first');
            assert(!document.body.classList.contains('panel-offline'), 'and it is connected');

            show('macro_running');
            assert(node('go').classList.contains('macro-busy'), 'the button that runs a macro is busy');
            assert(tried.app.state['system.macro.on.running'] === true, 'and the macro keys say so');
            assert(!node('go').hasAttribute('data-macro-look'), 'with the look the project has: the pulse');
            show('macro_running', { auto_macro_running: 'wheel' });
            assert(node('go').getAttribute('data-macro-look') === 'wheel', 'a draft setting is what is shown');
            show('normal');
            assert(!node('go').classList.contains('macro-busy'), 'the next case ends it');

            show('offline_cover');
            assert(document.body.classList.contains('panel-offline'), 'the connection is lost');
            assert(tried.app.state['system.panel_connected'] === false, 'and its key says so');
            show('normal');
            assert(!document.body.classList.contains('panel-offline'), 'and it is back');

            show('error_messages');
            const band = () => document.getElementById('panel-failure-message');
            assert(band().classList.contains('visible') && /projector/.test(band().textContent), 'the failure message is up');
            show('error_messages', { show_error_messages: false });
            assert(!band().classList.contains('visible'), 'turned off, it comes down at once');
            show('error_messages');
            show('normal');
            assert(!band().classList.contains('visible'), 'and the next case takes it down');

            show('command_refused');
            assert(tried.app.send({ type: 'ui.change', element_id: 'vol', value: 80 }) === true, 'a press is taken');
            await new Promise((r) => setTimeout(r, 650));
            assert(node('vol').classList.contains('command-refused'), 'and refused a moment later');
            assert(!tried.app.ws, 'no socket was opened');
            const asked = tried.fetched.filter((url) => !url.includes('/api/themes/'));
            assert(asked.length === 0, `only the theme was asked for, got ${asked}`);
            assert(tried.app.lock ? !document.querySelector('.lock-overlay.visible') : true, 'and it is not locked');
        } finally {
            show('normal');
            tried.done();
        }
    },

    only_a_builder_frame_can_be_tried_out() {
        const { isTryout } = panelModule('tryout.js');
        const asked = new URLSearchParams('preview=1&tryout=1');
        assert(isTryout(asked, true), 'the Programmer frame that asks');
        assert(!isTryout(asked, false), 'never a panel in a space');
        assert(!isTryout(new URLSearchParams('preview=1'), true), 'nor the live Preview');
    },

    // --- what a style writes onto a node, branch by branch -----------------
    //
    // Pinned as the panel draws today, value and order (the style attribute
    // is compared whole, so a write that moves or goes missing fails here).
    // jsdom keeps every value below except a multi-layer background-position
    // and the -webkit- mask longhands; tests/e2e/test_button_background_layers.py
    // reads those in Chromium.

    paint_writes_each_style_key_as_it_does_today() {
        const rows = {
            nothing: null,
            empty: {},
            flat: { bg_color: '#111111' },
            gradient_default_angle: { background_gradient: { from: '#ff0000', to: '#0000ff' } },
            gradient_angle_zero: { background_gradient: { from: '#ff0000', to: '#0000ff', angle: 0 } },
            gradient_angle_text_reads_180: { background_gradient: { from: '#ff0000', to: '#0000ff', angle: 'abc' } },
            gradient_angle_45_with_colour: { bg_color: '#222222', background_gradient: { from: '#ff0000', to: '#0000ff', angle: 45 } },
            gradient_needs_both_stops: { bg_color: '#333333', background_gradient: { from: '#ff0000' } },
            gradient_stops_sanitized: { background_gradient: { from: 'red; color: blue', to: 'url(x)' } },
            picture_over_gradient: { background_gradient: { from: '#ff0000', to: '#0000ff' },
                background_image: 'assets://a b.png', background_size: 'stretch', background_position: 'top' },
            picture_alone: { background_image: '/x.png' },
            picture_contain_left: { background_image: '/x.png', background_size: 'contain', background_position: 'left' },
            picture_opacity_text_reads_whole: { background_image: '/x.png', background_opacity: 'abc' },
            text: { text_color: '#00ff00', font_size: 1.2, font_weight: 700, border_radius: 0 },
            zeros_skipped: { font_size: 0, letter_spacing: 0, border_width: 0, font_weight: 0, line_height: 0 },
            zeros_written: { border_radius: 0, opacity: 0, transition_duration: 0, margin: 0, padding: 0 },
            align_left_top: { text_align: 'left', vertical_align: 'top' },
            align_right_bottom: { text_align: 'right', vertical_align: 'bottom' },
            align_unknown: { text_align: 'justify', vertical_align: 'middle' },
            align_center: { text_align: 'center', vertical_align: 'center' },
            border_default_style: { border_width: 0.2 },
            border_full: { border_width: 0.3, border_style: 'dashed', border_color: '#abcdef' },
            border_colour_alone_ignored: { border_color: '#abcdef' },
            shadow_none: { box_shadow: 'none' },
            shadow_sm: { box_shadow: 'sm' },
            shadow_md: { box_shadow: 'md' },
            shadow_lg: { box_shadow: 'lg' },
            shadow_inset: { box_shadow: 'inset' },
            shadow_glow_default: { box_shadow: 'glow' },
            shadow_glow_text_colour: { box_shadow: 'glow', text_color: '#ff00ff' },
            shadow_custom: { box_shadow: '1px 2px 3px red' },
            margin_all: { margin: 1 },
            margin_all_vertical: { margin: 1, margin_vertical: 2 },
            margin_all_horizontal: { margin: 1, margin_horizontal: 3 },
            margin_vertical: { margin_vertical: 2 },
            margin_horizontal: { margin_horizontal: 3 },
            margin_both_sides: { margin_vertical: 2, margin_horizontal: 3 },
            padding_all: { padding: 1 },
            padding_all_vertical: { padding: 1, padding_vertical: 2 },
            padding_all_horizontal: { padding: 1, padding_horizontal: 3 },
            padding_vertical: { padding_vertical: 2 },
            padding_horizontal: { padding_horizontal: 3 },
            padding_both_sides: { padding_vertical: 2, padding_horizontal: 3 },
            typography: { text_transform: 'uppercase', letter_spacing: 0.1, line_height: 1.3,
                white_space: 'pre-wrap', transition_duration: 250, overflow: 'hidden', opacity: 0.4 },
            accents: { accent_color: '#123456', track_color: '#654321' },
            // Every key at once, so the order they are written in is pinned too.
            every_key: { bg_color: '#111111', background_gradient: { from: '#ff0000', to: '#0000ff', angle: 90 },
                background_image: '/x.png', text_color: '#222222', font_size: 1, font_weight: 600,
                border_radius: 0.5, text_align: 'right', vertical_align: 'top', border_width: 0.1,
                border_style: 'dotted', border_color: '#333333', box_shadow: 'md', margin: 1,
                margin_vertical: 0, padding_horizontal: 2, text_transform: 'lowercase', letter_spacing: 0.2,
                line_height: 1.1, white_space: 'nowrap', transition_duration: 100, overflow: 'auto',
                opacity: 0.9, accent_color: '#444444', track_color: '#555555' },
        };
        const expected = PAINT_PINS.style;
        const got = {};
        for (const [name, style] of Object.entries(rows)) {
            const node = document.createElement('div');
            paintStyle(node, style);
            got[name] = node.getAttribute('style');
        }
        comparePins('style', got, expected);
    },

    // A faded background picture is a layer of its own, reused on every call
    // and kept under the content, without unplacing anything already placed.
    paint_draws_a_faded_picture_as_one_reused_layer() {
        const node = document.createElement('div');
        node.style.position = 'absolute';
        const plain = node.appendChild(document.createElement('span'));
        const stacked = node.appendChild(document.createElement('span'));
        stacked.style.zIndex = '3';
        const placed = node.appendChild(document.createElement('span'));
        placed.style.position = 'absolute';
        const style = { background_image: 'assets://a.png', background_opacity: 0.5,
            background_size: 'stretch', background_position: 'bottom' };
        paintStyle(node, style);
        paintStyle(node, { ...style, background_opacity: 0 });
        const got = {
            node: node.getAttribute('style'),
            layers: node.querySelectorAll(':scope > .panel-bg-image-layer').length,
            first: node.firstElementChild.className,
            layer: node.querySelector('.panel-bg-image-layer').getAttribute('style'),
            plain: plain.getAttribute('style'),
            stacked: stacked.getAttribute('style'),
            placed: placed.getAttribute('style'),
        };
        const fresh = document.createElement('div');
        paintStyle(fresh, style);
        got.fresh_node = fresh.getAttribute('style');
        paintStyle(fresh, { ...style, background_size: 'contain', background_opacity: 0.3 });
        got.fresh_contain = fresh.querySelector('.panel-bg-image-layer').getAttribute('style');
        comparePins('faded', got, PAINT_PINS.faded);
    },

    // A button's picture: on the button itself, or on an effect layer for a
    // mask, a blend or an opacity, always over the gradient rather than
    // instead of it.
    paint_draws_a_button_picture_in_each_mode() {
        const GRAD = { background_gradient: { from: '#ff0000', to: '#0000ff' } };
        const rows = {
            no_picture: ['', {}, null],
            plain: ['/p.png', {}, null],
            plain_over_gradient: ['/p.png', {}, GRAD],
            plain_fill: ['/p.png', { fit: 'fill' }, null],
            plain_contain: ['/p.png', { fit: 'contain' }, null],
            asset: ['assets://a b.png', {}, null],
            normal_blend_is_plain: ['/p.png', { blend: 'normal' }, null],
            none_blend_is_plain: ['/p.png', { blend: 'none' }, null],
            faded: ['/p.png', { opacity: 0.5 }, null],
            faded_text_opacity: ['/p.png', { opacity: '0.25' }, GRAD],
            mask: ['/p.png', { blend: 'mask', tintColor: '#00ff00' }, null],
            mask_no_tint: ['/p.png', { blend: 'mask' }, GRAD],
            multiply: ['/p.png', { blend: 'multiply', tintColor: '#00ff00', fit: 'fill' }, null],
            screen_no_tint: ['/p.png', { blend: 'screen' }, GRAD],
        };
        const got = {};
        for (const [name, [ref, opts, style]] of Object.entries(rows)) {
            const node = document.createElement('button');
            node.appendChild(document.createTextNode('Words'));
            node.style.maskImage = 'url("/old.png")';
            node.style.isolation = 'isolate';
            if (style) paintStyle(node, style);
            paintPicture(node, ref, opts);
            // A second call replaces the layer rather than stacking one.
            paintPicture(node, ref, opts);
            const layers = node.querySelectorAll(':scope > .panel-button-image-layer');
            got[name] = `${node.getAttribute('style')} | layers=${layers.length}`
                + (layers[0] ? ` | ${layers[0].getAttribute('style')}` : '');
        }
        comparePins('picture', got, PAINT_PINS.picture);
    },

    // Frameless strips the chrome, a gradient the style named included: a
    // picture drawn after it stands alone.
    paint_frameless_and_the_state_colour_clear() {
        const got = {};
        let node = document.createElement('button');
        paintStyle(node, { bg_color: '#111111', border_width: 0.2, box_shadow: 'sm',
            background_gradient: { from: '#ff0000', to: '#0000ff' } });
        paintFrameless(node);
        got.frameless = node.getAttribute('style');
        paintPicture(node, '/p.png', {});
        got.frameless_then_picture = node.getAttribute('style');

        const clears = {
            rest_names_nothing: {},
            rest_names_colours: { bg_color: '#010101', text_color: '#020202', opacity: 0.5 },
            rest_names_gradient: { background_gradient: { from: '#ff0000', to: '#0000ff' } },
            rest_opacity_zero: { opacity: 0 },
        };
        for (const [name, rest] of Object.entries(clears)) {
            node = document.createElement('div');
            node.style.backgroundColor = '#aaaaaa';
            node.style.color = '#bbbbbb';
            node.style.opacity = '0.7';
            node.style.fontSize = '2rem';
            clearColours(node, rest);
            got[`clear_${name}`] = node.getAttribute('style');
        }
        clearColours({}, {});   // something with no style is left alone

        // A gradient the node no longer has is not drawn under a later picture.
        node = document.createElement('button');
        paintStyle(node, { background_gradient: { from: '#ff0000', to: '#0000ff' } });
        paintStyle(node, { bg_color: '#222222' });
        paintPicture(node, '/p.png', {});
        got.gradient_gone_then_picture = node.getAttribute('style');
        paintPicture(node, '/p.png', { blend: 'mask' });
        got.gradient_gone_then_layer = node.getAttribute('style');
        comparePins('frameless', got, PAINT_PINS.frameless);
    },

    paint_sanitizes_and_resolves_as_it_does_today() {
        const app = mkApp();
        const got = {
            value_number: sanitizeValue(12),
            value_null: sanitizeValue(null),
            value_undefined: sanitizeValue(undefined),
            value_tricks: sanitizeValue('expression(x) javascript:y behavior:z @import /*c*/ image-set(a) \\e\r\nf'),
            url_number: sanitizeUrl(5),
            url_ftp: sanitizeUrl('ftp://x/y.png'),
            url_vbscript: sanitizeUrl(' VBScript:x'),
            url_javascript_spaced: sanitizeUrl('  javascript:alert(1)'),
            url_data_image: sanitizeUrl('data:image/png;base64,AAA='),
            url_upper_http: sanitizeUrl('HTTP://x/y (1).png'),
            url_relative: sanitizeUrl("a b'c\\d.png"),
            asset_empty: assetUrl(''),
            asset_null: assetUrl(null),
            asset_plain: assetUrl('http://x/y.png'),
            asset_ref: assetUrl('assets://a b#c.png'),
        };
        assert(app, 'built');
        comparePins('sanitize', got, PAINT_PINS.sanitize);
    },

    // A page's own background: its colour, its picture as a faded layer, and
    // its gradient as a layer over the picture.
    paint_draws_a_page_background_as_it_does_today() {
        const rows = {
            colour_only: { color: '#101010' },
            picture: { image: 'assets://a b.png', image_size: 'contain', image_position: 'top' },
            picture_faded: { image: '/p.png', image_opacity: 0.4 },
            picture_opacity_zero: { image: '/p.png', image_opacity: 0 },
            picture_opacity_text: { image: '/p.png', image_opacity: 'abc' },
            gradient_default_angle: { gradient: { from: '#ff0000', to: '#0000ff' } },
            gradient_angle_zero: { gradient: { from: '#ff0000', to: '#0000ff', angle: 0 } },
            gradient_angle_45: { gradient: { from: '#00ff00', to: '#0000ff', angle: 45 } },
            gradient_needs_both: { color: '#202020', gradient: { from: '#ff0000' } },
            everything: { color: '#303030', image: '/p.png', image_opacity: 0.5,
                gradient: { from: '#ff0000', to: '#0000ff', angle: 90 } },
        };
        const got = {};
        for (const [name, background] of Object.entries(rows)) {
            const app = mkApp();
            renderProject(app, project({ elements: [], background }));
            const grid = app.root.querySelector('.panel-page-bg-image, .panel-page-bg-gradient')?.parentElement
                || app.root.querySelector('[style*="background-color"]');
            const layers = grid ? [...grid.children]
                .filter((c) => /panel-page-bg-/.test(c.className))
                .map((c) => `${c.className}: ${c.getAttribute('style')}`) : [];
            got[name] = [grid ? `grid: ${grid.getAttribute('style')}` : 'no grid', ...layers];
        }
        comparePins('page', got, PAINT_PINS.page);
    },

    // --- a button's face after its look or toggle, every branch ------------

    button_face_after_feedback_and_toggle_looks() {
        const PIXEL = '/p.png';
        const mount = (def, state) => {
            const app = mkApp();
            renderProject(app, project({
                elements: [def], placements: { [def.id]: { x: 5, y: 5, w: 20, h: 10 } },
            }));
            app.state = state;
            app.evaluateAllBindings(Object.keys(state));
            return { app, el: app.root.querySelector(`[data-element-id="${def.id}"]`) };
        };
        // One key and its value, or several keys at once (one batch).
        const set = (m, key, value) => {
            const changes = typeof key === 'object' ? key : { [key]: value };
            Object.assign(m.app.state, changes);
            m.app.evaluateAllBindings(Object.keys(changes));
        };
        const face = (el) => {
            const layer = el.querySelector(':scope > .panel-button-image-layer');
            const kids = [...el.children].map((c) => `${c.tagName.toLowerCase()}.${c.getAttribute('class') || ''}`
                + (c.tagName === 'svg' ? `[${c.querySelector('use')?.getAttribute('href')}|${c.getAttribute('stroke')}]` : '')
                + (c.classList.contains('panel-label-span') ? `"${c.textContent}"` : ''));
            return `${el.getAttribute('style')} | text="${el.textContent}" | ${kids.join(',')}`
                + (layer ? ` | layer: ${layer.getAttribute('style')}` : '')
                + ` | src=${JSON.stringify(el.getAttribute('data-avc-text-src'))}`
                + ` | class="${el.className}" aria-current=${el.getAttribute('aria-current')}`;
        };
        const down = { 'device.d1.connected': false, 'device.d1.presence': 'offline' };
        const up = { 'device.d1.connected': true, 'device.d1.presence': 'online' };
        const states = { key: 'device.d1.mode', default_state: 'a', states: {
            a: { label: 'A', bg_color: '#ff0000', icon: 'play', icon_color: '#00ff00' },
            b: { text_color: '#0000ff', button_image: '/b.png' },
        } };
        const legacy = (extra) => ({ key: 'device.d1.mode', condition: { equals: 'on' },
            style_active: { bg_color: '#ff0000', label: 'From style' }, style_inactive: {}, ...extra });
        const rows = [
            ['multi_framed_icon', { type: 'button', label: 'Own', icon: 'stop', frameless: true,
                bindings: { show: { look: states } } }, ['a', 'b', 'zzz']],
            ['multi_suppressed', { type: 'button', label: 'Own', display_mode: 'icon_only', icon: 'stop',
                bindings: { show: { look: states } } }, ['a', 'b']],
            ['multi_image_mode', { type: 'button', label: 'Own', display_mode: 'image', button_image: PIXEL,
                image_blend_mode: 'mask', bindings: { show: { look: states } } }, ['a', 'b']],
            ['multi_no_own_label', { type: 'button', label: '',
                bindings: { show: { look: states } } }, ['b', 'a']],
            ['legacy_words', { type: 'button', label: 'Own', frameless: true, icon: 'stop',
                bindings: { show: { look: legacy({ label_active: 'On!', label_inactive: 'Off!' }) } } }, ['on', 'off']],
            ['legacy_state_icon', { type: 'button', label: 'Own',
                bindings: { show: { look: legacy({ style_active: { icon: 'play', icon_color: '#00ff00' } }) } } },
                ['on', 'off']],
            ['legacy_style_label', { type: 'button', label: 'Own',
                bindings: { show: { look: legacy({}) } } }, ['on', 'off']],
            ['legacy_style_label_rest', { type: 'button', label: 'Own', style: { label: 'Rest' },
                bindings: { show: { look: legacy({}) } } }, ['off', 'on']],
            ['legacy_style_label_empty_and_zero', { type: 'button', label: 'Own',
                bindings: { show: { look: legacy({ style_active: { label: '' }, style_inactive: { label: 0 } }) } } },
                ['on', 'off']],
            ['legacy_suppressed', { type: 'button', label: 'Own', display_mode: 'image', button_image: PIXEL,
                image_blend_mode: 'multiply', bindings: { show: { look: legacy({ label_active: 'On!' }) } } }, ['on', 'off']],
            ['offline_full', { type: 'button', label: 'Own', icon: 'stop', frameless: true, button_image: PIXEL,
                image_blend_mode: 'mask', style: { bg_color: '#123456' }, bindings: { show: { look: states } } }, ['a']],
            ['offline_suppressed', { type: 'button', label: 'Own', display_mode: 'image', button_image: PIXEL,
                bindings: { show: { look: states } } }, ['b']],
            ['offline_no_label', { type: 'button', bindings: { show: { look: states } } }, ['a']],
            ['offline_label_zero', { type: 'button', label: 0, bindings: { show: { look: states } } }, ['a']],
            ['multi_icon_only_no_icon', { type: 'button', label: 'Own', display_mode: 'icon_only',
                bindings: { show: { look: states } } }, ['a', 'b']],
            ['state_label_null', { type: 'button', label: 'Own', bindings: { show: { look: { ...states, states: {
                ...states.states, d: { label: null, bg_color: '#00ff00' } } } } } }, ['d', 'a']],
            ['offline_drops_a_state_layer', { type: 'button', label: 'Own', image_blend_mode: 'mask',
                style: { bg_color: '#123456' }, bindings: { show: { look: { ...states, states: {
                    ...states.states, c: { bg_color: '#ff0000', button_image: '/c.png' } } } } } }, ['c']],
            ['state_artwork_layer_goes', { type: 'button', label: 'Own', image_blend_mode: 'multiply',
                bindings: { show: { look: states } } }, ['b', 'a']],
            ['nav_lit_icon', { type: 'page_nav', label: 'Go', target_page: 'main', highlight_current: true,
                bindings: { show: { look: states } } }, ['a', 'b', 'zzz']],
            ['nav_unlit_own_icon', { type: 'page_nav', target_page: 'elsewhere', icon: 'stop', highlight_current: true,
                style: { accent_color: '#00ffff' }, bindings: { show: { look: states } } }, ['b', 'a']],
            ['nav_no_words', { type: 'page_nav', bindings: { show: { look: states } } }, ['b']],
            ['offline_nav', { type: 'page_nav', label: 'Go', target_page: 'main', highlight_current: true,
                bindings: { show: { look: states } } }, ['a']],
        ];
        const got = {};
        for (const [name, def, values] of rows) {
            const m = mount({ id: name, ...def }, { ...up, 'device.d1.mode': values[0] });
            const seen = [face(m.el)];
            for (const v of values.slice(1)) { set(m, 'device.d1.mode', v); seen.push(face(m.el)); }
            if (name.startsWith('offline')) { set(m, { 'device.d1.connected': false, 'device.d1.presence': 'offline' }); seen.push(face(m.el)); }
            got[name] = seen;
        }
        const toggle = (extra) => ({ do: { press: [{ action: 'state.set', key: 'var.on', value: true,
            mode: 'toggle', toggle_key: 'var.on', toggle_value: true, ...extra }] } });
        const toggles = [
            ['toggle_words_icon', { type: 'button', label: 'Own', icon: 'stop', bindings: toggle({ on_label: 'ON', off_label: '' }) }],
            ['toggle_no_own_label', { type: 'button', bindings: toggle({ on_label: '', off_label: 'OFF' }) }],
            ['toggle_suppressed', { type: 'button', label: 'Own', display_mode: 'icon_only', icon: 'stop',
                bindings: toggle({ on_label: 'ON' }) }],
            ['toggle_frameless_picture', { type: 'button', label: 'Own', frameless: true, display_mode: 'image_text',
                button_image: PIXEL, image_blend_mode: 'mask', bindings: toggle({}) }],
            ['toggle_image_mode_words', { type: 'button', label: 'Own', display_mode: 'image', button_image: PIXEL,
                bindings: toggle({ on_label: 'ON', off_label: 'OFF' }) }],
            ['toggle_own_label_zero', { type: 'button', label: 0, bindings: toggle({ on_label: 'ON', off_label: '' }) }],
        ];
        for (const [name, def] of toggles) {
            const m = mount({ id: name, ...def }, { 'var.on': false });
            const seen = [face(m.el)];
            set(m, 'var.on', true); seen.push(face(m.el));
            set(m, 'var.on', false); seen.push(face(m.el));
            got[name] = seen;
        }
        // Plain buttons, as renderButton draws them with no look: each display
        // mode, with and without an icon, and a tinted picture.
        const plain = { type: 'button', label: 'Own', button_image: PIXEL, image_blend_mode: 'mask',
            style: { bg_color: '#123456' } };
        for (const mode of ['text', 'image', 'image_text', 'icon_only', 'bogus']) {
            for (const icon of [null, 'stop']) {
                const def = { id: `plain_${mode}_${icon || 'no_icon'}`, ...plain, display_mode: mode };
                if (icon) def.icon = icon;
                got[def.id] = [face(mount(def, {}).el)];
            }
        }

        // A theme value CSS ignores: what a state or a toggle drew is dropped
        // against the button's own style, so it does not outlive the state.
        const badTheme = { button: { text_color: 'not-a-colour', bg_color: 'nope', opacity: 'x' } };
        const themed = (def, state) => {
            const app = mkApp();
            renderProject(app, project({
                elements: [def], placements: { [def.id]: { x: 5, y: 5, w: 20, h: 10 } },
            }));
            app.theme.elementDefaults = badTheme;
            app.state = state;
            app.evaluateAllBindings(Object.keys(state));
            return { app, el: app.root.querySelector(`[data-element-id="${def.id}"]`) };
        };
        let t = themed({ id: 'offline_ignored_theme_colour', type: 'button', label: 'Own', bindings: { show: { look: {
            key: 'device.d1.mode', default_state: 'a',
            states: { a: { text_color: '#ff0000', bg_color: '#00ff00', opacity: 0.5 } } } } } },
            { ...up, 'device.d1.mode': 'a' });
        got.offline_ignored_theme_colour = [face(t.el)];
        set(t, { 'device.d1.connected': false, 'device.d1.presence': 'offline' });
        got.offline_ignored_theme_colour.push(face(t.el));
        t = themed({ id: 'toggle_ignored_theme_colour', type: 'button', label: 'Own', bindings: toggle({}) },
            { 'var.on': false });
        got.toggle_ignored_theme_colour = [face(t.el)];
        set(t, 'var.on', true); got.toggle_ignored_theme_colour.push(face(t.el));
        set(t, 'var.on', false); got.toggle_ignored_theme_colour.push(face(t.el));

        // A toggle binding reached directly, with no `_labelBase` on it.
        const m = mount({ id: 'direct', type: 'button', label: 'Own',
            bindings: toggle({ on_label: 'ON' }) }, { 'var.on': false });
        const b = m.app.bindings.find((x) => x.elementDef?.id === 'direct' && x.type === 'toggle_look');
        if (b) {
            delete b.binding._labelBase;
            m.app.state['var.on'] = true;
            m.app.editMode = true;      // where the words' source is recorded
            m.app.evaluateToggleLook(b);
            got.toggle_without_label_base = [face(m.el)];
        } else {
            got.toggle_without_label_base = ['no toggle_look binding'];
        }
        assert(down, 'unused');
        comparePins('face', got, PAINT_PINS.face);
    },

    // What a slider draws, follows and sends, across its settings: the scale
    // (range, step, response, output range and dead space), the readout, the
    // design sample, the unknown form, the drag and the rate it streams at.
    level_slider_draws_follows_and_sends_as_today() {
        const S = levelDef('slider');
        const cases = [
            [S('plain'), LIVE_WITH_READING],
            [S('vertical_log', {
                orientation: 'vertical', response: 'logarithmic', response_db_range: 40,
                min: -80, max: 0, step: 0.5, unit: 'dB', display_decimals: 2, thumb_size: 3,
                label: 'Gain', style: { show_value: true },
            }), LIVE_WITH_READING],
            [S('log_default_range', { response: 'logarithmic', response_db_range: 0, style: { show_value: true } }), LIVE_WITH_READING],
            [S('scaled', { output_min: 0, output_max: 255, style: { show_value: true } }), LIVE_WITH_READING],
            [S('scaled_flat_output', { output_min: 7, output_max: 7, style: { show_value: true } }), LIVE_WITH_READING],
            [S('dead_space', { output_min: 20, output_max: 80, scale_to_full: false, style: { show_value: true } }), LIVE_WITH_READING],
            [S('dead_space_log', {
                output_min: -60, output_max: -10, scale_to_full: false, min: -80, max: 0,
                response: 'logarithmic', style: { show_value: true },
            }), LIVE_WITH_READING],
            [S('dead_space_design', { output_min: 20, output_max: 80, scale_to_full: false, style: { show_value: true } }), { edit: true }],
            [S('sample_design', { min: -10, max: 30, unit: 'V', style: { show_value: true } }), { edit: true }],
            [S('unreported', { unit: '%', style: { show_value: true } }), LIVE_NO_READING],
            [S('fraction', { min: 0, max: 1, step: 0.1, style: { show_value: true } }), LIVE_WITH_READING],
            [S('no_step', { min: 0, max: 1, step: 0, style: { show_value: true } }), LIVE_WITH_READING],
            [S('on_release', { send_on_release: true, send_throttle_ms: 0 }), LIVE_WITH_READING],
            [S('every_move', { send_throttle_ms: 0 }), LIVE_WITH_READING],
            [S('rate_text', { send_throttle_ms: '30' }), LIVE_WITH_READING],
            [S('backwards', { min: 100, max: 0, style: { show_value: true } }), LIVE_WITH_READING],
            [S('flat', { min: 5, max: 5, style: { show_value: true } }), LIVE_WITH_READING],
            [S('flat_log_overflow', {
                min: 5, max: 5, response: 'logarithmic', response_db_range: 10000, style: { show_value: true },
            }), LIVE_WITH_READING],
            [S('text_range', { min: '10', max: '20', style: { show_value: true } }), LIVE_WITH_READING],
            [S('decimals_text', { display_decimals: '3', unit: '%', style: { show_value: true } }), LIVE_WITH_READING],
            [S('unbound', { bindings: {}, style: { show_value: true } }), LIVE_WITH_READING],
            [S('unbound_design', { bindings: {}, style: { show_value: true } }), { edit: true }],
            [S('nonsense_range', { min: 'low', style: { show_value: true } }), LIVE_WITH_READING],
            [S('unbound_range', { bindings: {}, min: -40, max: 40, style: { show_value: true } }), LIVE_WITH_READING],
            [S('nothing_in_state', { min: -40, max: 40, style: { show_value: true } }), {}],
            [S('text_range_scaled', { min: '10', max: '20', output_min: 0, output_max: 100, style: { show_value: true } }), LIVE_WITH_READING],
            [S('text_range_design', { min: '10', max: '20', style: { show_value: true } }), { edit: true }],
            [S('log_vanishing_range', { response: 'logarithmic', response_db_range: 1e-300, style: { show_value: true } }), LIVE_WITH_READING],
        ];
        const got = {};
        for (const [def, opts] of cases) {
            withFakeClock((advance) => levelCase(got, def, opts, (m) => {
                const input = m.node().querySelector('input');
                const steps = Number(input.max);
                const put = (pos, type) => {
                    input.value = String(pos);
                    input.dispatchEvent(new window.Event(type));
                };
                // A drag: three moves inside the rate, an echo mid-drag, the rate passing, the release.
                input.dispatchEvent(new window.Event('pointerdown'));
                put(steps * 0.25, 'input'); m.look(); advance(10);
                put(steps * 0.5, 'input'); m.look(); advance(10);
                m.set(LEVEL_KEY, 10); m.look();
                m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' }); m.look();
                m.set({ 'device.d.connected': true, 'device.d.presence': 'online' }); m.look();
                put(steps * 0.75, 'input'); m.look();
                advance(500); m.look();
                put(steps * 0.75, 'change');
                input.dispatchEvent(new window.Event('pointerup'));
                m.look();
                m.set(LEVEL_KEY, 12); m.look();
                // Two moves 60 ms apart: inside the slider's default rate, outside the fader's.
                put(steps * 0.4, 'input'); advance(60);
                put(steps * 0.6, 'input'); m.look();
                advance(500); put(steps * 0.6, 'change'); m.look();
                // A tap, and a release that differs from what the stream sent.
                put(1, 'input'); put(1, 'change'); m.look();
                put(2, 'input'); put(3, 'change'); m.look();
                // Travel to both ends, past any output limit.
                put(0, 'input'); advance(500); put(steps, 'input'); advance(500); m.look();
                // Each way a drag ends lets a reading through again.
                ['pointercancel', 'blur', 'touchend', 'touchcancel'].forEach((end, i) => {
                    input.dispatchEvent(new window.Event('pointerdown'));
                    m.set(LEVEL_KEY, 20 + 2 * i);
                    input.dispatchEvent(new window.Event(end));
                    m.set(LEVEL_KEY, 21 + 2 * i);
                    m.look();
                });
                // A page redrawn while a move is held: the held move never goes out.
                advance(500);
                put(steps * 0.3, 'input'); advance(5);
                put(steps * 0.7, 'input');
                m.app.renderCurrentPage();
                advance(500);
                m.steps.push({ s: m.sent.splice(0).map(frameLine) });
            }));
        }
        comparePins('level_slider', got, LEVEL_PINS.level_slider);
    },

    // The reading a slider or fader is first drawn with, before any binding
    // has been evaluated: its device's, the design sample, or none.
    level_controls_draw_their_first_reading_as_today() {
        const got = {};
        const defs = [
            levelDef('slider')('slider_scaled', { min: -40, max: 40, output_min: 0, output_max: 255, style: { show_value: true } }),
            levelDef('slider')('slider_text_range', { min: '10', max: '20', style: { show_value: true } }),
            levelDef('fader')('fader_scaled', { min: -80, max: 0, unit: 'dB', output_min: 0, output_max: 100 }),
            levelDef('fader')('fader_dead_space', { output_min: 20, output_max: 80, scale_to_full: false }),
        ];
        for (const def of defs) {
            for (const [name, state, edit] of [
                ['reading', { [LEVEL_KEY]: 30 }, false], ['none', {}, false], ['design', {}, true],
            ]) {
                const app = mkApp();
                app.editMode = edit;
                app.state = state;
                const { node } = drawnLevel(app, def);
                const input = node.querySelector('input');
                got[`${def.id}/${name}`] = { c: nodeSnapshot(node), p: input ? input.value : null };
            }
        }
        comparePins('level_first_draw', got, LEVEL_PINS.level_first_draw);
    },

    // What a fader draws, follows and sends, the same way, plus its scale
    // marks, its dead-space bands, the drag by mouse and touch, the arrow keys,
    // a drag on an unreachable device and a page redrawn mid-drag.
    level_fader_draws_follows_and_sends_as_today() {
        const F = levelDef('fader');
        const cases = [
            [F('plain'), LIVE_WITH_READING],
            [F('db_log', {
                min: -80, max: 0, step: 0.5, unit: 'dB', response: 'logarithmic',
                response_db_range: 40, label: 'Gain',
            }), LIVE_WITH_READING],
            [F('log_default_range', { response: 'logarithmic', response_db_range: -3 }), LIVE_WITH_READING],
            [F('horizontal', { orientation: 'horizontal', display_decimals: 0, unit: '%' }), LIVE_WITH_READING],
            [F('scaled', { output_min: 0, output_max: 255 }), LIVE_WITH_READING],
            [F('scaled_flat_output', { output_min: 7, output_max: 7 }), LIVE_WITH_READING],
            [F('dead_space', { output_min: 20, output_max: 80, scale_to_full: false }), LIVE_WITH_READING],
            [F('dead_space_horizontal', {
                orientation: 'horizontal', output_min: 20, output_max: 80, scale_to_full: false,
            }), LIVE_WITH_READING],
            [F('dead_space_log', {
                output_min: -60, output_max: -10, scale_to_full: false, min: -80, max: 0,
                response: 'logarithmic',
            }), LIVE_WITH_READING],
            [F('dead_space_top_only', { output_min: 0, output_max: 60, scale_to_full: false }), LIVE_WITH_READING],
            [F('dead_space_design', { output_min: 20, output_max: 80, scale_to_full: false }), { edit: true }],
            [F('sample_design', { min: -10, max: 30, unit: 'V' }), { edit: true }],
            [F('unreported', { unit: 'dB', min: -80, max: 0 }), LIVE_NO_READING],
            [F('fraction', { min: 0, max: 1, step: 0.1 }), LIVE_WITH_READING],
            [F('no_step', { min: 0, max: 1, step: 0 }), LIVE_WITH_READING],
            [F('on_release', { send_on_release: true, send_throttle_ms: 0 }), LIVE_WITH_READING],
            [F('every_move', { send_throttle_ms: 0 }), LIVE_WITH_READING],
            [F('backwards', { min: 100, max: 0 }), LIVE_WITH_READING],
            [F('flat', { min: 5, max: 5 }), LIVE_WITH_READING],
            [F('text_range', { min: '-20', max: '20' }), LIVE_WITH_READING],
            [F('no_value_no_scale', { style: { show_value: false, show_scale: false } }), LIVE_WITH_READING],
            [F('unbound', { bindings: {} }), LIVE_WITH_READING],
            [F('odd_range', { min: -73, max: 7 }), LIVE_WITH_READING],
            [F('wide_db', { min: -120, max: 0, unit: 'dB' }), LIVE_WITH_READING],
            [F('off_step_range', { min: 0.3, max: 10.3, step: 1 }), LIVE_WITH_READING],
            [F('nothing_in_state', { min: -40, max: 40 }), {}],
            [F('nonsense_range', { min: 'low' }), LIVE_WITH_READING],
            [F('log_vanishing_range', { response: 'logarithmic', response_db_range: 1e-300 }), LIVE_WITH_READING],
        ];
        const got = {};
        for (const [def, opts] of cases) {
            withFakeClock((advance) => levelCase(got, def, opts, (m) => {
                const wrap = m.node().querySelector('.fader-track-wrap');
                const handle = m.node().querySelector('.fader-handle');
                wrap.getBoundingClientRect = () => ({ left: 10, top: 20, width: 200, height: 100, right: 210, bottom: 120 });
                const mouse = (target, type, x, y) => target.dispatchEvent(new window.MouseEvent(type,
                    { clientX: x, clientY: y, bubbles: true, cancelable: true }));
                const touch = (target, type, x, y) => {
                    const e = new window.Event(type, { bubbles: true, cancelable: true });
                    if (x !== undefined) e.touches = [{ clientX: x, clientY: y }];
                    target.dispatchEvent(e);
                };
                const key = (k) => handle.dispatchEvent(new window.KeyboardEvent('keydown', { key: k, cancelable: true }));
                // An arrow key with no reading starts from the bottom of the range.
                m.set(LEVEL_KEY, null); key('ArrowUp'); m.look(); advance(100);
                // A mouse drag: moves inside the rate, an echo mid-drag, past the track, the release.
                mouse(wrap, 'mousedown', 60, 45); m.look(); advance(10);
                mouse(document, 'mousemove', 110, 70); m.look(); advance(10);
                m.set(LEVEL_KEY, -3); m.look();
                mouse(document, 'mousemove', 300, 0); m.look();
                advance(500); m.look();
                mouse(document, 'mousemove', 300, 200); m.look(); advance(500);
                mouse(document, 'mouseup', 300, 200); m.look();
                mouse(document, 'mousemove', 50, 50); m.look();
                m.set(LEVEL_KEY, 12); m.look();
                // A touch drag to the far corner.
                touch(wrap, 'touchstart', 20, 110); m.look(); advance(5);
                touch(document, 'touchmove', 150, 30); m.look(); advance(500);
                touch(document, 'touchend'); m.look();
                // The arrow keys, then a run to the top and back down past the floor.
                for (const k of ['ArrowUp', 'ArrowRight', 'ArrowDown', 'ArrowLeft', 'Enter']) { key(k); m.look(); advance(100); }
                for (let i = 0; i < 40; i++) key('ArrowUp');
                advance(1000); m.look();
                for (let i = 0; i < 300; i++) key('ArrowDown');
                advance(1000); m.look();
                // The device going away and back while the handle is held draws nothing under the finger.
                mouse(wrap, 'mousedown', 80, 50); m.look();
                m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' }); m.look();
                m.set({ 'device.d.connected': true, 'device.d.presence': 'online' }); m.look();
                mouse(document, 'mouseup', 80, 50); m.look();
                // A drag on a device that has gone away puts the readout back to unknown.
                m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
                mouse(wrap, 'mousedown', 100, 60); mouse(document, 'mouseup', 100, 60); m.look();
                m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
                // The page redrawn mid-drag: the release goes out, the old drag listens no more.
                mouse(wrap, 'mousedown', 150, 40);
                m.app.renderCurrentPage();
                mouse(document, 'mousemove', 30, 30); mouse(document, 'mouseup', 30, 30);
                m.steps.push({ s: m.sent.splice(0).map(frameLine) });
                // A page redrawn with no drag in progress sends nothing.
                m.app.renderCurrentPage();
                m.steps.push({ s: m.sent.splice(0).map(frameLine) });
            }));
        }
        comparePins('level_fader', got, LEVEL_PINS.level_fader);
    },

    // The frame pins: a custom control and a plugin panel drawn, opened,
    // spoken to and redrawn, every case compared whole with
    // panel_frame_pins.json (FRAME_PINS above says how they were recorded).
    async frames_custom_control_draws_opens_and_bridges_as_today() {
        const got = {};
        const themed = document.documentElement.style;
        frameTheme = { variables: { panel_bg: '#123456', border_radius: '6px' } };
        try {
            await frameCase(got, 'granted', customDef('cc', { grant: FRAME_GRANT, custom_config: { room: '204' }, style: { bg_color: '#222' } }));
            await frameCase(got, 'no_grant', customDef('cc'));
            await frameCase(got, 'odd_grant', customDef('cc', { grant: FRAME_ODD_GRANT }));
            await frameCase(got, 'designer', customDef('cc', { grant: FRAME_GRANT }), { edit: true });
            await frameCase(got, 'saved_version', customDef('cc', { custom_file: 'a b/c#d.html' }), {
                before: (app) => { app._uiFilesVersion = 'v 7'; },
            });
            for (const [i, file] of ['', '/x.html', '../x.html', 'a\\b.html', 'x..y.html', null].entries()) {
                await frameCase(got, `bad_file_${i}`, customDef('cc', { custom_file: file, style: { bg_color: '#222' } }));
            }
            await frameCase(got, 'missing_file', customDef('cc'), { answer: () => ({ ok: false, status: 404 }) });
            await frameCase(got, 'unreachable_file', customDef('cc'), { answer: () => { throw new Error('offline'); } });
            await frameCase(got, 'custom_page', null, {
                page: {
                    id: 'pg', name: 'P', page_type: 'page', render_mode: 'custom', custom_file: 'dialog/index.html',
                    custom_config: { a: 1 }, grant: { devices: ['dsp1'], navigate: true }, elements: [],
                    layouts: [{ id: 'landscape', orientation: 'landscape', primary: true, placements: {}, hidden: [] }],
                },
            });
        } finally {
            frameTheme = null;
            themed.removeProperty('--panel-bg');
            themed.removeProperty('--panel-border-radius');
        }
        comparePins('frames_custom', got, FRAME_PINS.frames_custom);
    },

    async frames_plugin_panel_draws_opens_and_bridges_as_today() {
        const got = {};
        const withExt = (answer) => ({ before: (app) => { app._pluginExtensions = PLUGIN_EXTENSIONS; }, answer });
        await frameCase(got, 'plain', pluginDef('pl', { grant: FRAME_GRANT, plugin_config: { a: 1 }, style: { bg_color: '#222' } }));
        await frameCase(got, 'no_grant', pluginDef('pl'));
        await frameCase(got, 'extended', pluginDef('pl', { grant: FRAME_GRANT }), withExt(
            (url) => ({ ok: true, status: 200, json: async () => (url.endsWith('/ext-token') ? { token: 'tok-1' } : {}) })));
        await frameCase(got, 'one_feature', pluginDef('pl'), {
            before: (app) => { app._pluginExtensions = { p1: { panel: { allow_features: ['fullscreen'] } } }; },
        });
        // The token is asked of the panel, so whatever answers there is what the frame gets.
        await frameCase(got, 'token_from_the_panel', pluginDef('pl'), {
            before: (app) => {
                app._pluginExtensions = PLUGIN_EXTENSIONS;
                app._fetchPluginExtToken = async (id) => `panel-token-${id}`;
            },
        });
        await frameCase(got, 'token_refused', pluginDef('pl'), withExt(() => ({ ok: false, status: 401, json: async () => ({}) })));
        await frameCase(got, 'token_unreachable', pluginDef('pl'), withExt(() => { throw new Error('offline'); }));
        await frameCase(got, 'token_empty', pluginDef('pl'), withExt(() => ({ ok: true, status: 200, json: async () => ({ token: '' }) })));
        await frameCase(got, 'token_after_removal', pluginDef('pl'), {
            before: (app) => { app._pluginExtensions = PLUGIN_EXTENSIONS; },
            answer: () => new Promise((resolve) => { pendingToken = resolve; }),
        }, {
            async afterLoad(r) {
                r.window(false);
                pendingToken({ ok: true, status: 200, json: async () => ({ token: 'late' }) });
                await settle();
                r.window();
            },
        });
        await frameCase(got, 'state_during_token', pluginDef('pl', { grant: FRAME_GRANT }), {
            before: (app) => { app._pluginExtensions = PLUGIN_EXTENSIONS; },
            answer: (url) => (url.endsWith('/ext-token')
                ? new Promise((resolve) => { pendingToken = resolve; })
                : { ok: true, status: 200, json: async () => ({}) }),
        }, {
            async afterLoad(r) {
                r.app.state = { 'device.dsp1.mute': 'during', 'plugin.p1.x': 'during' };
                pendingToken({ ok: true, status: 200, json: async () => ({ token: 'held' }) });
                await settle();
            },
        });
        await frameCase(got, 'designer', pluginDef('pl', { grant: FRAME_GRANT, style: { bg_color: '#222' } }), { edit: true });
        for (const [i, ids] of [{ plugin_id: 'p 1' }, { plugin_type: 'pa/nel' }, { plugin_id: '' }, { plugin_type: null }].entries()) {
            await frameCase(got, `unconfigured_${i}`, pluginDef('pl', { ...ids, style: { bg_color: '#222' } }));
        }
        // The theme's defaults for each type reach the frame and its placeholders.
        const themed = mkApp();
        themed.theme.elementDefaults = {
            custom: { bg_color: '#0a0b0c', border_radius: 3 }, plugin: { bg_color: '#0d0e0f', opacity: 0.9 },
        };
        const designer = () => {
            themed.editMode = true;
            try { return themed.renderPluginElement(pluginDef('p2', { style: { text_color: '#fff' } })); } finally { themed.editMode = false; }
        };
        got.themed = [
            themed.renderCustomElement(customDef('c1', { style: { text_color: '#fff' } })),
            themed.renderCustomElement(customDef('c2', { custom_file: '' })),
            themed.renderPluginElement(pluginDef('p1')),
            designer(),
        ].map(nodeSnapshot);
        // The extension table loaded at start: which entries it keeps, and a
        // failed load leaving what was there.
        const app = mkApp();
        const saved = { fetch: window.fetch, warn: window.console.warn };
        const warned = [];
        window.console.warn = (...a) => warned.push(a.map(String).join(' '));
        const answers = [
            async () => ({ ok: true, json: async () => ({ extensions: { panel_elements: [
                { plugin_id: 'p1', type: 'panel', ext_auth: true }, { plugin_id: 'p1', type: 'mini' },
                { plugin_id: 'p2', type: 'panel', sandbox_permissions: ['allow-forms'] },
                { type: 'orphan' }, { plugin_id: 'p3' }, { plugin_id: 'p1', type: 'panel', allow_features: ['camera'] },
            ] } }) }),
            async () => ({ ok: false, json: async () => ({ extensions: { panel_elements: [{ plugin_id: 'x', type: 'y' }] } }) }),
            async () => { throw new Error('offline'); },
            async () => ({ ok: true, json: async () => ({}) }),
            async () => ({ ok: true, json: async () => ({ extensions: {} }) }),
        ];
        try {
            for (const [i, answer] of answers.entries()) {
                const urls = [];
                window.fetch = (url) => { urls.push(String(url)); return answer(); };
                await app._loadPluginExtensions();
                got[`extensions_${i}`] = { urls, table: JSON.parse(JSON.stringify(app._pluginExtensions)), warned: warned.splice(0) };
            }
        } finally {
            window.fetch = saved.fetch;
            window.console.warn = saved.warn;
        }
        comparePins('frames_plugin', got, FRAME_PINS.frames_plugin);
    },

    // Where the browser reports a frame's own status, the file check reads it
    // instead of asking again; a status of 0 still asks.
    async frames_read_the_status_of_their_own_request_as_today() {
        const got = {};
        for (const status of [0, 200, 399, 400, 404, 500]) {
            await withStatusTimeline(async (deliver) => {
                await frameCase(got, `status_${status}`, customDef('cc'), {
                    answer: () => ({ ok: false, status: 410 }),
                }, {
                    async afterLoad(r, node, iframe) {
                        const src = iframe.src;
                        deliver([
                            { initiatorType: 'img', name: src, responseStatus: 404 },
                            { initiatorType: 'iframe', name: `${src}?other`, responseStatus: 404 },
                            { initiatorType: 'iframe', name: src, responseStatus: status },
                        ]);
                        await settle();
                        deliver([{ initiatorType: 'iframe', name: src, responseStatus: 404 }]);
                        await settle();
                        got[`status_${status}_strip`] = node.querySelector('.panel-iframe-fault')?.textContent ?? null;
                    },
                });
            });
        }
        await withStatusTimeline(async () => {
            await frameCase(got, 'no_status_on_the_timeline', customDef('cc'), { answer: () => ({ ok: false, status: 404 }) });
        }, { noStatus: true });
        await withStatusTimeline(async (deliver) => {
            await frameCase(got, 'redrawn_before_the_status', customDef('cc'), { answer: () => ({ ok: true, status: 200 }) }, {
                async afterLoad(r, node, iframe) {
                    const src = iframe.src;
                    r.app.renderCurrentPage();
                    await settle();
                    r.take();
                    deliver([{ initiatorType: 'iframe', name: src, responseStatus: 404 }]);
                    await settle();
                    got.redrawn_strips = [node, r.node()].map((n) => n.querySelector('.panel-iframe-fault')?.textContent ?? null);
                },
            });
        });
        await withStatusTimeline(async (deliver) => {
            await frameCase(got, 'observer_refused', customDef('cc'), { answer: () => ({ ok: false, status: 404 }) });
        }, { throwsOnObserve: true });
        comparePins('frames_status', got, FRAME_PINS.frames_status);
    },

    // The choice pins: a list, a dropdown and a text field drawn on a page,
    // taken through readings, the device going away and back, a person's
    // picks and typing, a refused press and a page redraw, compared whole with
    // panel_choice_pins.json (CHOICE_PINS below says how they were recorded).
    list_tap_lights_the_tapped_row_at_once() {
        // Before the device answers: the row tapped lights at once, on a list
        // with a selection binding (its reading still on another row) and on
        // one with none; a multi-select toggles; an action list lights nothing.
        const lit = (m) => [...m.node().querySelectorAll('.list-item')]
            .filter((row) => row.classList.contains('active')).map((row) => row.dataset.value);
        const items = [{ value: 'a' }, { value: 'b' }, { value: 'c' }];
        const bound = { show: { value: { key: CHOICE_KEY } } };
        const live = { state: { 'device.d.connected': true, 'device.d.presence': 'online', [CHOICE_KEY]: 'a' } };
        const tap = (m, index) => m.node().querySelectorAll('.list-item')[index].click();

        const reported = levelMount({ id: 'x', type: 'list', items, bindings: bound }, live);
        assert(JSON.stringify(lit(reported)) === '["a"]', `reported at mount: ${lit(reported)}`);
        tap(reported, 1);
        assert(JSON.stringify(lit(reported)) === '["b"]', `bound list after a tap: ${lit(reported)}`);
        reported.set(CHOICE_KEY, 'c');
        assert(JSON.stringify(lit(reported)) === '["c"]', `the device's next reading takes over: ${lit(reported)}`);

        const unbound = levelMount({ id: 'x', type: 'list', items }, live);
        tap(unbound, 2);
        assert(JSON.stringify(lit(unbound)) === '["c"]', `unbound list after a tap: ${lit(unbound)}`);
        tap(unbound, 0);
        assert(JSON.stringify(lit(unbound)) === '["a"]', `unbound list after a second tap: ${lit(unbound)}`);

        const multi = levelMount({ id: 'x', type: 'list', list_style: 'multi_select', items }, live);
        tap(multi, 0); tap(multi, 2);
        assert(JSON.stringify(lit(multi)) === '["a","c"]', `multi-select after two taps: ${lit(multi)}`);
        tap(multi, 0);
        assert(JSON.stringify(lit(multi)) === '["c"]', `multi-select after a toggle off: ${lit(multi)}`);

        const action = levelMount({ id: 'x', type: 'list', list_style: 'action', items }, live);
        tap(action, 1);
        assert(lit(action).length === 0, `action list after a tap: ${lit(action)}`);
        assert(action.sent.length === 1 && action.sent[0].type === 'ui.select', 'the action tap sends');
    },

    list_tap_lights_nothing_while_its_device_is_unreachable() {
        // A lit row while the device is away is only a memory: a tap still
        // sends, and lights nothing until the device is back and reports.
        const lit = (m) => [...m.node().querySelectorAll('.list-item')]
            .filter((row) => row.classList.contains('active')).map((row) => row.dataset.value);
        const m = levelMount({
            id: 'x', type: 'list', items: [{ value: 'a' }, { value: 'b' }],
            bindings: { show: { value: { key: CHOICE_KEY } } },
        }, { state: { 'device.d.connected': true, 'device.d.presence': 'online', [CHOICE_KEY]: 'a' } });
        m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
        assert(lit(m).length === 0, `unreachable: ${lit(m)}`);
        m.node().querySelectorAll('.list-item')[1].click();
        assert(lit(m).length === 0, `a tap while unreachable: ${lit(m)}`);
        assert(m.sent.length === 1 && m.sent[0].type === 'ui.select', 'the tap still sends');
        m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
        assert(JSON.stringify(lit(m)) === '["a"]', `back, its reading lit: ${lit(m)}`);
    },

    list_rows_drawn_again_light_nothing_while_the_selection_device_is_unreachable() {
        // The rows come from a variable, which is always there, and the
        // selection from a device. With the device away its reading is only
        // a memory, so rows drawn again light nothing, as a reading does.
        const lit = (m) => [...m.node().querySelectorAll('.list-item')]
            .filter((row) => row.classList.contains('active')).map((row) => row.dataset.value);
        const m = levelMount({
            id: 'x', type: 'list',
            bindings: { show: { items: { source: 'state', key_pattern: 'var.st.*' }, value: { key: CHOICE_KEY } } },
        }, { state: { 'device.d.connected': true, 'device.d.presence': 'online', 'var.st.a': 'A', 'var.st.b': 'B', [CHOICE_KEY]: 'b' } });
        assert(JSON.stringify(lit(m)) === '["b"]', `at draw: ${lit(m)}`);
        m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
        assert(lit(m).length === 0, `unreachable: ${lit(m)}`);
        m.set('var.st.c', 'C');
        assert(m.node().querySelectorAll('.list-item').length === 3, 'the rows were drawn again');
        assert(lit(m).length === 0, `unreachable, rows drawn again: ${lit(m)}`);
        m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
        assert(JSON.stringify(lit(m)) === '["b"]', `back, its reading lit: ${lit(m)}`);
    },

    list_static_shows_the_reported_row_through_a_redraw() {
        // A read-only list lights the row its selection binding reports, at
        // draw and after its rows are drawn again, and a tap does nothing.
        const lit = (m) => [...m.node().querySelectorAll('.list-item')]
            .filter((row) => row.classList.contains('active')).map((row) => row.dataset.value);
        const m = levelMount({
            id: 'x', type: 'list', list_style: 'static',
            bindings: { show: { items: { source: 'state', key_pattern: 'var.st.*' }, value: { key: CHOICE_KEY } } },
        }, { state: { 'device.d.connected': true, 'device.d.presence': 'online', 'var.st.a': 'A', 'var.st.b': 'B', [CHOICE_KEY]: 'b' } });
        assert(JSON.stringify(lit(m)) === '["b"]', `static at draw: ${lit(m)}`);
        m.set('var.st.c', 'C');
        assert(JSON.stringify(lit(m)) === '["b"]', `static after its rows are drawn again: ${lit(m)}`);
        m.node().querySelectorAll('.list-item')[0].click();
        assert(JSON.stringify(lit(m)) === '["b"]' && m.sent.length === 0, 'a tap on a static list does nothing');
        m.set(CHOICE_KEY, 'a');
        assert(JSON.stringify(lit(m)) === '["a"]', `static after a reading: ${lit(m)}`);
    },

    choices_draw_show_and_send_as_today() {
        const got = {};
        const K = CHOICE_KEY;
        const opts = [{ value: 'a', label: 'Alpha' }, { value: 'b', label: 'Bravo' }, { value: 'c' }];
        const look = { key: K, style_map: { a: { bg_color: '#ff0000', text_color: '#ffffff' }, c: { bg_color: '#00ff00' }, b: {} } };
        const pick = (m, value, ms) => {
            const sel = m.node().querySelector('select');
            sel.value = value;
            sel.dispatchEvent(new window.Event('change'));
            m.advance(ms);
        };
        const type = (m, text, ms) => {
            const input = m.node().querySelector('input');
            input.value = text;
            input.dispatchEvent(new window.Event('input'));
            m.advance(ms);
        };
        const tap = (m, index) => {
            const row = m.node().querySelectorAll('.list-item')[index];
            if (row) row.click();
            m.look();
        };
        const cases = [
            ['select_plain', { type: 'select', label: 'Input', options: opts, bindings: { show: { value: { key: K } } } }, (m) => {
                pick(m, 'b', 50); pick(m, 'c', 100); m.look();
                pick(m, 'a', 99); m.look(); m.advance(1); m.look();
                pick(m, 'b', 20); m.app.renderCurrentPage(); m.advance(200); m.look();
                m.set(K, 'c'); m.app._redrawElement('x'); m.look();
            }],
            ['select_look', { type: 'select', options: opts, bindings: { show: { value: { key: K }, look } } }, (m) => {
                pick(m, 'a', 100); m.look();
            }],
            ['select_look_no_key', { type: 'select', options: opts, bindings: { show: { look: { style_map: look.style_map } } } }, () => {}],
            ['select_look_only', { type: 'select', options: opts, bindings: { show: { look: { key: 'var.scene', style_map: look.style_map } } } }, (m) => {
                for (const v of ['a', 'b', 'zz', null, 'c']) { m.set('var.scene', v); m.look(); }
            }],
            ['select_empty', { type: 'select', bindings: { show: { value: { key: K } } } }, () => {}],
            ['text_plain', { type: 'text_input', label: 'Name', placeholder: 'Type here', bindings: { show: { value: { key: K } } } }, (m) => {
                type(m, 'he', 100); type(m, 'hey', 300); m.look();
                type(m, 'x', 299); m.look(); m.advance(1); m.look();
                type(m, 'y', 10); m.app.renderCurrentPage(); m.advance(400); m.look();
                const input = m.node().querySelector('input');
                input.focus(); m.set(K, 'while typing'); m.look();
                input.blur(); m.set(K, 'after'); m.look();
            }],
            ['text_bare', { type: 'text_input' }, (m) => { type(m, 'q', 300); m.look(); }],
            ['list_selectable', {
                type: 'list', label: 'Rooms', item_height: 2,
                items: [{ value: 'a', label: 'A' }, { value: 0, label: 'Zero' }, { value: '' }, { label: 'NoValue' }, { value: 7 }],
                bindings: { show: { value: { key: K } } },
            }, (m) => { tap(m, 0); tap(m, 4); tap(m, 1); m.set(K, 'a'); m.look(); tap(m, 0); m.app._redrawElement('x'); m.look(); }],
            ['list_multi', {
                type: 'list', list_style: 'multi_select', items: [{ value: 'a' }, { value: 'b' }, { value: 'c' }],
                bindings: { show: { value: { key: K } } },
            }, (m) => { tap(m, 0); tap(m, 1); tap(m, 0); m.set(K, 'c'); m.look(); }],
            ['list_static', {
                type: 'list', list_style: 'static', items: [{ value: 'a' }, { value: 'b' }],
                bindings: { show: { value: { key: K } } },
            }, (m) => { tap(m, 0); m.set(K, 'b'); m.look(); }],
            ['list_action', { type: 'list', list_style: 'action', options: [{ value: 'go', label: 'Go' }] }, (m) => { tap(m, 0); tap(m, 0); }],
            ['list_pattern', {
                type: 'list', items: [{ value: 'none', label: 'None' }],
                bindings: { show: { items: { source: 'state', key_pattern: 'var.zone.*' }, value: { key: K } } },
            }, (m) => {
                m.set('var.zone.one', 'First'); m.look();
                m.set('var.zone.two', 'Second'); m.look();
                m.set(K, 'two'); m.look();
                tap(m, 0);
                m.set('var.zone.one', 'First'); m.look();
                m.app._redrawElement('x'); m.look();
                m.set(K, 'one'); m.look();
                m.set('var.zone.one', 'First'); m.look();
                m.set(K, null); m.set('var.zone.three', 'Third'); m.look();
                m.set('var.zone.', 'Empty'); m.look();
                m.set('var.zone.one', undefined); m.set('var.zone.two', undefined); m.look();
            }],
            ['list_action_pattern', {
                type: 'list', list_style: 'action', bindings: { show: { items: { source: 'state', key_pattern: 'var.act.*' } } },
            }, (m) => { m.set('var.act.a', 'A'); m.set('var.act.b', 'B'); m.look(); tap(m, 0); m.set('var.act.c', 'C'); m.look(); }],
            ['list_multi_pattern', {
                type: 'list', list_style: 'multi_select', bindings: { show: { items: { source: 'state', key_pattern: 'var.mm.*' } } },
            }, (m) => {
                m.set('var.mm.a', 'A'); m.set('var.mm.b', 'B'); m.look();
                tap(m, 0); tap(m, 1); tap(m, 0); m.set('var.mm.c', 'C'); m.look();
            }],
            ['list_static_pattern', {
                type: 'list', list_style: 'static',
                bindings: { show: { items: { source: 'state', key_pattern: 'var.st.*' }, value: { key: K } } },
            }, (m) => { m.set(K, 'a'); m.look(); m.set('var.st.a', 'A'); m.set('var.st.b', 'B'); m.look(); tap(m, 1); }],
            ['list_static_preselected', {
                type: 'list', list_style: 'static', items: [{ value: 'a' }, { value: 'b' }],
                bindings: { show: { value: { key: K } } },
            }, () => {}, { [K]: 'a' }],
            ['list_exact_pattern', {
                type: 'list', bindings: { show: { items: { source: 'state', key_pattern: 'var.solo' } } },
            }, (m) => { m.set('var.solo', 'Only'); m.look(); m.set('var.solo', 5); m.look(); }],
            ['list_items_no_pattern', {
                type: 'list', items: [{ value: 'a' }], bindings: { show: { items: { key: 'var.list' } } },
            }, (m) => { m.set('var.list', 'x'); m.look(); m.set('', 'blank'); m.set('var.list', 'y'); m.look(); }],
            ['list_bare', { type: 'list' }, (m) => { tap(m, 0); }],
        ];
        const scrolled = [];
        const realScroll = window.Element.prototype.scrollIntoView;
        window.Element.prototype.scrollIntoView = function (arg) { scrolled.push(`${this.textContent}|${JSON.stringify(arg)}`); };
        try {
            for (const [name, def, gestures, mountState] of cases) {
                withFakeClock((advance) => {
                    let m;
                    try {
                        m = levelMount({ id: 'x', ...def }, { state: { 'device.d.connected': true, 'device.d.presence': 'online', ...mountState } });
                        m.advance = advance;
                        const look = m.look;
                        m.look = () => {
                            look();
                            const step = m.steps[m.steps.length - 1];
                            const sel = m.node().querySelector('select');
                            if (sel) step.v = `${sel.selectedIndex}|${sel.value}`;
                            if (scrolled.length) step.si = scrolled.splice(0);
                            if (m.steps.length === 1) step.bt = m.app.bindings.filter((b) => b.elementDef?.id === 'x').map((b) => b.type);
                        };
                        choiceReadings(m, K);
                        gestures(m);
                    } catch (e) {
                        (m ? m.steps : []).push({ threw: String(e && e.message) });
                    }
                    got[name] = m ? m.steps : [{ threw: 'mount' }];
                });
            }
            // The theme's defaults for each type, on controls drawn on their own.
            const themed = mkApp();
            themed.theme.elementDefaults = {
                select: { bg_color: '#010203' }, text_input: { border_color: '#040506' },
                list: { item_bg: '#070809', item_active_bg: '#0a0b0c', bg_color: '#0d0e0f' },
            };
            themed.state = { [K]: 'b' };
            got.themed = [
                themed.renderSelect({ id: 's', type: 'select', options: opts, style: { text_color: '#fff' } }),
                themed.renderTextInput({ id: 't', type: 'text_input', style: { font_size: 12 } }),
                themed.renderList({ id: 'l', type: 'list', items: opts, style: { item_bg: '#123123' }, bindings: { show: { value: { key: K } } } }),
                themed.renderList({ id: 'l2', type: 'list', items: opts }),
            ].map(nodeSnapshot);
            got.themed_scrolled = scrolled.splice(0);
        } finally {
            window.Element.prototype.scrollIntoView = realScroll;
        }
        comparePins('choices', got, CHOICE_PINS.choices);
    },
};

// --- The frames (custom controls and plugin panels), as a page draws them ---
//
// The frame pins drive a custom control or a plugin panel the way a page and
// the page inside the frame do: drawn on a page, the frame's load, messages
// from the frame, state pushed to it, a file that is not there. They record
// what the panel did in reply -- what it drew, what it told the frame, what it
// sent the server, what it warned, whether the person counted as active, which
// listeners it added and removed -- and compare it with panel_frame_pins.json,
// recorded from the code before the frames moved, the way the paint and level
// pins are.
const FRAME_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_frame_pins.json'), 'utf8'));

// The Programmer session bridge, compared with panel_session_pins.json,
// recorded from the code before it moved.
const SESSION_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_session_pins.json'), 'utf8'));

const FRAME_STATE = {
    'device.dsp1.mute': true, 'device.dsp10.mute': false, 'device.dsp1.zone.2.level': -10,
    'device.7.power': 'on', 'var.vol': 5, 'var.vol_max': 9, 'var.3': 'z',
    'plugin.p1.x': 1, 'plugin.p10.x': 2, 'plugin.p1': 3, 'system.time': 't', 'ui.b1.label': 'L',
};
const FRAME_GRANT = { devices: ['dsp1', 7], variables: ['vol', 3], macros: true, navigate: true };
const FRAME_ODD_GRANT = { devices: 'dsp1', variables: null, macros: 'true', navigate: 1 };

/** Every message a frame sends in the pins, in order: the bridge's whole vocabulary and its edges. */
const FRAME_MESSAGES = [
    null, {}, { type: '' }, 'text', { type: 'openavc:unknown' },
    { type: 'openavc:activity' },
    { type: 'openavc:action' },
    { type: 'openavc:action', action: 'device.command', device: 'dsp1', command: 'mute', params: { ch: 1 } },
    { type: 'openavc:action', action: 'device.command', device: 'dsp1', command: 'mute' },
    { type: 'openavc:action', action: 'device.command', device: 7, command: 'on' },
    { type: 'openavc:action', action: 'device.command', device: 'dsp10', command: 'on' },
    { type: 'openavc:action', action: 'device.command', device: 'dsp1' },
    { type: 'openavc:action', action: 'device.command', command: 'on' },
    { type: 'openavc:action', action: 'state.set', key: 'var.vol', value: 3 },
    { type: 'openavc:action', action: 'state.set', key: 'var.vol_max', value: 3 },
    { type: 'openavc:action', action: 'state.set', key: 'var.3', value: 'x' },
    { type: 'openavc:action', action: 'state.set', key: 'plugin.p1.x', value: 1 },
    { type: 'openavc:action', action: 'state.set', key: 'plugin.p10.x', value: 1 },
    { type: 'openavc:action', action: 'state.set', key: 'plugin.p1', value: 1 },
    { type: 'openavc:action', action: 'state.set', key: 'device.dsp1.mute', value: true },
    { type: 'openavc:action', action: 'state.set', value: 1 },
    { type: 'openavc:action', action: 'state.set', key: '', value: 1 },
    { type: 'openavc:action', action: 'state.set', key: ['var.vol'], value: 1 },
    { type: 'openavc:action', action: 'macro.run', macro: 'system_on' },
    { type: 'openavc:action', action: 'macro.run', macro: 42 },
    { type: 'openavc:action', action: 'macro.run' },
    { type: 'openavc:action', action: 'ui.press', element: 'x' },
    { type: 'openavc:navigate', page: 'admin' },
    { type: 'openavc:navigate' },
    { type: 'openavc:navigate', page: '' },
    { type: 'openavc:error', message: 'ReferenceError: x' },
    { type: 'openavc:error' },
    { type: 'openavc:error', message: 12345 },
    { type: 'openavc:error', message: 'y'.repeat(250) },
];

/**
 * A frame element on a page of its own, live unless `edit`, with a recorder.
 * `answer(url, init)` is what a fetch gets back (a value, a promise, or a throw);
 * `before(app)` runs before the page is drawn. `take()` returns, and clears,
 * everything the panel did since the last take.
 */
// The theme a frame case's server answers with, when one is set: what the
// panel puts on the document and tells the frame.
let frameTheme = null;

function frameMount(def, { edit, answer, before, page } = {}) {
    const r = { ws: [], warn: [], posted: [], toParent: [], fetched: [], listen: [], rejected: [], idle: 0 };
    const onRejection = (e) => r.rejected.push(String(e && e.message));
    process.on('unhandledRejection', onRejection);
    const saved = {
        warn: window.console.warn, fetch: window.fetch,
        add: window.addEventListener, remove: window.removeEventListener,
    };
    window.console.warn = (...a) => r.warn.push(a.map(String).join(' '));
    window.fetch = async (url, init) => {
        // An earlier scenario's access check-in can still be polling; it is
        // not the frame's request, and whether it lands here is timing.
        if (String(url).includes('/api/panel/access')) return saved.fetch(url, init);
        r.fetched.push(init === undefined ? String(url) : `${url} ${JSON.stringify(init)}`);
        if (frameTheme && String(url).includes('/api/themes/')) {
            return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(frameTheme)) };
        }
        return answer ? answer(String(url), init) : { ok: true, status: 200, json: async () => ({}) };
    };
    window.addEventListener = function (type, fn, ...rest) {
        if (type === 'message') r.listen.push(`+${r.handlerName(fn)}`);
        return saved.add.call(this, type, fn, ...rest);
    };
    window.removeEventListener = function (type, fn, ...rest) {
        if (type === 'message') r.listen.push(`-${r.handlerName(fn)}`);
        return saved.remove.call(this, type, fn, ...rest);
    };
    const names = new Map();
    r.handlerName = (fn) => {
        if (!names.has(fn)) names.set(fn, `h${names.size + 1}`);
        return names.get(fn);
    };
    r.restore = () => {
        process.off('unhandledRejection', onRejection);
        window.console.warn = saved.warn;
        window.fetch = saved.fetch;
        window.addEventListener = saved.add;
        window.removeEventListener = saved.remove;
    };
    const app = mkApp();
    app.editMode = !!edit;
    app.ws = { readyState: 1, send: (m) => r.ws.push(JSON.parse(m)) };
    app._postToParent = (m) => r.toParent.push(m);
    app.resetIdleTimer = () => { r.idle += 1; };
    app.state = { ...FRAME_STATE };
    if (before) before(app);
    if (page) {
        app.uiDef = { settings: {}, master_elements: [], pages: [page] };
        app.uiSettings = {};
        app.currentPage = page.id;
        app.snapshotReceived = true;
        app.renderCurrentPage();
    } else {
        renderProject(app, project({
            elements: [def, { id: 'lbl', type: 'label', text: 'x' }],
            placements: { [def.id]: { x: 5, y: 5, w: 40, h: 40 }, lbl: { x: 50, y: 5, w: 20, h: 10 } },
        }));
    }
    r.app = app;
    r.node = () => app.root.querySelector(`[data-element-id="${page ? page.id : def.id}"]`);
    r.take = () => {
        const out = {};
        for (const k of ['ws', 'warn', 'posted', 'toParent', 'fetched', 'listen', 'rejected']) {
            if (r[k].length) out[k] = r[k].splice(0);
        }
        if (r.idle) { out.idle = r.idle; r.idle = 0; }
        if (app._lastTouchedElementId != null) { out.touched = app._lastTouchedElementId; app._lastTouchedElementId = null; }
        return out;
    };
    /** Point the frame's window at the recorder (or at nothing, `null`). */
    r.window = (present = true) => {
        const iframe = r.node()?.querySelector('iframe');
        if (!iframe) return null;
        const value = present ? { postMessage: (m, origin) => r.posted.push([m, origin]) } : null;
        Object.defineProperty(iframe, 'contentWindow', { value, configurable: true });
        return value;
    };
    return r;
}

// --- The choices (a list, a dropdown, a text field), as a page draws them ---
//
// Each is drawn on a page by levelMount's recorder, taken through
// choiceReadings and then its own gestures, and compared with
// panel_choice_pins.json, recorded from the code before they moved, and
// recorded again (PAINT_PINS_RECORD) when a tapped list row came to light at
// once and a static list to light the row it reports, and when a lit row's
// words came to be picked to read on its fill.
const CHOICE_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_choice_pins.json'), 'utf8'));
const CHOICE_KEY = 'device.d.v';

/** The readings every choice pin case is taken through, the device going away and back. */
function choiceReadings(m, key) {
    m.look();
    for (const value of ['b', null, 'zz', null]) { m.set(key, value); m.look(); }
    m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' }); m.look();
    m.set(key, 'a'); m.look();
    m.set({ 'device.d.connected': true, 'device.d.presence': 'online' }); m.look();
    m.set(key, undefined); m.look();
    for (const value of [0, '', 'a', true, 7]) { m.set(key, value); m.look(); }
}

/** Resolves the token fetch a case holds open (token_after_removal). */
let pendingToken = () => {};

/** Microtasks and the promise chains a fetch starts, run out. */
async function settle() {
    for (let i = 0; i < 6; i++) await Promise.resolve();
    await new Promise((resolve) => setImmediate(resolve));
}

/** One frame pin case, end to end; a throw is pinned as its last step. */
async function frameCase(got, name, def, opts = {}, extra) {
    const steps = [];
    let r;
    try {
        r = frameMount(def, opts);
        const node = r.node();
        steps.push({ drawn: nodeSnapshot(node), ...r.take() });
        const id = def ? def.id : opts.page.id;
        steps.push({
            mapped: r.app.elementMap[id]?.el === node && (!def || r.app.elementMap[id]?.elementDef === def),
            grant: node._grant ?? null, own: node._ownNamespace ?? null, config: node._pluginConfig ?? null,
            bridge: typeof node._pluginMessageHandler, held: r.app._pluginMessageHandlers.has(node._pluginMessageHandler),
            handlers: r.app._pluginMessageHandlers.size,
        });
        const iframe = node.querySelector('iframe');
        if (iframe) {
            await settle();
            steps.push({ fileCheck: r.take(), drawn: nodeSnapshot(node) });
            const win = r.window();
            iframe.dispatchEvent(new window.Event('load'));
            await settle();
            steps.push({ load: r.take(), drawn: nodeSnapshot(node) });
            if (extra?.afterLoad) { await extra.afterLoad(r, node, iframe); steps.push({ afterLoad: r.take() }); }
            const fire = (data, source = win) => node._pluginMessageHandler({ source, data });
            for (const data of FRAME_MESSAGES) {
                fire(data);
                steps.push({ msg: JSON.stringify(data)?.slice(0, 60) ?? 'undefined', ...r.take() });
            }
            fire({ type: 'openavc:action', action: 'device.command', device: 'dsp1', command: 'x' }, {});
            steps.push({ wrongSource: r.take() });
            // Focus: a message counts as activity only while the frame has it.
            iframe.focus();
            fire({ type: 'openavc:activity' });
            steps.push({ focused: document.activeElement === iframe, ...r.take() });
            for (const data of [null, {}, { type: '' }]) fire(data);
            steps.push({ focusedTypeless: r.take() });
            Object.defineProperty(document, 'activeElement', { get() { throw new Error('no focus here'); }, configurable: true });
            try { fire({ type: 'openavc:activity' }); } finally { delete document.activeElement; }
            steps.push({ focusThrows: r.take() });
            iframe.blur();
            // The grant is read off the element when a message arrives.
            const placed = node._grant;
            node._grant = { devices: ['dsp10'], variables: [], macros: false, navigate: false };
            fire({ type: 'openavc:action', action: 'device.command', device: 'dsp10', command: 'on' });
            fire({ type: 'openavc:action', action: 'device.command', device: 'dsp1', command: 'on' });
            node._grant = undefined;
            fire({ type: 'openavc:action', action: 'device.command', device: 'dsp10', command: 'on' });
            fire({ type: 'openavc:navigate', page: 'p' });
            steps.push({ regranted: r.take() });
            node._grant = { devices: ['dsp10'], variables: ['vol_max'], macros: false, navigate: true };
            r.app.handleMessage({ type: 'state.update', changes: { 'device.dsp10.mute': 'r', 'device.dsp1.mute': 'r', 'var.vol_max': 'r', 'var.vol': 'r' } });
            fire({ type: 'openavc:request-init' });
            await settle();
            steps.push({ regrantedReads: r.take() });
            node._grant = placed;
            // State pushed to the frame: the same scope as its opening snapshot.
            r.app.handleMessage({ type: 'state.update', changes: Object.fromEntries(Object.keys(FRAME_STATE).map((k) => [k, `${k}!`])) });
            r.app.handleMessage({ type: 'state.delete', keys: Object.keys(FRAME_STATE) });
            steps.push({ pushed: r.take() });
            // Asking for the opening message again, after the panel's state was
            // replaced whole, as a reconnect's snapshot does.
            r.app.state = { 'device.dsp1.mute': 'replaced', 'var.vol': 9, 'plugin.p1.x': 'replaced', 'device.other.z': 1 };
            fire({ type: 'openavc:request-init' });
            await settle();
            steps.push({ reinit: r.take(), drawn: nodeSnapshot(node) });
            // A frame that has gone away is told nothing.
            r.window(false);
            r.app.handleMessage({ type: 'state.update', changes: { 'var.vol': 1 } });
            fire({ type: 'openavc:request-init' }, null);
            await settle();
            steps.push({ gone: r.take() });
            r.window();
        }
        // The page redrawn: every frame's listener goes, the new frames listen again.
        r.app.renderCurrentPage();
        await settle();
        steps.push({ redrawn: r.take(), handlers: r.app._pluginMessageHandlers.size });
    } catch (e) {
        steps.push({ threw: String(e && e.message), at: (e && e.stack || '').split('\n')[1]?.trim() });
    } finally {
        if (r) r.restore();
    }
    got[name] = steps;
}

/** A fake resource timeline that reports a frame's status, installed before the app is made. */
function withStatusTimeline(run, { throwsOnObserve, noStatus } = {}) {
    const delivered = [];
    window.PerformanceResourceTiming = function PerformanceResourceTiming() {};
    if (!noStatus) window.PerformanceResourceTiming.prototype.responseStatus = 0;
    window.PerformanceObserver = class {
        constructor(cb) { this.cb = cb; delivered.push(this); }
        observe(opts) { if (throwsOnObserve) throw new Error('not here'); this.opts = opts; }
    };
    const deliver = (entries) => {
        for (const o of delivered) o.cb({ getEntries: () => entries });
    };
    return Promise.resolve(run(deliver, delivered)).finally(() => {
        delete window.PerformanceResourceTiming;
        delete window.PerformanceObserver;
    });
}

const customDef = (id, extra) => ({ id, type: 'custom', custom_file: 'map/index.html', ...extra });
const pluginDef = (id, extra) => ({ id, type: 'plugin', plugin_id: 'p1', plugin_type: 'panel', ...extra });
const PLUGIN_EXTENSIONS = {
    p1: { panel: {
        sandbox_permissions: ['allow-forms', 'allow-scripts', 'allow-forms', 'allow-popups'],
        allow_features: ['camera', 'microphone'], ext_auth: true,
    } },
};

// --- The panel's own time, moved by hand -------------------------------------
//
// The gauge and meter pins, the clock's and the keypad's read the wall clock
// (`new Date()`, `Date.now()`) and the timers (`setTimeout`, `setInterval`).
// withFakeTime replaces all of them on the panel's window for one run, starting
// at `start` (a UTC instant) in the time zone `tz`, so a pin reads the same on
// any machine. `advance(ms)` runs every timer and interval that falls due, in
// time order.
//
// Every timer a run fires costs real time, and the whole harness shares one
// limit (tests/test_panel_js.py), so one run fires at most FAKE_TIMER_BUDGET of
// them. Hours of a once-a-second interval fired one by one were most of the
// harness's time: a wait that long between two looks is leap's.

// One count of timer ids for every fake clock. A panel an earlier scenario
// made can still clear the timer it holds, by id, from a listener left on the
// document; ids counted afresh per clock would let it clear a timer the
// scenario now running set.
let fakeTimerSeq = 0;

const FAKE_TIMER_BUDGET = 2000;

function withFakeTime(run, { start = Date.UTC(2026, 0, 15, 14, 5, 9, 250), tz = 'UTC' } = {}) {
    const RealDate = window.Date;
    const real = {
        setTimeout: window.setTimeout, clearTimeout: window.clearTimeout,
        setInterval: window.setInterval, clearInterval: window.clearInterval,
    };
    const realTz = process.env.TZ;
    process.env.TZ = tz;
    let now = start;
    const timers = new Map();
    class FakeDate extends RealDate {
        constructor(...args) { if (args.length === 0) super(now); else super(...args); }
        static now() { return now; }
    }
    const schedule = (fn, ms, every) => {
        fakeTimerSeq += 1;
        const step = Math.max(0, Number(ms) || 0);
        timers.set(fakeTimerSeq, { at: now + step, fn, every: every ? Math.max(1, step) : 0 });
        return fakeTimerSeq;
    };
    window.Date = FakeDate;
    window.setTimeout = (fn, ms) => schedule(fn, ms, false);
    window.setInterval = (fn, ms) => schedule(fn, ms, true);
    window.clearTimeout = (id) => { timers.delete(id); };
    window.clearInterval = (id) => { timers.delete(id); };
    let fired = 0;
    const advance = (ms) => {
        const until = now + ms;
        for (;;) {
            const due = [...timers].filter(([, t]) => t.at <= until)
                .sort((a, b) => a[1].at - b[1].at || a[0] - b[0])[0];
            if (!due) break;
            fired += 1;
            if (fired > FAKE_TIMER_BUDGET) {
                throw new Error(`this run fired more than ${FAKE_TIMER_BUDGET} fake timers; wait with leap(ms) between two looks`);
            }
            const [id, t] = due;
            now = t.at;
            if (t.every) t.at += t.every; else timers.delete(id);
            t.fn();
        }
        now = until;
    };
    // A long wait between two looks: an interval due more than once in it
    // runs once, at the last time it falls due, which is the run whose
    // drawing the next look sees; everything else runs as advance runs it.
    const leap = (ms) => {
        const until = now + ms;
        for (const t of timers.values()) {
            if (t.every && t.at <= until) t.at += Math.floor((until - t.at) / t.every) * t.every;
        }
        advance(ms);
    };
    const restore = () => {
        window.Date = RealDate;
        Object.assign(window, real);
        if (realTz === undefined) delete process.env.TZ; else process.env.TZ = realTz;
    };
    let out;
    try {
        out = run(advance, { pending: () => timers.size, leap });
    } catch (e) {
        restore();
        throw e;
    }
    // A run that returns a promise keeps the clock until it settles.
    if (out && typeof out.then === 'function') return out.finally(restore);
    restore();
    return out;
}

// --- The gauge and the level meter, as a page draws them ---------------------
//
// Each drawn on a page by levelMount's recorder (theme defaults or the design
// canvas where a case says), taken through meterReadings with the clock moving
// between readings (the meter's peak hold reads it), then a page redraw, a
// refusal redraw and the peak hold's window; compared with
// panel_meter_pins.json, recorded from the code before they moved.

const METER_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_meter_pins.json'), 'utf8'));
const METER_KEY = 'device.d.v';

function meterReadings(m, key, advance) {
    m.look();
    for (const value of [-30, -6, -1, 5, -70, 60, 250, -5, 0, null, 33.333, 0.05, -0.04, 72.6]) {
        m.set(key, value); advance(400); m.look();
    }
    m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' }); m.look();
    m.set(key, 30); m.look();
    m.set({ 'device.d.connected': true, 'device.d.presence': 'online' }); m.look();
    m.set(key, undefined); m.look();
    for (const value of ['55', '-20', ' 7 ', true, false, '', 'abc', 1e21, -1e-9, 42]) {
        m.set(key, value); advance(400); m.look();
    }
}

function meterGestures(m, key, advance) {
    m.app.renderCurrentPage(); m.look();
    m.set(key, -12); m.look();
    m.app._redrawElement(m.id); m.look();
    m.set(key, -10); m.look();
    advance(100); m.set(key, -40); m.look();
    advance(100); m.set(key, -40.5); m.look();
    advance(1500); m.set(key, -41); m.look();
    advance(10); m.set(key, -50); m.look();
    advance(5000); m.app._redrawElement(m.id); m.look();
    // The default hold's edge: inside it, exactly at it, just past it.
    advance(5000); m.set(key, -5); m.look();
    advance(1450); m.set(key, -45); m.look();
    advance(50); m.set(key, -46); m.look();
    advance(1); m.set(key, -47); m.look();
}

Object.assign(tests, {
    meters_draw_and_show_readings_as_today() {
        const got = {};
        const bound = { bindings: { show: { value: { key: METER_KEY } } } };
        const gauge = (id, extra) => ({ id, type: 'gauge', label: 'Level', ...bound, ...extra });
        const meter = (id, extra) => ({ id, type: 'level_meter', label: 'Mic', ...bound, ...extra });
        const live = { 'device.d.connected': true, 'device.d.presence': 'online' };
        const themeDefaults = (app) => {
            app.theme.elementDefaults = {
                gauge: { gauge_color: '#0a0a0a', gauge_bg_color: '#1b1b1b', tick_count: 3, show_value: false, text_color: '#2c2c2c' },
                level_meter: { meter_segments: 6, show_peak: false, green_to: -30, yellow_to: -10, peak_hold_ms: 200 },
            };
        };
        const cases = [
            [gauge('g_plain', { min: 0, max: 100, unit: '%' })],
            [gauge('g_defaults', { label: undefined })],
            [gauge('g_zones', {
                min: 0, max: 100, display_decimals: 2,
                zones: [{ from: 0, to: 30, color: '#00ff00' }, { from: 30, to: 70, color: '#ffff00' }, { from: 60, to: 100, color: '#ff0000' }],
            })],
            [gauge('g_zones_empty', { zones: [] })],
            [gauge('g_zones_object', { zones: { from: 0, to: 100, color: '#ff0000' } })],
            [gauge('g_negative', { min: -20, max: 20, arc_angle: 180, display_decimals: 0, unit: ' dB' })],
            [gauge('g_flat', { min: 50, max: 50 })],
            [gauge('g_inverted', { min: 100, max: 0 })],
            [gauge('g_text_range', { min: '9', max: '10' })],
            [gauge('g_null_range', { min: null, max: null, unit: null, arc_angle: null })],
            [gauge('g_style', { style: {
                gauge_color: '#123456', gauge_bg_color: '#654321', gauge_width: 4,
                show_value: false, show_ticks: false, text_color: '#abcdef',
            } })],
            [gauge('g_one_tick', { style: { tick_count: 1 } })],
            [gauge('g_seven_ticks', { style: { tick_count: 7, gauge_width: 0, show_value: true } })],
            [gauge('g_full_circle', { arc_angle: 360 })],
            [gauge('g_no_arc', { arc_angle: 0 })],
            [gauge('g_decimals_text', { display_decimals: 'x' })],
            [gauge('g_decimals_big', { display_decimals: 25 })],
            [gauge('g_decimals_negative', { display_decimals: -3, unit: 'V' })],
            [gauge('g_unbound', { bindings: undefined })],
            [gauge('g_themed', { style: { gauge_width: 10 } }), { before: themeDefaults }],
            [gauge('g_design', { min: 0, max: 10 }), { edit: true }],
            [meter('m_plain', {})],
            [meter('m_horizontal', { orientation: 'horizontal', style: { meter_segments: 10, green_to: -20, yellow_to: -6 } })],
            [meter('m_no_peak', { style: { show_peak: false } })],
            [meter('m_whole_steps', { min: -24, max: 0, style: { meter_segments: 25 } })],
            [meter('m_one_segment', { style: { meter_segments: 1 } })],
            [meter('m_flat', { min: 0, max: 0 })],
            [meter('m_inverted', { min: 0, max: -60 })],
            [meter('m_text_range', { min: '-60', max: '0' })],
            [meter('m_null_range', { min: null, max: null, orientation: null })],
            [meter('m_hold', { style: { peak_hold_ms: 500 } })],
            [meter('m_positive', { min: 0, max: 100, style: { green_to: 50, yellow_to: 80, meter_segments: 8 } })],
            [meter('m_odd_orientation', { orientation: 'diagonal', label: '' })],
            [meter('m_unbound', { bindings: undefined })],
            [meter('m_themed', { style: { meter_segments: 3 } }), { before: themeDefaults }],
            [meter('m_design', {}), { edit: true }],
        ];
        for (const [def, opts] of cases) {
            withFakeTime((advance) => {
                let m;
                try {
                    m = levelMount(def, { state: live, ...opts });
                    m.id = def.id;
                    meterReadings(m, METER_KEY, advance);
                    meterGestures(m, METER_KEY, advance);
                } catch (e) {
                    (m ? m.steps : []).push({ threw: String(e && e.message) });
                }
                got[def.id] = m ? m.steps : [{ threw: 'mount' }];
            });
        }
        comparePins('meters', got, METER_PINS.meters);
    },
});

// --- The clock, as a page draws it -------------------------------------------
//
// Each clock drawn on a page by levelMount's recorder at a fixed instant, in a
// fixed time zone, then taken through the seconds, a minute, its state keys
// changing, a page redraw (a meeting keeps its start) and the hours; the
// local-time cases again across Sunday midnight and noon and in a zone that
// is not UTC. No case reads a named zone at midnight, whose hour Intl has written as
// 24 in some versions. Compared with panel_clock_pins.json, recorded from the
// code before it moved.

const CLOCK_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_clock_pins.json'), 'utf8'));

function clockCases(at) {
    const iso = (ms) => new window.Date(at + ms).toISOString();
    const clock = (id, extra) => ({ id, type: 'clock', ...extra });
    return [
        clock('t_default'), clock('t_time', { clock_mode: 'time' }), clock('t_date', { clock_mode: 'date' }),
        clock('t_datetime', { clock_mode: 'datetime' }), clock('t_12', { format: '12' }), clock('t_24', { format: '24' }),
        clock('t_tokens', { format: 'dddd ddd HH H hh h mm ss A a YYYY MMMM MMM MM M DD D' }),
        clock('t_literal', { format: 'Doors at h:mm a, Meeting MM' }),
        clock('t_empty_format', { format: '' }), clock('t_unknown_mode', { clock_mode: 'current_time' }),
        clock('t_ny', { timezone: 'America/New_York', format: 'ddd h:mm:ss A' }),
        clock('t_kolkata', { timezone: 'Asia/Kolkata', format: 'YYYY-MM-DD HH:mm dddd' }),
        clock('t_bad_zone', { timezone: 'Invalid/Zone', format: 'HH:mm:ss' }),
        clock('d_kolkata', { clock_mode: 'date', timezone: 'Asia/Kolkata' }),
        clock('dt_ny', { clock_mode: 'datetime', timezone: 'America/New_York' }),
        clock('cd_target', { clock_mode: 'countdown', target_time: iso(3 * 3600000 + 125600) }),
        clock('cd_key', { clock_mode: 'countdown', target_time: iso(7200000), bindings: { show: { value: { key: 'var.end' } } } }),
        clock('cd_start_key', { clock_mode: 'countdown', start_key: 'var.end' }),
        clock('cd_past', { clock_mode: 'countdown', target_time: iso(-5000) }),
        clock('cd_none', { clock_mode: 'countdown' }), clock('cd_garbage', { clock_mode: 'countdown', target_time: 'soon' }),
        clock('el_start', { clock_mode: 'elapsed', start_key: 'var.t0' }), clock('el_none', { clock_mode: 'elapsed' }),
        clock('el_target_only', { clock_mode: 'elapsed', target_time: iso(-60000) }),
        clock('t_number_format', { format: 7, timezone: 'UTC' }),
        clock('c_faded_picture', { style: { background_image: 'room.png', background_opacity: 0.5 } }),
        clock('el_key_only', { clock_mode: 'elapsed', bindings: { show: { value: { key: 'var.t0' } } } }),
        clock('mt_default', { clock_mode: 'meeting' }), clock('mt_one', { clock_mode: 'meeting', duration_minutes: 1 }),
        clock('mt_zero', { clock_mode: 'meeting', duration_minutes: 0 }), clock('mt_text', { clock_mode: 'meeting', duration_minutes: '2' }),
        clock('c_style', { style: { text_color: '#ff0000', font_size: 30, bg_color: '#000000' } }),
        clock('c_themed', { clock_mode: 'date' }), clock('c_design', { clock_mode: 'meeting', duration_minutes: 5 }),
    ];
}

function clockTicks(m, at, advance, leap) {
    const iso = (ms) => new window.Date(at + ms).toISOString();
    m.look();
    advance(1000); m.look();
    advance(59000); m.look();
    m.set('var.end', iso(90000)); m.set('var.t0', iso(-3725000)); advance(1000); m.look();
    m.set('var.end', ''); advance(1000); m.look();
    m.set('var.end', 'later'); m.set('var.t0', 'garbage'); advance(1000); m.look();
    m.set('var.end', null); m.set('var.t0', iso(600000)); advance(1000); m.look();
    m.set('var.end', 0); m.set('var.t0', false); advance(1000); m.look();
    m.set('var.end', false); m.set('var.t0', 0); advance(1000); m.look();
    // A redraw between two ticks: the new clocks tick from it, and the old
    // ones (`o`, what the node drawn before shows afterwards) never again.
    advance(400);
    const before = m.node();
    m.app.renderCurrentPage(); m.look();
    advance(700); m.look();
    advance(29300); m.look();
    m.steps.push({ o: before.textContent });
    leap(3600000); m.look();
    leap(10800000); m.look();
}

Object.assign(tests, {
    clock_draws_and_ticks_as_today() {
        const got = {};
        // Each case on a clock of its own, from the same instant.
        const run = (pass, start, tz, keep) => {
            const ids = clockCases(start).map((d) => d.id).filter((id) => !keep || keep.includes(id));
            for (const id of ids) withFakeTime((advance, { leap }) => {
                const def = clockCases(start).find((d) => d.id === id);
                let m;
                try {
                    m = levelMount(def, {
                        state: { 'device.d.connected': true, 'device.d.presence': 'online' },
                        edit: def.id === 'c_design',
                        before: def.id === 'c_themed' ? (app) => { app.theme.elementDefaults = { clock: { text_color: '#00ff00', font_size: 12 } }; } : undefined,
                    });
                    clockTicks(m, start, advance, leap);
                } catch (e) {
                    (m ? m.steps : []).push({ threw: String(e && e.message) });
                    if (!m) got[`${pass}:${def.id}`] = [{ threw: 'mount', message: String(e && e.message) }];
                }
                if (m) got[`${pass}:${def.id}`] = m.steps;
            }, { start, tz });
        };
        const afternoon = Date.UTC(2026, 0, 15, 14, 5, 9, 250);
        run('utc', afternoon, 'UTC');
        const local = ['t_default', 't_date', 't_datetime', 't_12', 't_24', 't_tokens', 't_literal', 'mt_one', 'd_kolkata', 'dt_ny'];
        run('kolkata', afternoon, 'Asia/Kolkata', local);
        run('midnight', Date.UTC(2026, 0, 18, 23, 59, 58, 500), 'UTC', local);
        run('noon', Date.UTC(2026, 6, 4, 11, 59, 58, 500), 'UTC', local);
        comparePins('clock', got, CLOCK_PINS.clock);
    },

    // The clocks share one interval, started by the first one drawn, so a
    // clock drawn later ticks on its second; a dismissed overlay stops the
    // clocks inside it, a container's too, and no other.
    clocks_share_one_interval_and_an_overlay_stops_its_own() {
        withFakeTime((advance) => {
            const app = mkApp();
            const shown = (node) => node.querySelector('.clock-display').textContent;
            const first = app.renderClock({ id: 'a', type: 'clock', format: 'HH:mm:ss' });
            advance(400);
            const second = app.renderClock({ id: 'b', type: 'clock', format: 'HH:mm:ss' });
            app.root.append(first, second);
            advance(700);
            assert(shown(first) === '14:05:10' && shown(second) === '14:05:10',
                `both tick on the first clock's second, got ${shown(first)} and ${shown(second)}`);
            app.uiDef = { settings: {}, master_elements: [], pages: [{
                id: 'ov2', name: 'Overlay', page_type: 'overlay',
                elements: [el('grp', 'group'), el('c', 'clock', { format: 'HH:mm:ss', parent: 'grp' })],
                layouts: [{ id: 'landscape', orientation: 'landscape', primary: true, placements: {
                    grp: { x: 0, y: 0, w: 100, h: 100 }, c: { x: 0, y: 0, w: 50, h: 50 },
                }, hidden: [] }],
            }] };
            app.navigateToPage('ov2');
            const nested = document.querySelector('.panel-overlay [data-element-id="grp"] [data-element-id="c"]');
            assert(nested, 'the clock is drawn inside its container on the overlay');
            advance(1000);
            const frozen = shown(nested);
            app.dismissOverlay();
            advance(2000);
            assert(shown(nested) === frozen, `a clock inside a container on the overlay stops, got ${shown(nested)}`);
            assert(shown(first) === '14:05:13', `the page's clock keeps ticking, got ${shown(first)}`);
            app.dismissAllOverlays();
        });
    },
});

// --- The keypad, as a page draws it ------------------------------------------
//
// Each keypad drawn on a page by levelMount's recorder, on the panel's own
// clock, then pressed: digits past its limit, Enter, Clear with a send
// pending, the pauses an auto send waits for, the phone keys, and a page
// redraw while a send is pending; every press and pause looked at, with the
// frames sent. Compared with panel_keypad_pins.json, recorded from the code
// before it moved.

const KEYPAD_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_keypad_pins.json'), 'utf8'));

function keypadPresses(m, advance) {
    // `d`: a press whose click default was not prevented; `e`: what a key's
    // handler threw (reported to the window, never to the press).
    const errors = [];
    const onError = (ev) => { errors.push(String(ev.message)); ev.preventDefault(); };
    const press = (label) => {
        const key = [...m.node().querySelectorAll('.keypad-key')].find((b) => b.getAttribute('aria-label') === label);
        const ev = new window.MouseEvent('click', { bubbles: true, cancelable: true });
        if (key) key.dispatchEvent(ev);
        m.look();
        const step = m.steps[m.steps.length - 1];
        if (key && !ev.defaultPrevented) step.d = 'not prevented';
        if (errors.length) step.e = errors.splice(0);
    };
    const wait = (ms) => { advance(ms); m.look(); };
    window.addEventListener('error', onError);
    try {
        m.look();
        press('Key 1'); press('Key 2'); wait(1000); press('Key 3'); wait(299); press('Key 4'); press('Key 5');
        press('Enter'); wait(2000);
        press('Key 7'); press('Clear'); wait(2000);
        press('Key 8'); press('Key 9'); wait(1499); wait(1); wait(200);
        press('Key 0'); press('Enter'); press('Enter');
        press('Star'); press('Hash'); press('Key 6'); wait(10);
        m.app.renderCurrentPage(); m.look(); wait(2000);
        press('Key 2'); press('Key 3'); press('Key 4'); press('Key 5'); press('Key 6'); wait(1600);
        press('Clear'); press('Clear'); press('Enter'); wait(3000);
        // A pause shorter than the send delay between two keys, and a Clear
        // between them: only the last key's wait sends.
        press('Key 1'); wait(1000); press('Key 2'); wait(600); wait(1000);
        press('Clear'); press('Key 7'); wait(1000); press('Clear'); press('Key 8'); wait(600); wait(1000);
        // The panel's send is the one in place when a key is pressed.
        m.app.send = (frame) => m.sent.push({ ...frame, late: true });
        press('Clear'); press('Key 3'); press('Key 1'); press('Enter'); wait(3000);
    } finally {
        window.removeEventListener('error', onError);
    }
}

Object.assign(tests, {
    keypad_draws_and_sends_as_today() {
        const got = {};
        const keypad = (id, extra) => ({ id, type: 'keypad', label: 'PIN', ...extra });
        const cases = [
            [keypad('k_plain')], [keypad('k_no_label', { label: undefined })], [keypad('k_phone', { keypad_style: 'phone' })],
            [keypad('k_style_odd', { keypad_style: 'PHONE' })], [keypad('k_masked', { mask_display: true })],
            [keypad('k_mask_truthy', { mask_display: 'yes' })], [keypad('k_no_display', { show_display: false })],
            [keypad('k_display_falsy', { show_display: 0 })],
            [keypad('k_auto', { auto_send: true })], [keypad('k_auto_short', { auto_send: true, digits: 2, auto_send_delay_ms: 300 })],
            [keypad('k_auto_phone', { auto_send: true, keypad_style: 'phone', digits: 3 })],
            [keypad('k_auto_zero_delay', { auto_send: true, auto_send_delay_ms: 0 })],
            [keypad('k_auto_null', { auto_send: null, digits: null, auto_send_delay_ms: null })],
            [keypad('k_digits_text', { digits: '3' })], [keypad('k_digits_zero', { digits: 0 })],
            [keypad('k_digits_six', { digits: 6, mask_display: true })],
            [keypad('k_auto_digits_text', { auto_send: true, digits: '3' })],
            [keypad('k_auto_digits_fraction', { auto_send: true, digits: 2.5 })],
            [{ id: 7, type: 'keypad' }],
            [keypad('k_style', { style: { bg_color: '#101010', text_color: '#fafafa', font_size: 22 } })],
            [keypad('k_themed'), { before: (app) => { app.theme.elementDefaults = { keypad: { bg_color: '#202020', border_radius: 9 } }; } }],
            [keypad('k_design', { auto_send: true }), { edit: true }],
        ];
        for (const [def, opts] of cases) {
            withFakeTime((advance) => {
                let m;
                try {
                    m = levelMount(def, { state: { 'device.d.connected': true, 'device.d.presence': 'online' }, ...opts });
                    keypadPresses(m, advance);
                } catch (e) {
                    (m ? m.steps : []).push({ threw: String(e && e.message) });
                }
                got[def.id] = m ? m.steps : [{ threw: 'mount' }];
            });
        }
        comparePins('keypad', got, KEYPAD_PINS.keypad);
    },
});

// --- Editing text in place on the design canvas --------------------------
//
// The Builder's canvas is this document in an iframe. A double-click there
// arrives as `openavc:editor-edit-text`, the words become editable where they
// sit, and the panel answers through postMessage: the edit opened, it was
// committed, it was refused, or a redraw closed it. These pins drive it the way
// the Builder does -- messages from a parent on this origin, keys and a blur on
// the node that took the caret, state arriving mid-edit, a redraw -- and record
// every message the panel posted and what the element showed, step by step, in
// panel_text_edit_pins.json.

const TEXT_EDIT_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_text_edit_pins.json'), 'utf8'));

/**
 * The Builder: a parent window on this origin that records what the panel
 * posts to it, and the root type size the canvas sets, which the text-size
 * report reads. Restored afterwards, so the harness window is its own parent
 * again.
 */
function withBuilderParent(run) {
    const posted = [];
    const ownParent = Object.getOwnPropertyDescriptor(window, 'parent');
    Object.defineProperty(window, 'parent', {
        value: { postMessage: (msg, target) => posted.push(target === window.location.origin ? msg : { msg, target }) },
        configurable: true,
    });
    const rootStyle = document.documentElement.style;
    const ownFontSize = rootStyle.fontSize;
    rootStyle.fontSize = '14px';
    try {
        return run(posted);
    } finally {
        rootStyle.fontSize = ownFontSize;
        if (ownParent) Object.defineProperty(window, 'parent', ownParent);
        else delete window.parent;
    }
}

/** A message from the Builder, as the panel's listener receives one. */
function fromBuilder(data) {
    const ev = new window.Event('message');
    Object.defineProperties(ev, {
        data: { value: data }, origin: { value: window.location.origin }, source: { value: window.parent },
    });
    window.dispatchEvent(ev);
}

/**
 * A page of `elements` on the design canvas, the Builder's listener in place,
 * and a recorder. `look()` notes the messages posted since the last look
 * (`m`), what changed on the subject element's nodes (`c`), the
 * contentEditable of the element and of the node holding the caret (`ce`),
 * which node has focus (`f`), the selection (`sel`), how many caret
 * stylesheets the document holds (`st`), and what a listener threw (`e`); a
 * key also notes whether its default was prevented (`d`) and whether it went
 * on to reach the page (`b`).
 * `decoy` puts a page before this one holding an element of the same id.
 */
function textEditMount(posted, elements, subject, { state, masters, edit = true, decoy } = {}) {
    const app = mkApp();
    app.editMode = edit;
    app.embedded = true;
    app._setupEditModeListener();
    const placements = {};
    elements.forEach((e, i) => { placements[e.id] = { x: 2 + (i % 4) * 24, y: 2 + Math.floor(i / 4) * 20, w: 22, h: 16 }; });
    const proj = project({ elements, placements });
    if (masters) proj.ui.master_elements = masters;
    if (decoy) proj.ui.pages.unshift({ ...proj.ui.pages[0], id: 'decoy', elements: decoy });
    app.state = { ...(state || {}) };
    app.uiDef = proj.ui;
    app.uiSettings = proj.ui.settings || {};
    app.currentPage = 'main';
    app.snapshotReceived = true;
    app.renderCurrentPage();
    const m = { app, seen: {}, steps: [], errors: [] };
    m.onError = (ev) => { m.errors.push(String(ev.message)); ev.preventDefault(); };
    window.addEventListener('error', m.onError);
    m.reached = false;
    m.onPageKey = () => { m.reached = true; };
    document.addEventListener('keydown', m.onPageKey);
    m.node = () => app.root.querySelector(`[data-element-id="${window.CSS.escape(subject)}"]`)
        || document.querySelector(`[data-element-id="${window.CSS.escape(subject)}"]`);
    m.editing = () => document.querySelector('[data-avc-text-editing]');
    const describe = (n) => {
        if (!n || n === document.body) return null;
        const host = n.closest && n.closest('[data-element-id]');
        return `${n.tagName.toLowerCase()}.${n.className || ''}@${host ? host.dataset.elementId : '-'}`;
    };
    m.look = (extra) => {
        const node = m.node();
        const now = node ? nodeSnapshot(node) : {};
        const changed = {};
        for (const k of new Set([...Object.keys(m.seen), ...Object.keys(now)])) {
            if (m.seen[k] !== now[k]) changed[k] = now[k] ?? null;
        }
        m.seen = now;
        const step = {};
        if (posted.length) step.m = posted.splice(0);
        if (Object.keys(changed).length) step.c = changed;
        const editing = m.editing();
        const ce = [node ? node.contentEditable ?? null : null, editing ? editing.contentEditable ?? null : null];
        if (ce.some((v) => v != null)) step.ce = ce;
        step.f = describe(document.activeElement);
        const sel = window.getSelection();
        if (sel && sel.rangeCount) step.sel = sel.toString();
        step.st = [...document.head.querySelectorAll('style')]
            .filter((s) => s.textContent.includes('[data-avc-text-editing]')).length;
        if (m.errors.length) step.e = m.errors.splice(0);
        if (extra) Object.assign(step, extra);
        m.steps.push(step);
    };
    m.open = (id = subject) => { fromBuilder({ type: 'openavc:editor-edit-text', elementId: id }); m.look(); };
    m.cancel = () => { fromBuilder({ type: 'openavc:editor-cancel-text' }); m.look(); };
    m.key = (key, opts = {}) => {
        const target = m.editing() || m.node();
        const ev = new window.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...opts });
        if (opts.isComposing) Object.defineProperty(ev, 'isComposing', { value: true });
        m.reached = false;
        target.dispatchEvent(ev);
        m.look({ d: ev.defaultPrevented ? 'prevented' : 'default', b: m.reached ? 'reached the page' : 'stopped' });
    };
    m.type = (text) => { const h = m.editing(); if (h) h.textContent = text; m.look(); };
    m.html = (html) => { const h = m.editing(); if (h) h.innerHTML = html; m.look(); };
    m.blur = (host) => { const h = host || m.editing(); if (h) h.dispatchEvent(new window.FocusEvent('blur')); m.look(); };
    m.redraw = () => { app.renderCurrentPage(); m.look(); };
    m.set = (key, value) => {
        if (value === undefined) delete app.state[key];
        else app.state[key] = value;
        app.evaluateAllBindings([key]);
        m.look();
    };
    m.done = () => {
        // Leave nothing open for the next case, and let go of the listener.
        window.removeEventListener('error', m.onError);
        document.removeEventListener('keydown', m.onPageKey);
        app.renderCurrentPage();
        app.editMode = false;
        posted.length = 0;
    };
    return m;
}

const LOOK_LABELS = { key: 'var.v', states: { on: { label: 'ON' }, off: { label: 'OFF' } } };

/** One text-edit pin case: mounted, `script` run, a throw pinned as its last step. */
function textEditCase(got, posted, name, elements, subject, opts, script) {
    let m;
    try {
        m = textEditMount(posted, elements, subject, opts);
        m.look();
        script(m);
    } catch (e) {
        (m ? m.steps : []).push({ threw: String(e && e.message) });
    }
    got[name] = m ? m.steps : [{ threw: 'mount' }];
    if (m) { try { m.done(); } catch (_) { /* pinned above */ } }
    posted.length = 0;
}

Object.assign(tests, {
    text_edits_open_commit_and_refuse_as_today() {
        const got = {};
        const btn = (id, extra) => ({ id, type: 'button', label: 'Mic Mute', ...extra });
        const caption = (type, extra) => ({ id: `cap_${type}`, type, label: 'Caption', ...extra });
        // On the harness's own clock: a clock control is one of the types
        // the gesture is not for, and it draws the time.
        withFakeTime(() => withBuilderParent((posted) => {
            const run = (name, elements, subject, opts, script) =>
                textEditCase(got, posted, name, elements, subject, opts, script);
            // A button's own words: space, Enter, unchanged, Escape, Tab, blur, an IME's Enter.
            run('btn_space_enter', [btn('b')], 'b', {}, (m) => {
                m.open(); m.key(' '); m.type('Mic On'); m.key('Enter'); m.key('Enter');
            });
            run('btn_unchanged', [btn('b')], 'b', {}, (m) => { m.open(); m.key('Enter'); });
            run('btn_escape', [btn('b')], 'b', {}, (m) => { m.open(); m.type('Gone'); m.key('Escape'); m.key('Enter'); });
            run('btn_tab', [btn('b')], 'b', {}, (m) => { m.open(); m.type('Tabbed'); m.key('Tab'); });
            run('btn_blur', [btn('b')], 'b', {}, (m) => { m.open(); m.type('Blurred'); m.blur(); m.blur(); });
            run('btn_ime', [btn('b')], 'b', {}, (m) => {
                m.open(); m.type('ka'); m.key('Enter', { isComposing: true }); m.key('a'); m.key('Enter');
            });
            run('btn_shift_enter', [btn('b')], 'b', {}, (m) => { m.open(); m.type('One'); m.key('Enter', { shiftKey: true }); });
            run('btn_empty_label', [btn('b', { label: '' })], 'b', {}, (m) => { m.open(); m.key('Enter'); m.open(); m.type('New'); m.key('Enter'); });
            run('btn_no_label', [{ id: 'b', type: 'button' }], 'b', {}, (m) => { m.open(); m.type('Fresh'); m.key('Enter'); });
            run('btn_number_label', [btn('b', { label: 5 })], 'b', {}, (m) => { m.open(); m.key('Enter'); m.open(); m.type('6'); m.key('Enter'); });
            run('btn_icon', [btn('b', { icon: 'power' })], 'b', {}, (m) => {
                m.open(); m.key(' '); m.type('Power'); m.key('Enter');
            });
            run('btn_icon_only', [btn('b', { icon: 'power', display_mode: 'icon_only' })], 'b', {}, (m) => { m.open(); });
            run('btn_image_text', [btn('b', { display_mode: 'image_text', button_image: 'assets://x.png' })], 'b', {}, (m) => {
                m.open(); m.type('Pic'); m.key('Enter');
            });
            // The second door: a look's state label, and a script's override.
            run('btn_look_label', [btn('b', { bindings: { show: { look: LOOK_LABELS } } })], 'b',
                { state: { 'var.v': 'on' } }, (m) => {
                    m.open(); m.type('Lit'); m.set('var.v', 'off'); m.key('Enter'); m.set('var.v', 'on');
                });
            run('btn_look_icon_mid_edit', [btn('b', { icon: 'power', bindings: { show: { look: LOOK_LABELS } } })], 'b',
                { state: { 'var.v': 'on' } }, (m) => {
                    m.open(); m.type('Lit'); m.set('var.v', 'off'); m.key('Enter'); m.set('var.v', 'on');
                });
            run('btn_look_unnamed_state', [btn('b', { bindings: { show: { look: LOOK_LABELS } } })], 'b',
                { state: { 'var.v': 'other' } }, (m) => { m.open(); m.key('Enter'); });
            run('btn_override', [btn('b')], 'b', { state: { 'ui.b.label': 'Scripted' } }, (m) => {
                m.open(); m.set('ui.b.label', null); m.open(); m.key('Escape');
            });
            run('btn_override_mid_edit', [btn('b'), btn('b2', { icon: 'power' })], 'b', {}, (m) => {
                m.open(); m.type('Mine'); m.set('ui.b.label', 'Script'); m.key('Enter'); m.set('ui.b.label', 'Again');
                m.open('b2'); m.set('ui.b2.label', 'Script2'); m.key('Escape');
            });
            run('btn_override_blank', [btn('b')], 'b', { state: { 'ui.b.label': '' } }, (m) => { m.open(); });
            run('btn_override_null', [btn('b'), btn('b2', { icon: 'power' })], 'b',
                { state: { 'ui.b.label': null, 'ui.b2.label': null } }, (m) => { m.open(); m.key('Escape'); m.open('b2'); m.key('Enter'); });
            // A label holds lines: shift-Enter breaks one, and lines read back as \n.
            run('label_lines', [{ id: 'l', type: 'label', text: 'Line one' }], 'l', {}, (m) => {
                m.open(); m.key('Enter', { shiftKey: true }); m.html('a<br>b<div>c</div>d'); m.key(' '); m.key('Enter');
            });
            run('label_trailing_break', [{ id: 'l', type: 'label', text: 'x' }], 'l', {}, (m) => {
                m.open(); m.html('abc<br>'); m.key('Tab');
            });
            run('label_blocks', [{ id: 'l', type: 'label', text: 'x' }], 'l', {}, (m) => {
                m.open(); m.html('<div>one</div><div>two</div>'); m.blur();
            });
            run('label_rich', [{ id: 'l', type: 'label', text: '**bold** and *it*', style: { white_space: 'pre-wrap' } }], 'l', {}, (m) => {
                m.open(); m.key('Escape');
            });
            run('label_format', [{ id: 'l', type: 'label', text: 'own', bindings: { show: { value: { key: 'var.t', format: 'Amp {value} A' } } } }], 'l',
                { state: { 'var.t': 3 } }, (m) => {
                    m.open(); m.set('var.t', 4); m.type('Amp: {value}'); m.key('Enter'); m.set('var.t', 5);
                });
            run('label_bare_value', [{ id: 'l', type: 'label', text: 'own', bindings: { show: { value: { key: 'var.t' } } } }], 'l',
                { state: { 'var.t': 3 } }, (m) => { m.open(); m.key('Enter'); });
            run('label_override', [{ id: 'l', type: 'label', text: 'own' }], 'l', { state: { 'ui.l.label': 'Scripted' } }, (m) => { m.open(); });
            run('label_bare_value_null_override', [{ id: 'l', type: 'label', text: 'own', bindings: { show: { value: { key: 'var.t' } } } }], 'l',
                { state: { 'var.t': 3, 'ui.l.label': null } }, (m) => { m.open(); });
            // Captions: a node of their own, marked by the renderer.
            for (const type of ['group', 'status_led', 'slider', 'fader', 'level_meter', 'gauge', 'select', 'text_input', 'list', 'keypad']) {
                run(`caption_${type}`, [caption(type)], `cap_${type}`, {}, (m) => {
                    m.open(); m.key(' '); m.type('Audio'); m.key('Enter');
                });
            }
            run('caption_none', [{ id: 'cap', type: 'gauge' }], 'cap', {}, (m) => { m.open(); m.type('New'); m.key('Enter'); });
            run('caption_override', [caption('slider')], 'cap_slider', { state: { 'ui.cap_slider.label': 'S' } }, (m) => { m.open(); });
            // A nav button opens empty over the page it names.
            run('nav_no_label', [{ id: 'n', type: 'page_nav', target_page: 'p2' }], 'n', {}, (m) => {
                m.open(); m.key('Enter'); m.open(); m.type('Go'); m.key('Enter');
            });
            run('nav_no_target', [{ id: 'n', type: 'page_nav' }], 'n', {}, (m) => { m.open(); m.key('Escape'); });
            run('nav_labelled', [{ id: 'n', type: 'page_nav', target_page: 'p2', label: 'Next' }], 'n', {}, (m) => {
                m.open(); m.type(''); m.key('Enter');
            });
            // Types the gesture is not for, and ids it cannot find.
            for (const type of ['camera_preset', 'matrix', 'clock', 'image']) {
                run(`not_for_${type}`, [{ id: 'x', type, label: 'L' }], 'x', {}, (m) => { m.open(); m.key('Enter'); });
            }
            run('unknown_id', [btn('b')], 'b', {}, (m) => { m.open('nope'); m.open(''); });
            // The page showing is not the first one, and the first holds the same id.
            run('second_page', [btn('b')], 'b', { decoy: [{ id: 'b', type: 'clock' }, { id: 'c', type: 'label', text: 'C' }] }, (m) => {
                m.open(); m.type('Here'); m.key('Enter'); m.open('c');
            });
            run('odd_id', [btn('a "b" c\\d')], 'a "b" c\\d', {}, (m) => { m.open(); m.type('Odd'); m.key('Enter'); });
            run('number_id', [btn('b')], 'b', {}, (m) => { fromBuilder({ type: 'openavc:editor-edit-text', elementId: 0 }); m.look(); });
            run('master_button', [btn('b')], 'mb', { masters: [{ id: 'mb', type: 'button', label: 'Home', pages: '*', placements: { landscape: { x: 80, y: 80, w: 15, h: 10 } } }] }, (m) => {
                m.open(); m.type('House'); m.key('Enter');
            });
            // Two edits, a redraw, and the Builder's cancel.
            run('second_open_commits_first', [btn('b'), btn('b2', { label: 'Two' })], 'b', {}, (m) => {
                m.open(); m.type('One'); m.open('b2'); m.type('Deux'); m.open('b2'); m.key('Escape');
            });
            run('reopen_same', [btn('b')], 'b', {}, (m) => { m.open(); m.type('Once'); m.open(); m.key('Escape'); });
            run('redraw_mid_edit', [btn('b')], 'b', {}, (m) => {
                m.open(); m.type('Lost'); const host = m.editing(); m.redraw(); m.blur(host); m.cancel(); m.open(); m.key('Enter');
            });
            run('cancel_message', [btn('b')], 'b', {}, (m) => { m.open(); m.type('Nope'); m.cancel(); m.cancel(); });
            run('cancel_with_nothing_open', [btn('b')], 'b', {}, (m) => { m.cancel(); });
            run('preview_ignores_the_gesture', [btn('b')], 'b', { edit: false }, (m) => { m.open(); m.key('Enter'); });
            // A source the panel cannot read, or that leads nowhere.
            const withSource = (src) => (m) => {
                m.node().setAttribute('data-avc-text-src', src); m.look(); m.open(); m.type('Q'); m.key('Enter');
            };
            run('src_not_json', [btn('b')], 'b', {}, withSource('not json'));
            run('src_not_a_list', [btn('b')], 'b', {}, withSource('{"label":1}'));
            run('src_leads_nowhere', [btn('b')], 'b', {}, withSource('["nope","deeper"]'));
            run('src_through_a_value', [btn('b')], 'b', {}, withSource('["label","length"]'));
            run('src_names_a_number', [btn('b', { size: 7 })], 'b', {}, withSource('["size"]'));
            run('src_a_number', [btn('b')], 'b', {}, withSource('5'));
        }));
        comparePins('text_edit', got, TEXT_EDIT_PINS.text_edit);
    },
});

// --- The PIN lock and the idle timer, as a panel lives with them ------------
//
// A definition arrives from the server (or the Programmer's Preview), the lock
// screen comes up, a PIN is typed and checked -- by the server, or against the
// draft the Preview was handed -- the panel sits idle and goes back to its idle
// page, a socket drops and comes back. Each case records, step by step, the
// lock screen's nodes, what is typed and focused, the page showing, the
// overlays and history, every request and warning, and the timers pending, in
// panel_lock_pins.json, recorded from the code before it moved.

const LOCK_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_lock_pins.json'), 'utf8'));

/** Three pages: home, another, and an overlay over them; `order` picks and orders them by id. */
function lockUi(settings, order = ['main', 'details', 'pop']) {
    const page = (id, extra) => ({
        id, name: id, page_type: 'page', elements: [], snap: { enabled: false, x: 100 / 12, y: 100 / 8 },
        layouts: [{ id: 'landscape', orientation: 'landscape', primary: true, placements: {}, hidden: [] }],
        ...extra,
    });
    return {
        settings: { ...settings },
        master_elements: [],
        pages: order.map((id) => (id === 'pop'
            ? page('pop', { page_type: 'overlay', overlay: { type: 'dialog' } }) : page(id))),
    };
}

/** How the server answers an unlock attempt, by name. */
const UNLOCK_ANSWERS = {
    right: async () => ({ ok: true, json: async () => ({ success: true }) }),
    wrong: async () => ({ ok: true, json: async () => ({ success: false }) }),
    odd: async () => ({ ok: true, json: async () => ({ success: 'yes' }) }),
    refused: async () => ({ ok: false, status: 503, json: async () => ({}) }),
    unreachable: async () => { throw new Error('connection refused'); },
    garbled: async () => ({ ok: true, json: async () => { throw new Error('bad json'); } }),
    hangs: (init) => new Promise((resolve, reject) => {
        init.signal.addEventListener('abort', () => reject(new Error('aborted')));
    }),
};

/**
 * A panel and its recorder, inside withFakeTime. `answers` is the list of
 * unlock answers the server gives, in order. `look()` notes what changed on
 * the lock screen (`c`), the input's value (`v`), the error line (`er`),
 * whether Unlock is disabled (`dis`), the focused node (`f`), the page and
 * overlays and history (`pg`), the requests made (`fx`) and warnings logged
 * (`w`) since the last look, and the timers pending (`t`).
 */
function lockMount(advance, pending, { answers = [], edit = false } = {}) {
    const app = mkApp();
    app.editMode = edit;
    app.send = () => {};
    const m = { app, seen: {}, steps: [], fx: [], w: [] };
    const queue = [...answers];
    m.fetch = (url, init) => {
        const href = String(url);
        m.fx.push(`${init && init.method || 'GET'} ${href}${init && init.body ? ` ${init.body}` : ''}`);
        if (href.endsWith('/api/panel/unlock')) return UNLOCK_ANSWERS[queue.shift() || 'refused'](init);
        return Promise.resolve({ ok: false, status: 404, json: async () => ({}) });
    };
    m.warn = (...args) => { m.w.push(args.map(String).join(' ')); };
    m.overlay = () => document.getElementById('lock-overlay');
    m.look = (extra) => {
        const o = m.overlay();
        const now = o ? nodeSnapshot(o) : {};
        const changed = {};
        for (const k of new Set([...Object.keys(m.seen), ...Object.keys(now)])) {
            if (m.seen[k] !== now[k]) changed[k] = now[k] ?? null;
        }
        m.seen = now;
        const step = {};
        if (Object.keys(changed).length) step.c = changed;
        if (o) {
            step.v = o.querySelector('#lock-input').value;
            step.er = o.querySelector('#lock-error').textContent;
            step.dis = o.querySelector('#lock-submit').disabled;
        }
        const f = document.activeElement;
        step.f = f && f !== document.body ? (f.id || f.className || f.tagName) : null;
        step.pg = `${app.currentPage} ov${app.overlayStack.length} h${JSON.stringify(app.pageHistory)}`;
        if (m.fx.length) step.fx = m.fx.splice(0);
        if (m.w.length) step.w = m.w.splice(0);
        step.t = pending();
        if (extra) Object.assign(step, extra);
        m.steps.push(step);
    };
    m.settle = async () => { for (let i = 0; i < 20; i++) await null; };
    m.definition = (settings, order) => { app.handleMessage({ type: 'ui.definition', ui: lockUi(settings, order) }); m.look(); };
    m.snapshot = () => { app.handleMessage({ type: 'state.snapshot', state: {} }); m.look(); };
    m.wait = (ms) => { advance(ms); m.look(); };
    m.go = (pageId) => { app.navigateToPage(pageId); m.look(); };
    m.type = (pin) => { const o = m.overlay(); if (o) o.querySelector('#lock-input').value = pin; m.look(); };
    m.enter = () => {
        const o = m.overlay();
        if (o) o.querySelector('#lock-input').dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        m.look();
    };
    m.click = () => { const o = m.overlay(); if (o) o.querySelector('#lock-submit').click(); m.look(); };
    m.activity = (type) => { document.dispatchEvent(new window.Event(type)); m.look(); };
    m.hidden = (hidden) => {
        Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden });
        document.dispatchEvent(new window.Event('visibilitychange'));
        delete document.hidden;
        m.look();
    };
    m.connection = (up) => { app.setConnectionStatus(up); m.look(); };
    return m;
}

/**
 * One lock pin case on its own clock; a throw is pinned as its last step.
 * `start` starts the panel as the Programmer's Preview does, rather than
 * only listening for activity.
 */
async function lockCase(got, name, opts, script) {
    const savedFetch = window.fetch;
    const savedWarn = window.console.warn;
    await withFakeTime(async (advance, { pending }) => {
        let m;
        try {
            m = lockMount(advance, pending, opts);
            window.fetch = m.fetch;
            window.console.warn = m.warn;
            if (opts.start) {
                m.app.embedded = true;
                await m.app.start();
            } else {
                m.app.lock.listenForActivity();
            }
            m.look();
            await script(m);
        } catch (e) {
            (m ? m.steps : []).push({ threw: String(e && e.message) });
        } finally {
            window.fetch = savedFetch;
            window.console.warn = savedWarn;
            got[name] = m ? m.steps : [{ threw: 'mount' }];
            if (m) {
                // Leave no lock screen and no idle timer behind for the next case.
                const o = m.overlay();
                if (o) o.remove();
                m.app.uiSettings = {};
                m.app.resetIdleTimer();
                m.app.dismissAllOverlays();
            }
        }
    });
}

Object.assign(tests, {
    async lock_and_idle_as_today() {
        const got = {};
        const run = (name, opts, script) => lockCase(got, name, opts, script);
        const LOCKED = { lock_enabled: true };
        // The server checks the PIN: right, wrong, an odd answer, refused,
        // unreachable, garbled, and a request that never answers.
        await run('server_right', { answers: ['right'] }, async (m) => {
            m.snapshot(); m.definition({ ...LOCKED, idle_timeout_seconds: 5 }); m.wait(1000);
            m.type('1234'); m.click(); await m.settle(); m.look(); m.wait(4999); m.wait(1); await m.settle(); m.look();
        });
        await run('server_wrong_then_right', { answers: ['wrong', 'right'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.wait(1000);
            m.type('9999'); m.enter(); await m.settle(); m.look(); m.wait(1999); m.wait(1);
            m.type('1234'); m.click(); await m.settle(); m.look();
        });
        await run('server_odd_answer', { answers: ['odd'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('1234'); m.click(); await m.settle(); m.look();
        });
        await run('server_refused', { answers: ['refused'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('1234'); m.click(); await m.settle(); m.look(); m.wait(2000);
        });
        await run('server_unreachable', { answers: ['unreachable'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('1234'); m.enter(); await m.settle(); m.look();
        });
        await run('server_garbled', { answers: ['garbled'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('1234'); m.click(); await m.settle(); m.look();
        });
        await run('server_hangs', { answers: ['hangs'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('1234'); m.click(); await m.settle(); m.look();
            m.wait(4999); await m.settle(); m.look(); m.wait(1); await m.settle(); m.look();
        });
        await run('one_attempt_for_enter_and_click', { answers: ['wrong', 'right'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('1111'); m.enter(); m.click(); m.enter();
            await m.settle(); m.look(); m.click(); await m.settle(); m.look();
        });
        await run('lock_removed_mid_check', { answers: ['wrong'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('1234'); m.click(); m.definition({}); await m.settle(); m.look();
        });
        // The Preview compares against the draft it was handed; nothing is asked.
        await run('draft_pin', {}, async (m) => {
            m.snapshot(); m.definition({ lock_code: '4321', idle_timeout_seconds: 3 });
            m.type('1234'); m.click(); await m.settle(); m.look(); m.type('4321'); m.enter(); await m.settle(); m.look();
            m.wait(3000); await m.settle(); m.look();
        });
        await run('draft_pin_a_number', {}, async (m) => {
            m.snapshot(); m.definition({ lock_code: 4321 }); m.type('4321'); m.click(); await m.settle(); m.look();
        });
        await run('draft_beats_enabled', {}, async (m) => {
            m.snapshot(); m.definition({ lock_enabled: true, lock_code: '77' }); m.type('77'); m.click(); await m.settle(); m.look();
        });
        await run('enabled_false_no_code', {}, async (m) => { m.snapshot(); m.definition({ lock_enabled: false }); m.definition({ lock_enabled: 'yes' }); });
        // Once a session: a reconnect's definition does not lock again; a cleared PIN takes a stuck lock away.
        await run('reconnect_does_not_relock', { answers: ['right'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('1'); m.click(); await m.settle(); m.look();
            m.connection(false); m.connection(true); m.definition(LOCKED); m.definition(LOCKED);
        });
        await run('definition_twice_while_locked', {}, async (m) => { m.snapshot(); m.definition(LOCKED); m.type('12'); m.definition(LOCKED); });
        await run('cleared_pin_takes_the_lock_away', {}, async (m) => {
            m.snapshot(); m.definition({ ...LOCKED, idle_timeout_seconds: 2 }); m.definition({ idle_timeout_seconds: 2 });
            m.go('details'); m.wait(2000); m.definition(LOCKED);
        });
        await run('design_canvas_never_locks', { edit: true }, async (m) => { m.snapshot(); m.definition(LOCKED); m.definition({ lock_code: '1' }); });
        // Idle: back to the idle page, overlays closed, history forgotten, locked again.
        await run('idle_goes_home', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 4, idle_page: 'main' }); m.wait(1000);
            m.go('details'); m.go('pop'); m.wait(3999); m.activity('mousedown'); m.wait(3999); m.wait(1); m.wait(10000);
        });
        await run('idle_every_activity', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 2, idle_page: 'main' }); m.go('details');
            for (const type of ['mousemove', 'keydown', 'touchstart', 'scroll', 'click', 'wheel']) { m.wait(1500); m.activity(type); }
            m.wait(2000);
        });
        await run('idle_relocks', { answers: ['right'] }, async (m) => {
            m.snapshot(); m.definition({ ...LOCKED, idle_timeout_seconds: 3, idle_page: 'details' });
            m.type('1'); m.click(); await m.settle(); m.look(); m.wait(3000); m.activity('mousedown'); m.wait(3000);
        });
        await run('idle_page_missing', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 1, idle_page: 'gone' }); m.go('details'); m.wait(1000);
        });
        await run('idle_page_unset', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 1 }); m.go('details'); m.wait(1000);
        });
        await run('idle_page_unset_main_not_first', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 1 }, ['details', 'main', 'pop']); m.wait(1000); m.go('pop'); m.go('details'); m.wait(1000);
        });
        await run('idle_page_missing_main_not_first', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 1, idle_page: 'gone' }, ['details', 'main']); m.wait(1000); m.go('main'); m.wait(1000);
        });
        await run('idle_no_pages', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 1 }, []); m.wait(1000); m.wait(1000);
        });
        await run('idle_home_with_an_overlay', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 1, idle_page: 'main' }); m.wait(1000); m.go('pop'); m.activity('mousedown'); m.wait(1000);
        });
        // A definition with no pages draws nothing, so only idle closes the overlay left open.
        await run('idle_after_a_definition_with_no_pages', {}, async (m) => {
            m.snapshot(); m.definition({}); m.wait(1000); m.go('details'); m.go('pop');
            m.definition({ idle_timeout_seconds: 1 }, []); m.wait(1000);
        });
        await run('idle_already_home', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 1, idle_page: 'main' }); m.wait(1000); m.wait(1000);
        });
        for (const [label, timeout] of [['zero', 0], ['negative', -5], ['text', '2'], ['null', null], ['nan', 'x'], ['fraction', 0.5], ['zero_text', '0']]) {
            await run(`idle_timeout_${label}`, {}, async (m) => {
                m.snapshot(); m.definition({ idle_timeout_seconds: timeout }); m.go('details'); m.wait(2000);
            });
        }
        await run('idle_not_while_locked', {}, async (m) => {
            m.snapshot(); m.definition({ ...LOCKED, idle_timeout_seconds: 1 }); m.go('details'); m.wait(1000); m.activity('keydown'); m.wait(1000);
        });
        await run('idle_not_while_offline', {}, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 2 }); m.go('details'); m.wait(1000);
            m.connection(false); m.wait(2000); m.activity('mousedown'); m.wait(2000); m.connection(true); m.wait(2000);
            m.activity('mousedown'); m.wait(2000);
        });
        await run('idle_design_canvas', { edit: true }, async (m) => {
            m.snapshot(); m.definition({ idle_timeout_seconds: 1, lock_code: '1' }); m.go('details'); m.wait(1000);
        });
        // The Programmer's Preview hands the panel its definition: locked, and idle armed.
        await run('preview_door', {}, async (m) => {
            m.app.embedded = true;
            m.app._setupEditModeListener();
            withBuilderParent(() => {
                fromBuilder({ type: 'openavc:editor-init', ui: lockUi({ lock_code: '9', idle_timeout_seconds: 2, idle_page: 'main' }), pageId: 'details' });
                m.look();
            });
            m.type('9'); m.click(); await m.settle(); m.look(); m.wait(1999); m.wait(1);
            withBuilderParent(() => {
                fromBuilder({ type: 'openavc:editor-project', ui: lockUi({ idle_timeout_seconds: 2, idle_page: 'details' }), pageId: 'main' });
                m.look();
            });
            m.wait(2000);
            m.app.embedded = false;
        });
        // Activity goes through the panel's resetIdleTimer, as it is when it
        // happens; a started panel listens for it.
        await run('activity_goes_through_the_panel', { answers: ['right'] }, async (m) => {
            const real = m.app.resetIdleTimer.bind(m.app);
            let calls = 0;
            m.app.resetIdleTimer = () => { calls += 1; real(); };
            const count = () => m.look({ n: calls });
            m.snapshot(); m.definition({ ...LOCKED, idle_timeout_seconds: 2 }); count();
            m.type('1'); m.click(); await m.settle(); count();
            m.activity('keydown'); count(); m.activity('scroll'); count(); m.activity('wheel'); count();
        });
        await run('started_preview_listens_for_activity', { start: true }, async (m) => {
            withBuilderParent(() => {
                fromBuilder({ type: 'openavc:editor-init', ui: lockUi({ idle_timeout_seconds: 2, idle_page: 'main' }), pageId: 'details' });
                m.look();
            });
            m.wait(1500); m.activity('mousedown'); m.wait(1500); m.wait(500);
            m.app.embedded = false;
        });
        // A hidden page forgets what was typed.
        await run('hidden_clears_the_pin', { answers: ['wrong'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('12'); m.click(); await m.settle(); m.look();
            m.type('34'); m.hidden(true); m.type('56'); m.hidden(false);
        });
        await run('hidden_after_unlock', { answers: ['right'] }, async (m) => {
            m.snapshot(); m.definition(LOCKED); m.type('12'); m.click(); await m.settle(); m.look(); m.hidden(true); m.hidden(false);
        });
        comparePins('lock', got, LOCK_PINS.lock);
    },
});

// --- Sound, as the audio player plugin drives it ----------------------------
//
// The plugin asks a panel to play a sound by writing a request into
// `plugin.audio_player.play_request`; the panel plays it at the plugin's master
// volume, skips a request it has already heard, stops everything on a stop
// request or a dropped socket, and keeps at most eight sounds going. Browsers
// refuse sound until somebody touches the page, so a started panel plays a
// silent one on the first touch. Each case records what was done to every
// sound the panel made (`a`), the warnings logged (`w`) and the addresses
// asked for, in panel_sound_pins.json, recorded from the code before it moved.

const SOUND_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_sound_pins.json'), 'utf8'));

/** A stand-in for the browser's Audio: everything done to each one, in order. */
function soundRecorder() {
    const rec = { log: [], made: [], refuse: false };
    class RecordedAudio {
        constructor(url) {
            this.n = rec.made.length;
            this.ended = false;
            this.on = {};
            rec.made.push(this);
            rec.log.push(`${this.n} new ${url}`);
        }
        set volume(v) { rec.log.push(`${this.n} volume ${v}`); }
        set currentTime(t) { rec.log.push(`${this.n} time ${t}`); }
        play() {
            rec.log.push(`${this.n} play`);
            return rec.refuse ? Promise.reject(new Error('not allowed')) : Promise.resolve();
        }
        pause() { rec.log.push(`${this.n} pause`); }
        addEventListener(type, fn) { (this.on[type] = this.on[type] || []).push(fn); }
        fire(type) {
            if (type === 'ended') this.ended = true;
            for (const fn of this.on[type] || []) fn();
        }
    }
    rec.Audio = RecordedAudio;
    return rec;
}

const PLAY = 'plugin.audio_player.play_request';

/** The address the panel plays a request from, asked through the plugin's state. */
let soundAsks = 0;
function soundAddress(app, req) {
    const rec = soundRecorder();
    const saved = window.Audio;
    window.Audio = rec.Audio;
    try {
        soundAsks += 1;
        app.handleMessage({ type: 'state.update', changes: { [PLAY]: JSON.stringify({ id: `address-${soundAsks}`, ...req }) } });
    } finally {
        window.Audio = saved;
    }
    return rec.made.length ? rec.log[0].replace(/^0 new /, '') : null;
}

/** One sound pin case: a panel, the recorder in place of Audio, `script` run. */
async function soundCase(got, name, { start = false } = {}, script) {
    const rec = soundRecorder();
    const saved = { Audio: window.Audio, warn: window.console.warn, fetch: window.fetch };
    const warnings = [];
    const steps = [];
    window.Audio = rec.Audio;
    window.console.warn = (...args) => { warnings.push(args.map(String).join(' ')); };
    window.fetch = async () => ({ ok: false, status: 404, json: async () => ({}) });
    const app = mkApp();
    app.send = () => {};
    const look = (extra) => {
        const step = {};
        if (rec.log.length) step.a = rec.log.splice(0);
        if (warnings.length) step.w = warnings.splice(0);
        if (extra) Object.assign(step, extra);
        steps.push(step);
    };
    const s = {
        app, rec,
        settle: async () => { for (let i = 0; i < 10; i++) await null; look(); },
        snapshot: (state) => { app.handleMessage({ type: 'state.snapshot', state }); look(); },
        update: (changes) => { app.handleMessage({ type: 'state.update', changes }); look(); },
        play: (req) => s.update({ [PLAY]: typeof req === 'string' ? req : JSON.stringify(req) }),
        fire: (n, type) => { rec.made[n].fire(type); look(); },
        // A looping or streamed sound can finish without saying so.
        endQuietly: (n) => { rec.made[n].ended = true; look(); },
        connection: (up) => { app.setConnectionStatus(up); look(); },
        gesture: (type) => { document.dispatchEvent(new window.Event(type)); look(); },
    };
    try {
        if (start) {
            app.embedded = true;
            await app.start();
            look();
        }
        await script(s);
    } catch (e) {
        steps.push({ threw: String(e && e.message) });
    } finally {
        Object.assign(window, { Audio: saved.Audio, fetch: saved.fetch });
        window.console.warn = saved.warn;
        app.embedded = false;
        got[name] = steps;
    }
}

Object.assign(tests, {
    async sound_plays_and_stops_as_today() {
        const got = {};
        const run = (name, opts, script) => soundCase(got, name, opts, script);
        await run('plays_at_master_volume', {}, async (s) => {
            s.snapshot({ 'plugin.audio_player.master_volume': 0.8 });
            s.play({ id: 'a', url: '/api/plugins/audio_player/files/sounds/chime.mp3', volume: 0.5 }); await s.settle();
            s.fire(0, 'ended'); s.play({ id: 'b', sound: 'bell' }); await s.settle();
        });
        await run('one_request_plays_once', {}, async (s) => {
            s.snapshot({}); s.play({ id: 'a', sound: 'x' }); s.play({ id: 'a', sound: 'x' }); s.play({ id: 'b', sound: 'x' });
            s.play({ sound: 'no id' }); s.play({ sound: 'no id' }); s.play({ id: '', sound: 'blank id' }); s.play({ id: 'a', sound: 'x' });
        });
        await run('a_null_id', {}, async (s) => { s.snapshot({}); s.play({ id: null, sound: 'x' }); s.play({ id: null, sound: 'x' }); });
        await run('a_snapshot_without_an_id', {}, async (s) => {
            s.snapshot({}); s.play({ id: 'x', sound: 'a' }); s.snapshot({ [PLAY]: JSON.stringify({ sound: 'a' }) }); s.play({ id: 'x', sound: 'a' });
        });
        await run('a_reconnect_does_not_replay', {}, async (s) => {
            s.snapshot({ [PLAY]: JSON.stringify({ id: 'seen', sound: 'x' }) }); s.play({ id: 'seen', sound: 'x' }); s.play({ id: 'next', sound: 'x' });
            s.snapshot({ [PLAY]: JSON.stringify({ id: 'next', sound: 'x' }) }); s.play({ id: 'next', sound: 'x' });
        });
        for (const [label, raw] of [['garbled', 'not json'], ['no_id', JSON.stringify({ sound: 'x' })], ['empty', ''], ['number', '5']]) {
            await run(`snapshot_${label}`, {}, async (s) => { s.snapshot({ [PLAY]: raw }); s.play({ id: 'z', sound: 'x' }); s.play(raw); });
        }
        await run('stop_request', {}, async (s) => {
            s.snapshot({}); s.play({ id: '1', sound: 'a' }); s.play({ id: '2', sound: 'b' }); s.fire(0, 'ended');
            s.play({ id: '3', stop: true }); s.play({ id: '3', stop: true }); s.play({ id: '4', stop: true, sound: 'c' });
            s.play({ id: '5', sound: 'd' });
        });
        await run('muted', {}, async (s) => {
            s.snapshot({ 'plugin.audio_player.muted': true }); s.play({ id: '1', sound: 'a' });
            s.update({ 'plugin.audio_player.muted': false }); s.play({ id: '1', sound: 'a' }); s.play({ id: '2', sound: 'a' });
            s.update({ 'plugin.audio_player.muted': 'yes' }); s.play({ id: '3', stop: true }); s.play({ id: '4', sound: 'a' });
        });
        for (const [label, master, volume] of [
            ['master_text', 'x', 0.5], ['master_null', null, 0.25], ['loud', 2, 3], ['silent_master', 0, 1],
            ['negative', 1, -1], ['volume_text', 1, 'half'], ['volume_numeric_text', '0.5', '0.5'], ['tiny', 0.001, 0.001],
        ]) {
            await run(`volume_${label}`, {}, async (s) => {
                s.snapshot({ 'plugin.audio_player.master_volume': master }); s.play({ id: '1', sound: 'a', volume });
            });
        }
        await run('volume_unset', {}, async (s) => { s.snapshot({}); s.play({ id: '1', sound: 'a' }); });
        await run('volume_zero_and_blank', {}, async (s) => {
            s.snapshot({}); s.play({ id: '1', sound: 'a', volume: 0 }); s.play({ id: '2', sound: 'a', volume: '' });
            s.play({ id: '3', sound: 'a', volume: null }); s.play({ id: '4', sound: 'a', volume: false });
        });
        await run('addresses_under_a_base_path', {}, async (s) => {
            const previousUrl = window.location.href;
            window.history.replaceState({}, '', '/tunnel/abc/panel/');
            try {
                s.snapshot({});
                [{ url: 'sounds/rel.mp3' }, { url: '/api/x.mp3' }, { url: 'https://far/y.mp3' }, { sound: '/abs.mp3' },
                    { sound: 'chime 1' }, { sound: 'assets://a b.mp3' }].forEach((req, i) => s.play({ id: `b${i}`, ...req }));
            } finally {
                window.history.replaceState({}, '', previousUrl);
            }
        });
        await run('addresses', {}, async (s) => {
            s.snapshot({});
            const asks = [
                { url: 'http://elsewhere/x.mp3' }, { url: 'https://elsewhere/y.mp3' }, { url: '/api/x.mp3' }, { url: 'sounds/rel.mp3' },
                { url: 5 }, { url: '', sound: 'fallback' }, { sound: 'assets://chime one.mp3' }, { sound: 'https://cdn/z.mp3' },
                { sound: '/abs.mp3' }, { sound: 'chime 1' }, { sound: 'a/b?c' }, { sound: '' }, { sound: 7 }, {},
            ];
            asks.forEach((req, i) => s.play({ id: `r${i}`, ...req }));
        });
        await run('not_a_request', {}, async (s) => {
            s.snapshot({});
            for (const raw of ['null', '[]', '"text"', 'true', '{"id":"q"}']) s.play(raw);
            s.update({ [PLAY]: null }); s.update({ [PLAY]: 0 });
        });
        await run('eight_at_once', {}, async (s) => {
            s.snapshot({});
            for (let i = 0; i < 10; i++) s.play({ id: `p${i}`, sound: `s${i}` });
            s.fire(3, 'ended'); s.fire(5, 'ended'); s.play({ id: 'q1', sound: 'q' }); s.play({ id: 'q2', sound: 'q' });
            s.play({ id: 'q3', sound: 'q' }); s.play({ id: 'q4', sound: 'q' });
            s.endQuietly(8); s.endQuietly(10); s.play({ id: 'q5', sound: 'q' }); s.play({ id: 'q6', sound: 'q' });
            s.play({ id: 'q7', sound: 'q' });
        });
        await run('a_sound_that_fails', {}, async (s) => {
            s.snapshot({}); s.play({ id: '1', sound: 'a' }); s.fire(0, 'error'); s.play({ id: '2', sound: 'b' });
            s.play({ id: '3', stop: true });
        });
        await run('refused_by_the_browser', {}, async (s) => {
            s.snapshot({}); s.rec.refuse = true; s.play({ id: '1', sound: 'a' }); await s.settle();
            s.play({ id: '2', stop: true }); s.rec.refuse = false; s.play({ id: '3', sound: 'b' }); await s.settle();
        });
        await run('a_dropped_socket_stops_them_all', {}, async (s) => {
            s.snapshot({}); s.play({ id: '1', sound: 'a' }); s.play({ id: '2', sound: 'b' });
            s.connection(false); s.connection(true); s.play({ id: '3', sound: 'c' }); s.connection(false);
        });
        // Browsers allow sound after somebody touches the page.
        await run('first_touch_allows_sound', { start: true }, async (s) => {
            s.gesture('pointerdown'); await s.settle(); s.gesture('keydown'); s.gesture('touchstart'); s.gesture('click');
            s.gesture('pointerdown');
        });
        await run('touches_until_one_is_allowed', { start: true }, async (s) => {
            s.rec.refuse = true; s.gesture('keydown'); await s.settle(); s.gesture('touchstart'); await s.settle();
            s.rec.refuse = false; s.gesture('pointerdown'); await s.settle(); s.gesture('pointerdown'); await s.settle();
        });
        comparePins('sound', got, SOUND_PINS.sound);
    },
});

// --- The theme, as a panel lives with it -------------------------------------
//
// A definition names a theme; the panel fetches it, or takes the working copy
// the Theme Studio hands it, sets its variables on the document, draws its
// first page once the theme is in hand (or after a second without it) and
// draws again when a later theme changes how the page looks. A theme that
// cannot be had goes on as one with no variables, the stylesheet's own look
// (the light built-in's colours for a light project). A page with no
// background of its own takes the theme's. The Theme Studio's preview outlines
// the control under the pointer and names the one clicked. Each case records,
// step by step, the document's style and font, the page's background, a
// themed button's style, the pages drawn, the themes asked for and the timers
// pending, in panel_theme_pins.json, recorded from the code before it moved.

const THEME_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_theme_pins.json'), 'utf8'));

/** A theme as the server stores one; `extra` replaces whole sections. */
function themeFixture(id, extra = {}) {
    return {
        id, name: id,
        variables: { panel_bg: '#101820', panel_text: '#e0e0e0', accent: '#2196f3', button_bg: '#333333', border_radius: 0.5 },
        element_defaults: { button: { bg_color: '#123456', border_radius: 4 } },
        page_defaults: { background_color: 'var(panel_bg)' },
        ...extra,
    };
}

/** A page with a button and a gauge, and an overlay when `overlay` is given (its background). */
function themeUi(settings, { background = null, overlay, elements } = {}) {
    const layouts = (placements) => [{ id: 'landscape', orientation: 'landscape', primary: true, placements, hidden: [] }];
    const own = elements || [{ id: 'b1', type: 'button', label: 'Go' }, { id: 'g1', type: 'gauge', label: 'Level' }];
    const placements = {};
    own.forEach((e, i) => { placements[e.id] = { x: 5 + i * 30, y: 5, w: 25, h: 20 }; });
    const pages = [{
        id: 'main', name: 'Main', page_type: 'page', background,
        snap: { enabled: false, x: 100 / 12, y: 100 / 8 }, elements: own, layouts: layouts(placements),
    }];
    if (overlay !== undefined) {
        pages.push({
            id: 'pop', name: 'Pop', page_type: 'overlay', overlay: { type: 'dialog' }, background: overlay,
            snap: { enabled: false, x: 100 / 12, y: 100 / 8 }, elements: [], layouts: layouts({}),
        });
    }
    return { settings: { ...settings }, master_elements: [], pages };
}

/**
 * How the server answers a theme request: a theme, `missing` (404), `garbled`
 * (a body that is not JSON), `unreachable` (the request fails), `hangs`
 * (never answers), or `{ after, answer }`, the answer arriving `after` ms later.
 */
function themeAnswer(answer) {
    if (answer && typeof answer === 'object' && 'after' in answer) {
        return new Promise((resolve) => window.setTimeout(resolve, answer.after)).then(() => themeAnswer(answer.answer));
    }
    if (answer && typeof answer === 'object') return Promise.resolve({ ok: true, json: async () => JSON.parse(JSON.stringify(answer)) });
    if (answer === 'garbled') return Promise.resolve({ ok: true, json: async () => { throw new Error('not json'); } });
    if (answer === 'unreachable') return Promise.reject(new Error('connection refused'));
    if (answer === 'hangs') return new Promise(() => {});
    return Promise.resolve({ ok: false, status: 404, json: async () => ({}) });
}

/**
 * A panel and its recorder, inside withFakeTime. `answers` maps a theme id to
 * how the server answers for it. `look()` notes the document's style (`r`) and
 * font (`ff`), the page surface's style and background layers (`bg`), the
 * button's style (`b`) and the gauge's arc colour (`gc`), how many times a page
 * was drawn (`n`), the themes asked for since the last look (`fx`), the
 * overlay's background when one is up (`ov`) and the timers pending (`t`).
 */
function themeMount(pending, { answers = {}, edit = false } = {}) {
    const app = mkApp();
    app.editMode = edit;
    app.send = () => {};
    const m = { app, steps: [], fx: [], n: 0 };
    const draw = app.renderCurrentPage.bind(app);
    app.renderCurrentPage = () => {
        m.n += 1;
        if (m.failDraw && m.failDraw(m.n)) throw new Error('draw failed');
        return draw();
    };
    m.fetch = (url) => {
        const href = String(url);
        m.fx.push(href);
        const id = decodeURIComponent((href.split('/api/themes/')[1] || '').split('?')[0]);
        return themeAnswer(Object.prototype.hasOwnProperty.call(answers, id) ? answers[id] : 'missing');
    };
    const layers = (box) => [box.getAttribute('style'), ...[...box.children]
        .filter((c) => /panel-page-bg-/.test(c.className)).map((c) => `${c.className}: ${c.getAttribute('style')}`)];
    m.look = (extra) => {
        const step = {};
        step.r = document.documentElement.getAttribute('style') || '';
        step.ff = document.body.style.fontFamily;
        // Every page surface, so a draw inside a draw would show as two.
        step.bg = [...app.root.querySelectorAll(':scope > .panel-page')].map(layers);
        step.b = [...app.root.querySelectorAll('[data-element-id="b1"]')].map((b) => b.getAttribute('style'));
        const arcs = [...app.root.querySelectorAll('[data-element-id="g1"] path:last-of-type')];
        if (arcs.length) step.gc = arcs.map((a) => a.getAttribute('stroke'));
        step.nb = app.bindings.length;
        const overlaySurface = document.querySelector('.panel-overlay .panel-page');
        if (overlaySurface) step.ov = layers(overlaySurface);
        step.n = m.n;
        if (m.fx.length) step.fx = m.fx.splice(0);
        step.t = pending();
        if (extra) Object.assign(step, extra);
        m.steps.push(step);
    };
    m.settle = async () => { for (let i = 0; i < 30; i++) await null; };
    m.snapshot = () => { app.handleMessage({ type: 'state.snapshot', state: {} }); m.look(); };
    m.definition = (settings, opts) => { app.handleMessage({ type: 'ui.definition', ui: themeUi(settings, opts) }); m.look(); };
    return m;
}

/** One theme case: the document's own style and font put back afterwards, and the fetch. */
async function themeCase(got, name, opts, script) {
    const root = document.documentElement;
    const ownRoot = root.getAttribute('style');
    const ownBody = document.body.getAttribute('style');
    const savedFetch = window.fetch;
    root.removeAttribute('style');
    document.body.removeAttribute('style');
    document.getElementById('panel-root').textContent = '';
    try {
        await withFakeTime(async (advance, { pending }) => {
            const m = themeMount(pending, opts);
            window.fetch = m.fetch;
            m.wait = async (ms) => { advance(ms); await m.settle(); m.look(); };
            try {
                await script(m);
            } catch (e) {
                m.steps.push({ threw: String(e && e.message) });
            }
            got[name] = m.steps;
        });
    } finally {
        window.fetch = savedFetch;
        if (ownRoot === null) root.removeAttribute('style'); else root.setAttribute('style', ownRoot);
        if (ownBody === null) document.body.removeAttribute('style'); else document.body.setAttribute('style', ownBody);
        dismissThemeOverlays();
    }
}

/** Overlays are appended to the shared document; none outlives a case. */
function dismissThemeOverlays() {
    for (const o of document.querySelectorAll('.panel-overlay')) o.remove();
}

/**
 * The Theme Studio's preview: the design canvas, its Builder on this origin,
 * a working-copy theme handed over with the definition. The listener the
 * panel adds is taken away again afterwards, so a later case's messages reach
 * only its own panel.
 */
async function themeStudioCase(got, name, script) {
    const added = [];
    const realAdd = window.addEventListener;
    window.addEventListener = function (type, fn, o) {
        if (type === 'message') added.push([fn, o]);
        return realAdd.call(this, type, fn, o);
    };
    const tooltips = () => [...document.body.children].filter((n) => n.style && n.style.zIndex === '9999' && n.style.position === 'fixed');
    const before = new Set(tooltips());
    try {
        await themeCase(got, name, {}, async (m) => {
            await withBuilderParent(async (posted) => {
                m.app.editMode = true;
                m.app.embedded = true;
                m.app._setupEditModeListener();
                window.addEventListener = realAdd;
                // To this panel's listener alone: every panel an earlier
                // scenario made in this document is listening too.
                const [listener] = added[added.length - 1];
                const deliver = (data) => {
                    const ev = new window.Event('message');
                    Object.defineProperties(ev, {
                        data: { value: data }, origin: { value: window.location.origin }, source: { value: window.parent },
                    });
                    listener(ev);
                };
                m.init = (settings, inlineTheme, opts = {}) => {
                    const msg = { type: 'openavc:editor-init', ui: themeUi(settings, opts), pageId: 'main' };
                    if (inlineTheme !== undefined) msg.inlineTheme = inlineTheme;
                    deliver(msg);
                    m.look({ m: posted.splice(0).map((p) => p.type || JSON.stringify(p)) });
                };
                // The surface on top, which is the one a pointer reaches.
                m.surface = () => [...m.app.root.querySelectorAll(':scope > .panel-page')].pop();
                m.node = (id) => m.surface().querySelector(`[data-element-id="${id}"]`);
                m.point = (type, target) => {
                    const ev = new window.MouseEvent(type, { bubbles: type !== 'mouseleave', cancelable: true });
                    target.dispatchEvent(ev);
                    return ev;
                };
                m.lookPicker = (extra) => {
                    const mine = tooltips().filter((t) => !before.has(t));
                    const outlines = {};
                    for (const n of m.app.root.querySelectorAll('[data-element-type]')) {
                        if (n.style.outline || n.style.outlineOffset) outlines[n.dataset.elementId] = `${n.style.outline}|${n.style.outlineOffset}`;
                    }
                    m.look({
                        tips: mine.map((tip) => `${tip.textContent}|${tip.style.display}|${tip.style.left}|${tip.style.top}`),
                        o: outlines,
                        m: posted.splice(0).map((p) => JSON.stringify(p)),
                        ...extra,
                    });
                };
                await script(m);
            });
        });
    } finally {
        window.addEventListener = realAdd;
        for (const [fn, o] of added) window.removeEventListener('message', fn, o);
        for (const t of tooltips()) if (!before.has(t)) t.remove();
    }
}

Object.assign(tests, {
    async theme_applies_and_waits_as_today() {
        const got = {};
        const run = (name, opts, script) => themeCase(got, name, opts, script);
        const t1 = themeFixture('t1');
        const t2 = themeFixture('t2', {
            variables: { panel_bg: '#202020', accent: '#ff9800', button_bg: '#444444', font_family: 'Georgia', radius_px: 6 },
            element_defaults: { button: { bg_color: '#654321', text_color: '#fefefe' }, gauge: { gauge_color: '#00ff00' } },
        });
        const sameLook = themeFixture('t3', { variables: { panel_bg: '#303030' } });

        // The first draw waits for the theme, and draws once it is here.
        await run('cold_start_waits_for_the_theme', { answers: { t1: { after: 300, answer: t1 } } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(299); await m.wait(1); await m.wait(5000);
        });
        // The definition before the state: nothing is drawn until both are here.
        await run('definition_before_state', { answers: { t1 } }, async (m) => {
            m.definition({ theme_id: 't1' }); await m.settle(); m.look(); m.snapshot(); await m.settle(); m.look();
            m.definition({ theme_id: 't1' }); await m.settle(); m.look();
        });
        // A theme that never answers: the page draws after a second, without it.
        await run('theme_never_answers', { answers: { t1: 'hangs' } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(999); await m.wait(1); await m.wait(4000);
        });
        // ...and one that answers late draws the page again when it does.
        await run('theme_answers_late', { answers: { t1: { after: 2500, answer: t1 } } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(1000); await m.wait(1500); await m.wait(1000);
        });
        // A page shown by a navigation before any state has arrived: its theme
        // lands later and the page is drawn again with it.
        await run('navigated_before_state', { answers: { t1: { after: 200, answer: t1 } } }, async (m) => {
            m.definition({ theme_id: 't1' }); m.app.handleMessage({ type: 'ui.navigate', page_id: 'main' }); m.look();
            await m.wait(200); await m.wait(1000); m.snapshot(); await m.wait(10);
        });
        // A second definition while the first waits for its theme.
        await run('second_definition_while_waiting', { answers: { t1: { after: 400, answer: t1 }, t2 } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); m.definition({ theme_id: 't2' }); await m.wait(400); await m.wait(1000);
        });
        // No theme to be had: the fallback, light or dark, with the two settings.
        for (const [name, answer] of [['missing', 'missing'], ['garbled', 'garbled'], ['unreachable', 'unreachable']]) {
            await run(`fallback_${name}_light`, { answers: { 'light-modern': answer } }, async (m) => {
                m.snapshot(); m.definition({ theme: 'light', accent_color: '#e91e63', font_family: 'Verdana' }); await m.wait(10);
            });
            await run(`fallback_${name}_dark`, { answers: { 'dark-default': answer } }, async (m) => {
                m.snapshot(); m.definition({}); await m.wait(10);
            });
        }
        // Which theme a definition names: its id, else light or dark by the old setting.
        await run('theme_names', { answers: { 'dark-default': t1, 'light-modern': t2, 'slate blue/2': sameLook } }, async (m) => {
            m.snapshot(); m.definition({ theme: 'dark' }); await m.wait(10);
            m.definition({ theme: 'light' }); await m.wait(10);
            m.definition({ theme_id: 'slate blue/2', theme: 'light' }); await m.wait(10);
            m.definition({ theme_id: '' }); await m.wait(10);
        });
        // Variables, overrides and the two settings on the document and the page.
        await run('overrides_and_settings', { answers: { t2 } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't2' }); await m.wait(10);
            m.definition({ theme_id: 't2', theme_overrides: { panel_bg: '#0e1216', accent: '#abcdef', border_radius: 1.25, surface: '#111111' } }); await m.wait(10);
            m.definition({ theme_id: 't2', accent_color: '#123123', font_family: 'Courier' }); await m.wait(10);
            m.definition({ theme_id: 't2', theme_overrides: { font_family: 'Arial', accent: '#999999' }, accent_color: '#010101' }); await m.wait(10);
            m.definition({ theme_id: 't2' }); await m.wait(10);
        });
        // The theme in hand is used again; a different one is fetched, and the
        // page drawn again only when it changes how controls look.
        await run('kept_and_changed', { answers: { t1, t2, t3: sameLook } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            m.definition({ theme_id: 't1' }); await m.wait(10);
            m.definition({ theme_id: 't3' }); await m.wait(10);
            m.definition({ theme_id: 't2' }); await m.wait(10);
            m.definition({ theme_id: 't1' }); await m.wait(10);
            m.definition({ theme_id: 'gone' }); await m.wait(10);
            m.definition({ theme_id: 't1' }); await m.wait(10);
        });
        // Two themes asked for, answering in the other order.
        await run('answers_out_of_order', { answers: { t1, t2: { after: 500, answer: t2 }, t3: { after: 100, answer: sameLook } } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            m.definition({ theme_id: 't2' }); m.definition({ theme_id: 't3' }); await m.wait(100); await m.wait(400); await m.wait(10);
        });
        // A draw that fails while a new theme is going on.
        await run('redraw_fails', { answers: { t1, t2 } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            m.failDraw = (n) => n === 3;
            m.definition({ theme_id: 't2' }); await m.wait(10);
            m.failDraw = null;
            m.definition({ theme_id: 't1' }); await m.wait(10);
            m.definition({ theme_id: 't3' }); await m.wait(10);
        });
        // A page with no background takes the theme's; one with its own keeps it.
        const pictureTheme = themeFixture('pic', {
            variables: { panel_bg: '#0a0a0a', hero: '/hero.png', top: '#ff0000' },
            page_defaults: {
                background_color: 'var(panel_bg)', background_image: 'var(hero)', background_image_size: 'contain',
                background_image_position: 'top', background_image_opacity: 0.25,
                background_gradient: { from: 'var(top)', to: '#000000', angle: 180 },
            },
        });
        const oddTheme = themeFixture('odd', {
            variables: { panel_bg: '#0b0b0b' },
            page_defaults: {
                background_color: 'var( nope )', background_image: 'plain.png', background_image_opacity: 0,
                background_gradient: { from: 'var(panel_bg)', to: 'var(missing)' },
            },
        });
        await run('page_backgrounds', { answers: { pic: pictureTheme, odd: oddTheme, t1, none: themeFixture('none', { page_defaults: undefined }) } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 'pic' }); await m.wait(10);
            m.definition({ theme_id: 'pic' }, { background: { color: '#445566' } }); await m.wait(10);
            m.definition({ theme_id: 'pic' }, { background: {} }); await m.wait(10);
            m.definition({ theme_id: 'pic' }, { background: { image_size: 'cover' } }); await m.wait(10);
            m.definition({ theme_id: 'odd' }); await m.wait(10);
            m.definition({ theme_id: 'none' }); await m.wait(10);
            m.definition({ theme_id: 't1', theme_overrides: { panel_bg: '#00ff00' } }); await m.wait(10);
            m.definition({ theme_id: 'gone' }); await m.wait(10);
        });
        // A definition with no settings at all, and a theme whose page
        // defaults resolve to nothing.
        const blankPage = themeFixture('blank', { page_defaults: { background_color: 'var(nope)', background_gradient: 'x' } });
        await run('no_settings', { answers: { 'dark-default': blankPage } }, async (m) => {
            const ui = themeUi({});
            delete ui.settings;
            m.app.handleMessage({ type: 'state.snapshot', state: {} }); m.look();
            m.app.handleMessage({ type: 'ui.definition', ui }); m.look(); await m.wait(10);
            m.app.handleMessage({ type: 'ui.definition', ui }); m.look(); await m.wait(10);
        });
        // The page defaults read the variables the page is drawn with: the
        // two settings included, and only a reference that is the whole value.
        const readsSettings = themeFixture('rs', {
            variables: { panel_bg: '#121212', accent: '#00aa00', hero: '/h.png' },
            page_defaults: { background_color: 'var(accent)', background_image: 'var(font_family)' },
        });
        const loose = themeFixture('loose', {
            variables: { panel_bg: '#121212', hero: '/h.png' },
            page_defaults: { background_color: ' var(panel_bg)', background_image: 'see var(hero) here' },
        });
        await run('page_defaults_read_what_is_applied', { answers: { rs: readsSettings, loose } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 'rs' }); await m.wait(10);
            m.definition({ theme_id: 'rs', accent_color: '#0000aa', font_family: '/f.png' }); await m.wait(10);
            m.definition({ theme_id: 'rs', theme_overrides: { font_family: '/o.png' } }); await m.wait(10);
            m.definition({ theme_id: 'loose' }); await m.wait(10);
            m.definition({ theme_id: 'loose' }); await m.wait(10);
        });
        // An overlay's box takes the same rule.
        await run('overlay_backgrounds', { answers: { pic: pictureTheme, t1 } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 'pic' }, { overlay: null }); await m.wait(10);
            m.app.navigateToPage('pop'); await m.settle(); m.look();
            m.app.dismissOverlay(); m.look();
            m.definition({ theme_id: 't1' }, { overlay: { color: '#778899' } }); await m.wait(10);
            m.app.navigateToPage('pop'); await m.settle(); m.look();
        });

        // The Theme Studio: its working copy is used as it is, with no request.
        await themeStudioCase(got, 'studio_working_copy', async (m) => {
            m.init({ theme_id: 't1' }, t1); m.init({ theme_id: 't1' }, { ...t2, id: 't1' });
            m.init({ theme_id: 't1', theme_overrides: { accent: '#00ffff' } }, { ...t2, id: 't1' });
            m.init({ theme_id: 't1' }, { ...t1, element_defaults: {} });
            m.init({ theme_id: 't2' }, t1); await m.settle(); m.look();
            m.init({ theme_id: 't1' }, null); await m.settle(); m.look();
            m.init({ theme_id: 't1' }); await m.settle(); m.look();
            m.init({ theme_id: 't1' }, 'not a theme'); await m.settle(); m.look();
        });
        // Its pointer: outline and name the control under it, name the one clicked.
        await themeStudioCase(got, 'studio_picks_a_control', async (m) => {
            m.init({ theme_id: 't1' }, t1, {
                elements: [
                    { id: 'b1', type: 'button', label: 'Go', icon: 'power' },
                    { id: 'g1', type: 'gauge', label: 'Level' },
                    { id: 'p1', type: 'plugin', plugin_id: 'nope', element_type: 'x' },
                    { id: 's1', type: 'status_led', label: 'On' },
                ],
            });
            m.lookPicker();
            const inner = m.node('b1').querySelector('*') || m.node('b1');
            m.point('mousemove', inner); m.lookPicker();
            m.point('mousemove', m.node('b1')); m.lookPicker();
            m.point('mousemove', m.node('g1')); m.lookPicker();
            m.point('mousemove', m.node('p1')); m.lookPicker();
            m.point('mousemove', m.node('s1')); m.lookPicker();
            m.point('mousemove', m.surface()); m.lookPicker();
            m.point('mousemove', m.node('g1')); m.lookPicker();
            m.point('mouseleave', m.surface()); m.lookPicker();
            m.point('mouseleave', m.surface()); m.lookPicker();
            let heard = 0;
            m.node('s1').addEventListener('click', () => { heard += 1; });
            m.point('mousemove', m.node('s1'));
            const press = m.point('click', m.node('s1')); m.lookPicker({ dp: press.defaultPrevented, heard });
            const miss = m.point('click', m.surface()); m.lookPicker({ dp: miss.defaultPrevented, heard });
            const inside = m.point('click', inner); m.lookPicker({ dp: inside.defaultPrevented });
            // Each draw of the canvas takes the last draw's name tag away and adds its own.
            m.app.renderCurrentPage(); m.lookPicker();
            m.point('mousemove', m.node('b1')); m.lookPicker();
            m.app.editMode = false; m.app.renderCurrentPage(); m.lookPicker();
            m.point('mousemove', m.node('b1')); m.lookPicker();
        });
        // The name it shows for every kind of control.
        await themeStudioCase(got, 'studio_names_every_kind', async (m) => {
            const kinds = ['button', 'label', 'slider', 'fader', 'select', 'text_input', 'status_led', 'gauge',
                'level_meter', 'list', 'matrix', 'group', 'image', 'clock', 'page_nav', 'camera_preset', 'keypad', 'custom'];
            m.init({ theme_id: 't1' }, t1, { elements: kinds.map((type) => ({ id: `k_${type}`, type, label: type })) });
            const names = [];
            for (const type of kinds) {
                const node = m.node(`k_${type}`);
                if (!node) { names.push(`${type}: not drawn`); continue; }
                m.point('mousemove', node);
                const tips = [...document.body.children].filter((n) => n.style && n.style.zIndex === '9999' && n.style.display === 'block');
                names.push(`${type}: ${tips.map((t) => t.textContent).join('|')}`);
            }
            m.look({ names });
        });
        comparePins('theme', got, THEME_PINS.theme);
    },
});

// --- One theme put on at a time, and only the one asked for last -------------
//
// A definition's theme goes on whole: its variables with the project's
// settings over them, whether the theme was fetched, handed over, or could not
// be had at all. A variable the new theme leaves out goes back to the
// stylesheet's own, an answer for a theme nobody names any more (or one asked
// for before the theme was saved) changes nothing, and a redraw that fails
// leaves the theme it was drawing, and every later one, free to go on.

/** A theme case run as a check: the first failed assertion fails the scenario. */
async function themeCheck(opts, script) {
    const got = {};
    await themeCase(got, 'check', opts, script);
    const threw = got.check.find((step) => step.threw);
    if (threw) throw new Error(threw.threw);
}

/** A custom property on the document, as the theme left it. */
function rootVar(name) {
    return document.documentElement.style.getPropertyValue(name);
}

/** The light built-in theme as shipped, which the panel draws for a light project whose theme cannot be had. */
function lightBuiltIn() {
    const file = path.join(__dirname, '..', '..', 'openavc', 'themes', 'light-modern.json');
    return JSON.parse(fs.readFileSync(file, 'utf8'));
}

Object.assign(tests, {
    async a_theme_redraw_that_fails_leaves_the_next_theme_free_to_go_on() {
        const t1 = themeFixture('t1');
        const t2 = themeFixture('t2', {
            variables: { panel_bg: '#202020' }, element_defaults: { button: { bg_color: '#654321' } },
        });
        await themeCheck({ answers: { t1, t2 } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            // The third draw is the redraw t2's arrival asks for.
            m.failDraw = (n) => n === 3;
            m.definition({ theme_id: 't2' }); await m.wait(10);
            m.failDraw = null;
            assert(m.n === 3, `the redraw was asked for and failed, drew ${m.n} times`);
            assert(m.app.theme.styleFor('button', {}).bg_color === '#654321',
                `the theme whose redraw failed keeps its element defaults, got ${JSON.stringify(m.app.theme.styleFor('button', {}))}`);
            assert(rootVar('--panel-bg') === '#202020', `t2 stays on the page, got ${rootVar('--panel-bg')}`);
            m.definition({ theme_id: 't1' }); await m.wait(10);
            assert(rootVar('--panel-bg') === '#101820', `the next theme goes on, got ${rootVar('--panel-bg')}`);
            assert(m.app.theme.styleFor('button', {}).bg_color === '#123456',
                `and its element defaults with it, got ${JSON.stringify(m.app.theme.styleFor('button', {}))}`);
            const drawn = m.n;
            m.definition({ theme_id: 't2' }); await m.wait(10);
            assert(rootVar('--panel-bg') === '#202020' && m.n > drawn + 1,
                `and the one after, redrawn when it lands, got ${rootVar('--panel-bg')} after ${m.n - drawn} draws`);
        });
    },

    async two_themes_asked_for_draw_the_one_asked_for_last() {
        const t1 = themeFixture('t1');
        const t2 = themeFixture('t2', { variables: { panel_bg: '#202020' }, element_defaults: { button: { bg_color: '#222222' } } });
        const t3 = themeFixture('t3', { variables: { panel_bg: '#303030' }, element_defaults: { button: { bg_color: '#333333' } } });
        await themeCheck({ answers: { t1, t2: { after: 500, answer: t2 }, t3: { after: 100, answer: t3 } } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            m.definition({ theme_id: 't2' }); m.definition({ theme_id: 't3' });
            await m.wait(100);
            assert(rootVar('--panel-bg') === '#303030', `t3 answers first and goes on, got ${rootVar('--panel-bg')}`);
            await m.wait(400); await m.wait(10);
            assert(rootVar('--panel-bg') === '#303030', `t2's late answer is for a theme nobody names, got ${rootVar('--panel-bg')}`);
            assert(m.app.theme.styleFor('button', {}).bg_color === '#333333',
                `the element defaults are t3's, got ${JSON.stringify(m.app.theme.styleFor('button', {}))}`);
            // A theme in hand named while another is on its way.
            m.definition({ theme_id: 't2' }); m.definition({ theme_id: 't3' }); await m.wait(500); await m.wait(10);
            assert(rootVar('--panel-bg') === '#303030', `the theme in hand, named last, stays on, got ${rootVar('--panel-bg')}`);
        });
    },

    async a_theme_asked_for_before_it_was_saved_is_not_drawn_over_the_saved_one() {
        const t0 = themeFixture('t0');
        const before = themeFixture('t1', { variables: { panel_bg: '#111111' } });
        const saved = themeFixture('t1', { variables: { panel_bg: '#222222' } });
        await themeCheck({ answers: { t0 } }, async (m) => {
            const answers = [{ after: 500, answer: before }, { after: 100, answer: saved }];
            const others = window.fetch;
            window.fetch = (url) => (String(url).endsWith('/api/themes/t1?written=true') ? themeAnswer(answers.shift()) : others(url));
            m.snapshot(); m.definition({ theme_id: 't0' }); await m.wait(10);
            m.definition({ theme_id: 't1' }); await m.wait(10);
            m.app.handleMessage({ type: 'themes.changed', theme_id: 't1' });
            await m.wait(100);
            assert(rootVar('--panel-bg') === '#222222', `the theme as saved goes on, got ${rootVar('--panel-bg')}`);
            await m.wait(400); await m.wait(10);
            assert(rootVar('--panel-bg') === '#222222', `the answer asked for before the save is not drawn, got ${rootVar('--panel-bg')}`);
        });
    },

    // A theme saved while the project draws another, then named again, is
    // drawn as saved: whether the panel had it in hand, an answer for it was
    // still on its way, or the save reached the Builder's canvas as a count.
    async a_theme_saved_while_another_is_drawn_is_drawn_as_saved() {
        const t0 = themeFixture('t0', { variables: { panel_bg: '#000000' } });
        const before = themeFixture('t1', { variables: { panel_bg: '#111111' } });
        const saved = themeFixture('t1', { variables: { panel_bg: '#222222' } });
        const answersForT1 = (answers) => {
            const others = window.fetch;
            window.fetch = (url) => (String(url).endsWith('/api/themes/t1?written=true') ? themeAnswer(answers.shift()) : others(url));
        };
        // In hand: t1 is drawn, the project moves to t0 (still on its way), t1 is saved and named again.
        await themeCheck({ answers: { t0: { after: 500, answer: t0 } } }, async (m) => {
            answersForT1([before, saved]);
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            m.definition({ theme_id: 't0' }); await m.wait(10);
            m.app.handleMessage({ type: 'themes.changed', theme_id: 't1' });
            m.definition({ theme_id: 't1' }); await m.wait(10);
            assert(rootVar('--panel-bg') === '#222222', `the theme in hand as it was saved, got ${rootVar('--panel-bg')}`);
            await m.wait(500);
        });
        // On its way: an answer for t1 asked for before the save lands after the one asked for since.
        await themeCheck({ answers: { t0 } }, async (m) => {
            answersForT1([{ after: 500, answer: before }, { after: 100, answer: saved }]);
            m.snapshot(); m.definition({ theme_id: 't0' }); await m.wait(10);
            m.definition({ theme_id: 't1' }); m.definition({ theme_id: 't0' }); await m.wait(10);
            m.app.handleMessage({ type: 'themes.changed', theme_id: 't1' });
            m.definition({ theme_id: 't1' }); await m.wait(100);
            assert(rootVar('--panel-bg') === '#222222', `the theme as saved goes on, got ${rootVar('--panel-bg')}`);
            await m.wait(400); await m.wait(10);
            assert(rootVar('--panel-bg') === '#222222', `the answer asked for before the save is not drawn, got ${rootVar('--panel-bg')}`);
        });
        // The Builder's canvas: its count of saved-theme changes moves while t1 is on its way.
        await themeCheck({ answers: { t0 } }, async (m) => {
            answersForT1([{ after: 500, answer: before }, { after: 100, answer: saved }]);
            m.app._takeEditorView({ themesVersion: 0 });
            m.snapshot(); m.definition({ theme_id: 't0' }); await m.wait(10);
            m.definition({ theme_id: 't1' });
            m.app._takeEditorView({ themesVersion: 1 });
            m.definition({ theme_id: 't1' }); await m.wait(100);
            await m.wait(400); await m.wait(10);
            assert(rootVar('--panel-bg') === '#222222', `the canvas draws the theme as saved, got ${rootVar('--panel-bg')}`);
        });
    },

    async a_variable_the_new_theme_lacks_is_taken_off_the_page() {
        const t1 = themeFixture('t1');
        const t2 = themeFixture('t2', { variables: { panel_bg: '#202020', font_family: 'Georgia' } });
        await themeCheck({ answers: { t1, t2 } }, async (m) => {
            document.documentElement.style.setProperty('--not-a-theme-variable', '7px');
            m.snapshot(); m.definition({ theme_id: 't1', accent_color: '#123123' }); await m.wait(10);
            assert(rootVar('--panel-text') === '#e0e0e0' && rootVar('--panel-accent') === '#123123',
                `t1 with the accent setting, got ${rootVar('--panel-text')} ${rootVar('--panel-accent')}`);
            m.definition({ theme_id: 't2' }); await m.wait(10);
            assert(rootVar('--panel-text') === '', `t2 sets no text colour: the stylesheet's own draws, got ${rootVar('--panel-text')}`);
            assert(rootVar('--panel-accent') === '', `nor an accent, and the setting is gone, got ${rootVar('--panel-accent')}`);
            assert(document.body.style.fontFamily === 'Georgia', `t2's font, got ${document.body.style.fontFamily}`);
            m.definition({ theme_id: 't1' }); await m.wait(10);
            assert(document.body.style.fontFamily === '', `t1 sets no font, got ${document.body.style.fontFamily}`);
            // An override left blank leaves the theme's own value.
            m.definition({ theme_id: 't1', theme_overrides: { panel_bg: null, accent: '' } }); await m.wait(10);
            assert(rootVar('--panel-bg') === '#101820' && rootVar('--panel-accent') === '#2196f3',
                `a blank override leaves the theme's value, got ${rootVar('--panel-bg')} ${rootVar('--panel-accent')}`);
            assert(rootVar('--not-a-theme-variable') === '7px', 'a property that is no theme variable is left alone');
        });
    },

    async a_theme_that_cannot_be_had_still_takes_the_projects_settings() {
        const t1 = themeFixture('t1');
        await themeCheck({ answers: { t1 } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            m.definition({ theme_id: 'gone', theme_overrides: { panel_bg: '#0e1216' }, accent_color: '#e91e63' }); await m.wait(10);
            assert(rootVar('--panel-bg') === '#0e1216', `the override goes on, got ${rootVar('--panel-bg')}`);
            assert(rootVar('--panel-accent') === '#e91e63', `the accent setting goes on, got ${rootVar('--panel-accent')}`);
            assert(rootVar('--panel-text') === '', `t1's text colour is taken off, got ${rootVar('--panel-text')}`);
            assert(m.app.theme.styleFor('button', {}).bg_color === undefined, 'no element defaults');
            const surface = m.app.root.querySelector(':scope > .panel-page');
            assert(surface.style.backgroundColor === '', `t1's page colour is not painted, got ${surface.style.backgroundColor}`);
            // A light project draws the light built-in's colours.
            m.definition({ theme: 'light', theme_id: 'gone' }); await m.wait(10);
            const light = lightBuiltIn().variables;
            for (const [name, value] of Object.entries(light)) {
                if (name === 'font_family') {
                    assert(document.body.style.fontFamily === value, `the light font, got ${document.body.style.fontFamily}`);
                    continue;
                }
                const property = `--panel-${name.replace(/^panel_/, '').replace(/_/g, '-')}`;
                const want = typeof value === 'number' ? `${value}rem` : value;
                assert(rootVar(property) === want, `${property} is the light theme's ${want}, got ${rootVar(property)}`);
            }
        });
    },

    // A page with no background of its own is painted from the theme's page
    // defaults when it is drawn, not by CSS: a theme that moves only that
    // colour has to draw the page again, as one that moves a control does.
    async a_theme_that_moves_only_the_page_colour_draws_the_page_again() {
        const t1 = themeFixture('t1');
        const t3 = themeFixture('t3', { variables: { panel_bg: '#303030' } });
        await themeCheck({ answers: { t1, t3 } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            const page = () => m.app.root.querySelector(':scope > .panel-page');
            assert(page().style.backgroundColor === 'rgb(16, 24, 32)', `t1's page colour, got ${page().style.backgroundColor}`);
            m.definition({ theme_id: 't3' }); await m.wait(10);
            assert(rootVar('--panel-bg') === '#303030', `t3 is on, got ${rootVar('--panel-bg')}`);
            assert(page().style.backgroundColor === 'rgb(48, 48, 48)',
                `the page is painted in t3's colour, got ${page().style.backgroundColor}`);
            // The same theme with a page colour of its own changes nothing on the page.
            const drawn = m.n;
            m.definition({ theme_id: 't3' }, { background: { color: '#445566' } }); await m.wait(10);
            assert(m.n === drawn + 1, `one draw for the definition, got ${m.n - drawn}`);
        });
    },

    // A custom control reads the theme when it opens, and is told it again
    // whenever the theme on the page changes while it is open: a theme that
    // lands after the control opened and moves only colours draws no page
    // again, so nothing else would tell it. Once for each change, and not at
    // all for a theme that changes nothing it was told.
    async a_custom_control_is_told_a_theme_that_lands_after_it_opened() {
        const t1 = themeFixture('t1');
        const t2 = themeFixture('t2', { variables: { ...t1.variables, panel_text: '#fafafa', accent: '#ff9800' } });
        const t2Again = themeFixture('t2Again', { variables: { ...t2.variables } });
        const ui = { elements: [customDef('cc'), { id: 'b1', type: 'button', label: 'Go' }] };
        const answers = { t1, t2: { after: 100, answer: t2 }, t2Again: { after: 100, answer: t2Again } };
        await themeCheck({ answers }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }, ui); await m.wait(10);
            m.definition({ theme_id: 't2' }, ui);
            const drawn = m.n;
            // The control on the page t2's draw made opens before t2 lands.
            const told = openedFrame(m.app, 'cc'); await m.settle();
            assert(toldColours(told) === 'openavc:init #e0e0e0 #2196f3', `it opens on t1's colours, got ${toldColours(told)}`);
            await m.wait(100); await m.wait(10);
            assert(m.n === drawn, `t2 moves only colours, so no page is drawn again, got ${m.n - drawn} draws`);
            assert(toldColours(told) === 'openavc:theme #fafafa #ff9800', `it is told t2's colours, got ${toldColours(told)}`);
            assert(told.length === 2, `once, got ${told.length} messages`);
            m.definition({ theme_id: 't2Again' }, ui);
            const again = openedFrame(m.app, 'cc'); await m.settle();
            await m.wait(100); await m.wait(10);
            assert(again.length === 1, `a theme that changes none of its colours tells it nothing, got ${again.length} messages`);
        });
    },

    // A theme's element default may name one of its variables, `var(name)`:
    // the control draws that variable as the page draws it, with the
    // project's settings over the theme. A variable the theme leaves out is
    // the stylesheet's own, a CSS custom property is left to the browser, and
    // a name that is no variable at all is no default, so the control's own
    // colour draws.
    async a_theme_default_naming_a_variable_draws_that_variable_as_the_page_does() {
        const defaults = {
            gauge: { gauge_color: 'var(accent)', gauge_bg_color: 'var(surface)' },
            list: { item_active_bg: 'var( accent )' },
            matrix: { crosspoint_active_color: 'var(--brand-blue)', crosspoint_inactive_color: 'var(nothing)' },
        };
        const t1 = themeFixture('t1', { element_defaults: defaults });
        const t2 = themeFixture('t2', { variables: { ...t1.variables, accent: '#ff9800' }, element_defaults: defaults });
        await themeCheck({ answers: { t1, t2: { after: 100, answer: t2 } } }, async (m) => {
            const arc = () => m.app.root.querySelector('[data-element-id="g1"] path:last-of-type').getAttribute('stroke');
            m.snapshot(); m.definition({ theme_id: 't1' }); await m.wait(10);
            assert(arc() === '#2196f3', `the theme's accent, got ${arc()}`);
            const gauge = m.app.theme.styleFor('gauge', {});
            assert(gauge.gauge_bg_color === '#2a2a4a', `a surface the theme leaves out is the stylesheet's, got ${gauge.gauge_bg_color}`);
            m.definition({ theme_id: 't1', accent_color: '#e91e63' }); await m.wait(10);
            assert(arc() === '#e91e63', `the project's Accent Color, got ${arc()}`);
            assert(m.app.theme.styleFor('list', {}).item_active_bg === '#e91e63',
                `the list's selected row, got ${m.app.theme.styleFor('list', {}).item_active_bg}`);
            m.definition({ theme_id: 't1', theme_overrides: { accent: '#00bcd4' } }); await m.wait(10);
            assert(arc() === '#00bcd4', `an override of the accent, got ${arc()}`);
            assert(m.app.theme.styleFor('gauge', { gauge_color: '#123123' }).gauge_color === '#123123', "the control's own colour wins");
            const matrix = m.app.theme.styleFor('matrix', {});
            assert(matrix.crosspoint_active_color === 'var(--brand-blue)', `a CSS custom property is the browser's, got ${matrix.crosspoint_active_color}`);
            assert(!('crosspoint_inactive_color' in matrix), `a name that is no variable is no default, got ${matrix.crosspoint_inactive_color}`);
            // A theme that lands after the page drew and moves only the
            // accent draws the page again: the gauge drew the old one itself.
            m.definition({ theme_id: 't2' }); await m.wait(10);
            await m.wait(100); await m.wait(10);
            assert(arc() === '#ff9800', `the accent of the theme that landed, got ${arc()}`);
        });
    },
});

/** The custom control `id` on the page, opened: every message the panel posts it from here on. */
function openedFrame(app, id) {
    const iframe = app.root.querySelector(`:scope > .panel-page [data-element-id="${id}"] iframe`);
    const told = [];
    Object.defineProperty(iframe, 'contentWindow', { value: { postMessage: (msg) => told.push(msg) }, configurable: true });
    iframe.dispatchEvent(new window.Event('load'));
    return told;
}

/** The last message a frame was posted, with the text and accent colours it carried. */
function toldColours(told) {
    const last = told[told.length - 1];
    return last && `${last.type} ${last.theme['--panel-text']} ${last.theme['--panel-accent']}`;
}

// --- ui.<id>.* overrides, as a script or macro sets and clears them ----------
//
// A script writes ui.<element id>.label, bg_color, text_color, opacity or
// visible; the panel draws it over the control, and when the key is cleared
// gives the control back what it would show had the override never been set.
// Each case draws a page, sends state the way the server does (state.update,
// state.delete) and records, step by step, what changed on every control's
// nodes, in panel_override_pins.json, recorded from the code before it moved.

const OVERRIDE_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_override_pins.json'), 'utf8'));

/** One control of each kind that takes an override, with a caption where it has one. */
const OVERRIDE_TYPES = [
    { id: 'x_button', type: 'button', label: 'Cap' },
    { id: 'x_label', type: 'label', text: 'Cap' },
    { id: 'x_led', type: 'status_led', label: 'Cap' },
    { id: 'x_slider', type: 'slider', label: 'Cap', min: 0, max: 100 },
    { id: 'x_nav', type: 'page_nav', label: 'Cap', target_page: 'main' },
    { id: 'x_select', type: 'select', label: 'Cap', options: [{ label: 'A', value: 'a' }] },
    { id: 'x_text', type: 'text_input', label: 'Cap' },
    { id: 'x_image', type: 'image', label: 'Cap' },
    { id: 'x_preset', type: 'camera_preset', label: 'Cap', preset_number: 1 },
    { id: 'x_list', type: 'list', label: 'Cap' },
    { id: 'x_gauge', type: 'gauge', label: 'Cap' },
    { id: 'x_meter', type: 'level_meter', label: 'Cap' },
    { id: 'x_fader', type: 'fader', label: 'Cap' },
    { id: 'x_group', type: 'group', label: 'Cap' },
    { id: 'x_clock', type: 'clock', label: 'Cap' },
    { id: 'x_keypad', type: 'keypad', label: 'Cap' },
];

/** The five override keys for an element, set to `values` (missing ones left alone). */
function overrideKeys(id, values) {
    const out = {};
    for (const [prop, value] of Object.entries(values)) out[`ui.${id}.${prop}`] = value;
    return out;
}

/**
 * A page of `elements` drawn live (or on the design canvas with `edit`), with
 * `state` in place first, and a recorder: `look()` notes what changed on each
 * control's nodes since the last look (`c`, by element id), and `set`,
 * `clear`, `redraw` drive it the way the server and the panel do.
 */
function overrideMount({ elements, state, edit, masters }) {
    const app = mkApp();
    app.editMode = !!edit;
    app.send = () => {};
    const placements = {};
    elements.forEach((e, i) => { placements[e.id] = { x: 2 + (i % 4) * 24, y: 2 + Math.floor(i / 4) * 20, w: 22, h: 16 }; });
    const proj = project({ elements, placements });
    if (masters) proj.ui.master_elements = masters;
    app.state = { ...(state || {}) };
    renderProject(app, proj);
    const ids = [...elements, ...(masters || [])].map((e) => e.id);
    const m = { app, seen: {}, steps: [] };
    m.look = (extra) => {
        const step = {};
        const changed = {};
        for (const id of ids) {
            const node = app.root.querySelector(`[data-element-id="${window.CSS.escape(id)}"]`);
            const now = node ? nodeSnapshot(node) : { gone: '1' };
            const was = m.seen[id] || {};
            const diff = {};
            for (const k of new Set([...Object.keys(was), ...Object.keys(now)])) {
                if (was[k] !== now[k]) diff[k] = now[k] ?? null;
            }
            m.seen[id] = now;
            if (Object.keys(diff).length) changed[id] = diff;
        }
        if (Object.keys(changed).length) step.c = changed;
        if (extra) Object.assign(step, extra);
        m.steps.push(step);
    };
    m.set = (changes) => { app.handleMessage({ type: 'state.update', changes }); m.look(); };
    m.clear = (keys) => { app.handleMessage({ type: 'state.delete', keys }); m.look(); };
    m.redraw = () => { app.renderCurrentPage(); m.look(); };
    m.look();
    return m;
}

/** One override case, on the harness's clock: a clock control draws the time. */
function overrideCase(got, name, opts, script) {
    withFakeTime(() => {
        const m = overrideMount(opts);
        try {
            script(m);
        } catch (e) {
            m.steps.push({ threw: String(e && e.message) });
        }
        got[name] = m.steps;
    });
}

Object.assign(tests, {
    ui_overrides_apply_and_clear_as_today() {
        const got = {};
        const run = (name, opts, script) => overrideCase(got, name, opts, script);
        const all = (values) => Object.assign({}, ...OVERRIDE_TYPES.map((e) => overrideKeys(e.id, values)));
        const keysOf = (props) => OVERRIDE_TYPES.flatMap((e) => props.map((p) => `ui.${e.id}.${p}`));

        // Every kind of control: all five set, changed, cleared two at a time, cleared.
        run('every_type', { elements: OVERRIDE_TYPES }, (m) => {
            m.set(all({ label: 'New', bg_color: '#112233', text_color: '#445566', opacity: 0.5, visible: false }));
            m.set(all({ visible: true, opacity: '0.25', label: 'Newer' }));
            m.clear(keysOf(['label', 'bg_color']));
            m.set(all({ label: 'Again' }));
            m.clear(keysOf(['label', 'bg_color', 'text_color', 'opacity', 'visible']));
            m.clear(keysOf(['label']));
        });
        // What a value reads as: words from anything, hidden only for false.
        run('values', { elements: [{ id: 'b', type: 'button', label: 'Go' }, { id: 'l', type: 'label', text: 'Words' }] }, (m) => {
            for (const v of ['', 0, false, 'false', 123, 'no', true, 'FALSE', 'Mixed <b>case</b>']) {
                m.set({ ...overrideKeys('b', { label: v, visible: v, opacity: v, bg_color: v }), ...overrideKeys('l', { label: v, visible: v, text_color: v }) });
            }
            m.set({ ...overrideKeys('b', { label: null, visible: null, opacity: null, bg_color: null }), ...overrideKeys('l', { label: null, visible: null, text_color: null }) });
            m.set(overrideKeys('b', { label: undefined }));
        });
        // A button's words beside an icon, with none of its own, or no words drawn at all.
        run('button_words', {
            elements: [
                { id: 'icon', type: 'button', label: 'Power', icon: 'power' },
                { id: 'icon_only', type: 'button', label: '', icon: 'power' },
                { id: 'bare', type: 'button' },
                { id: 'picture', type: 'button', label: 'Pic', button_image: '/p.png', display_mode: 'image' },
            ],
        }, (m) => {
            for (const id of ['icon', 'icon_only', 'bare', 'picture']) m.set(overrideKeys(id, { label: 'Set' }));
            for (const id of ['icon', 'icon_only', 'bare', 'picture']) m.set(overrideKeys(id, { label: '' }));
            m.clear(['ui.icon.label', 'ui.icon_only.label', 'ui.bare.label', 'ui.picture.label']);
        });
        // A label written as rich text gives back its bold and italic runs.
        run('rich_label', {
            elements: [
                { id: 'rich', type: 'label', text: 'Plain **bold** and *soft*', style: { white_space: 'pre-wrap' } },
                { id: 'flat', type: 'label', text: 'Plain **bold**' },
                { id: 'empty', type: 'label', text: '' },
                { id: 'rich_none', type: 'label', style: { white_space: 'pre-line' } },
            ],
        }, (m) => {
            m.set({ 'ui.rich.label': 'Over *it*', 'ui.flat.label': 'Over', 'ui.empty.label': 'Filled', 'ui.rich_none.label': '**x**' });
            m.set({ 'ui.rich.label': 'Again' });
            m.clear(['ui.rich.label', 'ui.flat.label', 'ui.empty.label', 'ui.rich_none.label']);
        });
        // A captioned control with no caption has no words to replace.
        run('no_caption', {
            elements: [
                { id: 's', type: 'slider', label: '' },
                { id: 'g', type: 'gauge' },
                { id: 'k', type: 'keypad', label: '' },
            ],
        }, (m) => {
            m.set({ ...overrideKeys('s', { label: 'S', bg_color: '#010101' }), ...overrideKeys('g', { label: 'G' }), ...overrideKeys('k', { label: 'K' }) });
            m.clear(['ui.s.label', 'ui.s.bg_color', 'ui.g.label', 'ui.k.label']);
        });
        // A control whose look moved after it was drawn: a cleared override
        // gives back the look it shows now, and one still set stays on top.
        const looked = {
            id: 'lit', type: 'button', label: 'Blank',
            style: { bg_color: '#424242', text_color: '#eeeeee' },
            bindings: { show: { look: {
                key: 'var.blank', condition: { equals: 'on' },
                style_active: { bg_color: '#ff9800', text_color: '#000000' }, label_active: 'Blanked',
            } } },
        };
        run('look_underneath', { elements: [looked] }, (m) => {
            m.set({ 'var.blank': 'on' });
            m.set(overrideKeys('lit', { bg_color: '#0000ff', label: 'Script', text_color: '#00ff00' }));
            m.set({ 'var.blank': 'off' });
            m.clear(['ui.lit.bg_color']);
            m.set({ 'var.blank': 'on' });
            m.clear(['ui.lit.label', 'ui.lit.text_color']);
            m.set({ 'var.blank': 'off' });
        });
        // Visibility handed back to the control's own visible_when.
        const shown = {
            id: 'vw', type: 'button', label: 'Shown',
            bindings: { show: { visible_when: { key: 'var.show', operator: 'eq', value: true } } },
        };
        run('visible_when_underneath', { elements: [shown, { id: 'plain', type: 'button', label: 'Plain' }], state: { 'var.show': true } }, (m) => {
            m.set({ 'ui.vw.visible': false, 'ui.plain.visible': false });
            m.set({ 'var.show': false });
            m.clear(['ui.vw.visible', 'ui.plain.visible']);
            m.set({ 'ui.vw.visible': true });
            m.set({ 'var.show': true });
            m.clear(['ui.vw.visible']);
        });
        // Set before the page is drawn, kept through a redraw, and on a master.
        run('set_before_drawing_and_redrawn', {
            elements: [{ id: 'b', type: 'button', label: 'Go', style: { bg_color: '#222222' } }],
            masters: [{ id: 'mst', type: 'label', text: 'Master', pages: '*' }],
            state: { ...overrideKeys('b', { label: 'Early', bg_color: '#330000' }), 'ui.mst.label': 'M!' },
        }, (m) => {
            m.redraw();
            m.set({ 'ui.b.opacity': 0.3 });
            m.redraw();
            m.clear(['ui.b.label', 'ui.b.bg_color', 'ui.b.opacity', 'ui.mst.label']);
            m.redraw();
        });
        // On the design canvas the same overrides draw, and the words given
        // back say which field they came from.
        run('design_canvas', {
            elements: [{ id: 'b', type: 'button', label: 'Go', icon: 'power' }, { id: 'l', type: 'label', text: 'Words' }],
            edit: true,
        }, (m) => {
            m.set({ ...overrideKeys('b', { label: 'Edit', bg_color: '#123123' }), 'ui.l.label': 'Over' });
            m.clear(['ui.b.label', 'ui.b.bg_color', 'ui.l.label']);
        });
        // A control's own opacity comes back, and one a look draws is drawn again.
        const dimmed = {
            id: 'dim', type: 'button', label: 'Dim',
            bindings: { show: { look: { key: 'var.dim', condition: { equals: true }, style_active: { opacity: 0.4 } } } },
        };
        run('opacity_underneath', {
            elements: [{ id: 'own', type: 'button', label: 'Own', style: { opacity: 0.8 } }, dimmed],
            state: { 'var.dim': false },
        }, (m) => {
            m.set({ 'ui.own.opacity': 0.3, 'var.dim': true });
            m.set({ 'ui.dim.opacity': 0.9 });
            m.clear(['ui.own.opacity']);
            m.clear(['ui.dim.opacity']);
        });
        // A control hidden by its visible_when when it was drawn, shown since.
        run('visible_when_starts_hidden', { elements: [shown], state: { 'var.show': false } }, (m) => {
            m.set({ 'ui.vw.opacity': 0.5 });
            m.set({ 'var.show': true });
            m.set({ 'ui.vw.visible': false });
            m.clear(['ui.vw.visible']);
        });
        comparePins('override', got, OVERRIDE_PINS.override);
    },
});

// --- Whether a control shows: an override and visible_when, on one node ------
//
// An aspect-locked control sits inside a placement box (modules/layout.js),
// and its visible_when shows or hides that box. A ui.<id>.visible override
// decides whether the control shows while it is set, over its visible_when
// too, so the two write the same node: the box when there is one.

const SHOW_WHEN = { show: { visible_when: { key: 'var.show', operator: 'eq', value: true } } };

/** A drawn control's own node, by id. */
function controlNode(app, id) {
    return app.root.querySelector(`[data-element-id="${window.CSS.escape(id)}"]`);
}

/** Whether a node is on screen: nothing from it up to the panel's root is display none. */
function onScreen(app, node) {
    for (let n = node; n && n !== app.root; n = n.parentElement) {
        if (window.getComputedStyle(n).display === 'none') return false;
    }
    return !!node;
}

/** The placement box an aspect-locked control sits in, or null. */
function placementBoxOf(node) {
    const box = node?.parentElement;
    return box && box.classList.contains('panel-placement') ? box : null;
}

Object.assign(tests, {
    ui_override_visible_wins_against_visible_when_on_an_aspect_locked_control() {
        withFakeTime(() => {
            const m = overrideMount({
                elements: [
                    { id: 'lk', type: 'button', label: 'Locked', aspect_lock: 1, bindings: SHOW_WHEN },
                    { id: 'free', type: 'button', label: 'Free', bindings: SHOW_WHEN },
                ],
                // A master with no id has no override, whatever state holds.
                masters: [{ type: 'label', text: 'Nameless', pages: '*', aspect_lock: 1, bindings: SHOW_WHEN }],
                state: { 'var.show': false, 'ui.undefined.visible': true },
            });
            const { app } = m;
            const nameless = [...app.root.querySelectorAll('.panel-placement')].find((b) => b.textContent.includes('Nameless'));
            assert(nameless, 'the nameless master is drawn in a placement box');
            const both = (want, when) => {
                for (const id of ['lk', 'free']) {
                    assert(onScreen(app, controlNode(app, id)) === want, `${id} ${want ? 'shows' : 'is hidden'} ${when}`);
                }
                assert(!onScreen(app, nameless) || app.state['var.show'] === true, `the nameless master follows its visible_when ${when}`);
            };
            both(false, 'while its visible_when is false');
            m.set({ 'ui.lk.visible': true, 'ui.free.visible': true });
            both(true, 'once an override shows it over a false visible_when');
            m.set({ 'var.show': true });
            m.set({ 'var.show': false });
            both(true, 'while the override stands through its visible_when changing');
            m.clear(['ui.lk.visible', 'ui.free.visible']);
            both(false, 'once the override is cleared, by its visible_when again');
            m.set({ 'var.show': true });
            both(true, 'by its visible_when');
            m.set({ 'ui.lk.visible': false, 'ui.free.visible': 'false' });
            both(false, 'once an override hides it over a true visible_when');
            m.redraw();
            both(false, 'through a redraw, the override still set');
            m.clear(['ui.lk.visible', 'ui.free.visible']);
            both(true, 'once that override is cleared');
        });
    },

    ui_override_visible_hides_the_placement_box_of_an_aspect_locked_control() {
        withFakeTime(() => {
            const m = overrideMount({ elements: [{ id: 'lk', type: 'button', label: 'Locked', aspect_lock: 2 }] });
            const node = controlNode(m.app, 'lk');
            const box = placementBoxOf(node);
            assert(box, 'an aspect-locked control is drawn in a placement box');
            const drawn = node.getAttribute('style');
            m.set({ 'ui.lk.visible': false, 'ui.lk.bg_color': '#102030' });
            assert(box.style.display === 'none', `the override hides the box visible_when would, got "${box.style.display}"`);
            assert(node.style.display === '', `and leaves the control's own display alone, got "${node.style.display}"`);
            assert(box.style.backgroundColor === '', 'a colour stays on the control, not the box around it');
            m.clear(['ui.lk.visible', 'ui.lk.bg_color']);
            assert(box.style.display === '', `cleared, the box shows again, got "${box.style.display}"`);
            assert(node.getAttribute('style') === drawn, `the control is as it was drawn, got "${node.getAttribute('style')}"`);
        });
    },

    ui_override_visible_cleared_leaves_a_placeholder_as_it_was_drawn() {
        withFakeTime(() => {
            const placeholder = (id, extra) => ({ id, type: 'plugin', plugin_id: '', plugin_type: '', bindings: SHOW_WHEN, ...extra });
            const m = overrideMount({
                elements: [placeholder('pl_locked', { aspect_lock: 1 }), placeholder('pl_free')],
                state: { 'var.show': true },
            });
            for (const id of ['pl_locked', 'pl_free']) {
                const node = controlNode(m.app, id);
                assert(node && node.classList.contains('panel-plugin'), `${id} draws the unconfigured plugin placeholder`);
                const drawn = node.getAttribute('style');
                m.set({ [`ui.${id}.visible`]: false });
                assert(!onScreen(m.app, node), `${id} is hidden by its override`);
                m.clear([`ui.${id}.visible`]);
                assert(onScreen(m.app, node), `${id} shows again once the override is cleared`);
                assert(node.getAttribute('style') === drawn,
                    `${id} lays out as it was drawn: "${drawn}", got "${node.getAttribute('style')}"`);
                const computed = window.getComputedStyle(node);
                assert(computed.display === 'flex' && computed.flexDirection === 'column',
                    `${id} keeps its column layout, got ${computed.display} ${computed.flexDirection}`);
            }
        });
    },
});

// --- The project's own CSS: css_class and the project stylesheet --------------
//
// A control's css_class becomes its class attribute, token by token; the
// project stylesheet (ui.custom_css) goes in one style node after the panel's
// own, every declaration in it raised to !important except inside @keyframes,
// rewritten only when its text changes. Each case draws pages the way a
// definition does and records, step by step, the style nodes in the document
// (how many, which one, its text), the rules the browser parsed from it, each
// control's classes and the warnings logged, in panel_stylesheet_pins.json,
// recorded from the code before it moved.

const STYLESHEET_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_stylesheet_pins.json'), 'utf8'));

/** Every rule in a sheet as the browser serialises it, nested rules indented. */
function sheetRules(rules, depth = 0) {
    const out = [];
    for (const rule of rules || []) {
        if (rule.cssRules && rule.type !== 1) {
            out.push(`${' '.repeat(depth)}@${rule.type} ${rule.conditionText || rule.name || rule.media?.mediaText || ''}`);
            out.push(...sheetRules(rule.cssRules, depth + 1));
        } else {
            out.push(' '.repeat(depth) + rule.cssText);
        }
    }
    return out;
}

function stylesheetCase(got, name, script) {
    for (const n of document.querySelectorAll('#panel-custom-css')) n.remove();
    const app = mkApp();
    app.send = () => {};
    const m = { app, steps: [], w: [], seen: 0 };
    const warn = console.warn;
    console.warn = (...args) => { m.w.push(args.map(String).join(' ')); };
    m.look = (extra) => {
        const step = {};
        const nodes = [...document.querySelectorAll('#panel-custom-css')];
        step.nodes = nodes.map((n) => {
            if (!n.__pinned) { m.seen += 1; n.__pinned = m.seen; }
            return `#${n.__pinned} in ${n.parentNode ? n.parentNode.nodeName : 'nothing'} last=${n === document.head.lastElementChild}`;
        });
        const node = nodes[0];
        if (node) {
            step.text = node.textContent;
            try { step.rules = sheetRules(node.sheet && node.sheet.cssRules); } catch (e) { step.rules = `unreadable: ${e.message}`; }
        }
        const classes = {};
        for (const el of app.root.querySelectorAll('[data-element-id]')) classes[el.dataset.elementId] = el.className;
        step.cls = classes;
        if (m.w.length) step.w = m.w.splice(0);
        if (extra) Object.assign(step, extra);
        m.steps.push(step);
    };
    m.draw = (custom_css, elements = []) => {
        const placements = {};
        elements.forEach((e, i) => { placements[e.id] = { x: 2 + i * 10, y: 2, w: 9, h: 9 }; });
        const proj = project({ elements, placements });
        if (custom_css !== undefined) proj.ui.custom_css = custom_css;
        renderProject(app, proj);
        m.look();
    };
    try {
        script(m);
    } catch (e) {
        m.steps.push({ threw: String(e && e.message) });
    } finally {
        console.warn = warn;
        for (const n of document.querySelectorAll('#panel-custom-css')) n.remove();
    }
    got[name] = m.steps;
}

Object.assign(tests, {
    project_stylesheet_applies_as_today() {
        const got = {};
        const run = (name, script) => stylesheetCase(got, name, script);
        const SHEET = [
            '.brand { background: #8AB493; color: white }',
            '.quoted { font-family: "A;B", serif; background-image: url("data:image/png;base64,AA;BB") }',
            '.paren { background-image: url(data:image/png;base64,CC;DD); color: rgb(1, 2, 3) }',
            '.already { color: red !important; border-color: blue ! important; opacity: 0.5 }',
            '.vars { --brand: #8AB493; background: var(--brand); border: 1px solid var(--brand) }',
            '.escaped { font-family: "a\\";b", sans-serif; width: 10px }',
            '.empty { }',
            '@media (min-width: 1px) { .wide { color: blue; margin: 0 } @media (max-width: 9999px) { .deep { padding: 1px } } }',
            '@supports (display: grid) { .grid { display: grid } }',
            '@keyframes pulse { from { opacity: 0 } to { opacity: 1 } }',
            '.after-frames { color: green }',
        ].join('\n');

        // A sheet drawn, drawn again unchanged, changed, emptied, and drawn again.
        run('sheet_lifecycle', (m) => {
            m.draw(SHEET);
            m.draw(SHEET);
            m.draw('.only { color: teal }');
            m.draw('');
            m.draw(SHEET);
            m.draw(undefined);
            m.draw(5);
            m.draw('.back { color: navy }');
            m.draw(null);
        });
        // The node taken out from under the panel, or put there by somebody else first.
        run('sheet_node_moved', (m) => {
            m.draw('.one { color: red }');
            document.getElementById('panel-custom-css').remove(); m.look();
            m.draw('.one { color: red }');
            m.draw('.two { color: blue }');
            const theirs = document.createElement('style');
            theirs.id = 'panel-custom-css';
            theirs.textContent = '.two { color: blue }';
            document.getElementById('panel-custom-css').replaceWith(theirs); m.look();
            m.draw('.two { color: blue }');
            m.draw('.three { color: green }');
            const other = mkApp(); other.send = () => {};
            renderProject(other, Object.assign(project({}), { ui: { ...project({}).ui, custom_css: '.four { color: black }' } }));
            m.look();
            m.draw('.three { color: green }');
        });
        // Declarations the splitter has to read past.
        for (const [name, text] of [
            ['semicolon_in_quotes', '.a { font-family: "x;y;z", serif; color: red }'],
            ['semicolon_in_parens', '.a { background: url(a;b.png) no-repeat; color: red }'],
            ['nested_parens', '.a { width: calc(100% - (2 * 3px)); color: red }'],
            ['unbalanced_close', '.a { color: red; } .b { width: calc(1px)) }'],
            ['single_quotes', ".a { font-family: 'q;r'; color: red }"],
            ['backslash', '.a { font-family: "s\\\\;t"; color: red }'],
            ['important_spacing', '.a { color: red !IMPORTANT; width: 1px!important }'],
            ['custom_property_only', '.a { --x: 1; --y: (a;b) }'],
            ['trailing_backslash', '.a { width: 1px; font-family: x\\ }'],
            ['unparseable', '.a { color: red; --r: "unterminated }'],
        ]) {
            run(`split_${name}`, (m) => { m.draw(text); });
        }
        // css_class: tokens on any whitespace, and nothing for what is not a string.
        run('css_classes', (m) => {
            m.draw('', [
                { id: 'a', type: 'button', label: 'A', css_class: '  big  red ' },
                { id: 'b', type: 'button', label: 'B', css_class: 'tab\tline\nbreak' },
                { id: 'c', type: 'button', label: 'C', css_class: 5 },
                { id: 'd', type: 'button', label: 'D', css_class: ['x'] },
                { id: 'e', type: 'button', label: 'E', css_class: '' },
                { id: 'f', type: 'label', text: 'F', css_class: 'panel-element odd one' },
                { id: 'g', type: 'slider', label: 'G', css_class: 'brand' },
                { id: 'h', type: 'group', label: 'H', css_class: 'boxed', children: [{ id: 'h1', type: 'button', label: 'In', css_class: 'inner' }] },
            ]);
        });
        comparePins('stylesheet', got, STYLESHEET_PINS.stylesheet);
    },
});

// --- Availability pins ------------------------------------------------------
//
// Whether a reading can be believed and whether a press can land: the device
// a state key reports from, the platform's own keys that keep rendering, the
// asleep device a wake control still reads, the reading mark tallied per
// element, the action mark, a matrix marked row by row, Preview's copy of
// what each press reaches, and which bindings a change of state reaches. Each
// case draws a page, sends state the way the server does and records, step by
// step, what changed on every control's nodes and which bindings were drawn
// again (`e`), in panel_availability_pins.json, recorded from the code before
// it moved.

const AVAILABILITY_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_availability_pins.json'), 'utf8'));

/** One control of each kind that draws a reading, all reading device `d` (the select's look reads `e`). */
const READING_ELEMENTS = [
    { id: 'r_feedback', type: 'button', label: 'Mute',
      bindings: { show: { look: { key: 'device.d.mute', default_state: 'off',
          states: { on: { label: 'MUTED', bg_color: '#cc0000' }, off: { label: 'LIVE', bg_color: '#111111' } } } } } },
    toggleButton('r_toggle', 'device.d.power', true),
    { id: 'r_text', type: 'label', text: '', bindings: { show: { value: { key: 'device.d.input' } } } },
    { id: 'r_label_look', type: 'label', text: 'Amp',
      bindings: { show: { look: { key: 'device.d.mute', default_state: 'off',
          states: { on: { label: 'MUTED', text_color: '#ff0000' } } } } } },
    { id: 'r_led', type: 'status_led',
      bindings: { show: { look: { key: 'device.d.power', map: { true: '#00ff00', false: '#ff0000' }, default: '#9E9E9E' } } } },
    { id: 'r_slider', type: 'slider', min: 0, max: 100, bindings: { show: { value: { key: 'device.d.v' } } } },
    { id: 'r_fader', type: 'fader', min: 0, max: 100, bindings: { show: { value: { key: 'device.d.v' } } } },
    { id: 'r_gauge', type: 'gauge', min: 0, max: 100, bindings: { show: { value: { key: 'device.d.v' } } } },
    { id: 'r_meter', type: 'level_meter', min: 0, max: 100, style: { meter_segments: 4 },
      bindings: { show: { value: { key: 'device.d.v' } } } },
    { id: 'r_select', type: 'select', options: [{ label: 'A', value: 'a' }, { label: 'B', value: 'b' }],
      bindings: { show: { value: { key: 'device.d.input' },
          look: { key: 'device.e.input', style_map: { a: { bg_color: '#123456' }, b: { bg_color: '#654321' } } } } } },
    { id: 'r_textin', type: 'text_input', bindings: { show: { value: { key: 'device.d.field' } } } },
    { id: 'r_list', type: 'list', items: [{ label: 'One', value: '1' }],
      bindings: { show: { items: { key_pattern: 'device.d.src.*.name' }, value: { key: 'device.d.sel' } } } },
    { id: 'r_image', type: 'image',
      bindings: { show: { look: { key: 'device.d.mute', default_state: 'off',
          states: { on: { image: '/on.png' }, off: { image: '/off.png' } } } } } },
    { id: 'r_nav', type: 'page_nav', label: 'Go', target_page: 'main',
      bindings: { show: { look: { key: 'device.d.mute', default_state: 'off',
          states: { on: { bg_color: '#00aa00' } } } } } },
    { id: 'r_group', type: 'group', label: 'G',
      bindings: { show: { look: { key: 'device.d.mute', default_state: 'off',
          states: { on: { bg_color: '#0000aa' } } } } } },
    { id: 'r_visible', type: 'button', label: 'Shown',
      bindings: { show: { visible_when: { key: 'device.d.power', operator: 'eq', value: true } } } },
    { id: 'r_progress', type: 'label', text: '', bindings: { show: { value: { source: 'macro_progress', macro: 'm1', idle_text: 'Idle' } } } },
];

const READING_STATE = {
    'device.d.connected': true, 'device.d.presence': 'online', 'device.e.connected': true, 'device.e.presence': 'online',
    'device.d.mute': 'on', 'device.d.power': true, 'device.d.input': 'b', 'device.d.v': 40,
    'device.d.field': 'Podium', 'device.d.sel': '1', 'device.e.input': 'a',
    'device.d.src.1.name': 'Laptop', 'device.d.src.2.name': 'Camera',
};

/**
 * A page of `elements` with `state` in place first, drawn live (or on the
 * design canvas with `edit`, or as Preview with `embedded`), with a recorder:
 * `look()` notes what changed on each control's nodes since the last look
 * (`c`) and which bindings were drawn since (`e`, element:type); `set`,
 * `clear`, `snapshot` and `frame` drive it the way the server does.
 */
function availabilityMount({ elements, state, edit, embedded, masters }) {
    const app = mkApp();
    app.editMode = !!edit;
    if (embedded) app.embedded = true;
    app.send = () => {};
    const drawn = [];
    const evaluate = app._evaluateBinding.bind(app);
    app._evaluateBinding = (b) => { drawn.push(`${b.elementDef?.id}:${b.type}`); return evaluate(b); };
    const placements = {};
    elements.forEach((e, i) => { placements[e.id] = { x: 1 + (i % 5) * 19, y: 1 + Math.floor(i / 5) * 19, w: 18, h: 17 }; });
    const proj = project({ elements, placements });
    if (masters) proj.ui.master_elements = masters;
    app.state = { ...(state || {}) };
    renderProject(app, proj);
    const ids = [...elements, ...(masters || [])].map((e) => e.id);
    const m = { app, proj, seen: {}, steps: [] };
    m.look = (extra) => {
        const step = {};
        const changed = {};
        for (const id of ids) {
            const node = app.root.querySelector(`[data-element-id="${window.CSS.escape(id)}"]`);
            const now = node ? nodeSnapshot(node) : { gone: '1' };
            const was = m.seen[id] || {};
            const diff = {};
            for (const k of new Set([...Object.keys(was), ...Object.keys(now)])) {
                if (was[k] !== now[k]) diff[k] = now[k] ?? null;
            }
            m.seen[id] = now;
            if (Object.keys(diff).length) changed[id] = diff;
        }
        if (Object.keys(changed).length) step.c = changed;
        if (drawn.length) step.e = drawn.splice(0);
        if (extra) Object.assign(step, extra);
        m.steps.push(step);
    };
    m.set = (changes) => { app.handleMessage({ type: 'state.update', changes }); m.look(); };
    m.clear = (keys) => { app.handleMessage({ type: 'state.delete', keys }); m.look(); };
    m.snapshot = (s) => { app.handleMessage({ type: 'state.snapshot', state: s }); m.look(); };
    m.frame = (msg) => { app.handleMessage(msg); m.look(); };
    m.redraw = () => { app.renderCurrentPage(); m.look(); };
    m.look();
    return m;
}

/** One availability case, on the harness's clock (a control may draw the time); jsdom has no scrolling. */
function availabilityCase(got, name, opts, script) {
    const realScroll = window.Element.prototype.scrollIntoView;
    window.Element.prototype.scrollIntoView = function () {};
    try {
        withFakeTime(() => {
            let m;
            try {
                m = availabilityMount(opts);
                script(m);
            } catch (e) {
                (m ? m.steps : (got[name] = [])).push({ threw: String(e && e.message) });
            }
            if (m) got[name] = m.steps;
        });
    } finally {
        window.Element.prototype.scrollIntoView = realScroll;
    }
}

/** The device a key reports from, as the panel decides it. */
const deviceOfKey = (app, key) => availability().deviceIdForKey(key);
/** Every device a binding reads from, as the panel decides it. */
const devicesOfBinding = (app, b) => availability().bindingDeviceIds(b);
/** Mark (or clear) the element a binding draws into, as the panel does, its device away or back. */
const markReading = (app, b, offline) => {
    const key = b.binding?.key;
    if (key) app.state = { ...app.state, [key]: 1, [`device.${deviceOfKey(app, key)}.presence`]: offline ? 'offline' : 'online' };
    app.availability.markReading(b);
};

Object.assign(tests, {
    availability_marks_and_reach_as_today() {
        const got = {};
        const run = (name, opts, script) => availabilityCase(got, name, opts, script);

        // Every kind of reading: the device goes, sleeps, comes back, is
        // forgotten; a key nothing reads; a key one control reads; a second
        // device under one control; the whole state replaced.
        run('every_reading', { elements: READING_ELEMENTS, state: READING_STATE }, (m) => {
            m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
            m.set({ 'device.d.asleep': true, 'device.d.presence': 'asleep' });
            m.set({ 'var.nothing': 1 });
            m.set({ 'device.d.v': 55 });
            m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
            m.clear(['device.d.connected', 'device.d.presence']);
            m.set({ 'device.e.connected': false, 'device.e.presence': 'offline' });
            m.set({ 'device.d.connected': false, 'device.d.presence': 'asleep' });
            m.set({ 'device.e.connected': true, 'device.e.presence': 'online' });
            m.set({ 'device.d.src.3.name': 'Doc cam', 'device.d.mute': 'off' });
            // A part of the word on its own, a child's here, redraws nothing of the device.
            m.set({ 'device.d.input.1.connected': false });
            m.set({ 'device.d.asleep': false, 'device.d.presence': 'offline', 'device.x.connected': false, 'device.x.presence': 'offline' });
            m.snapshot({ ...READING_STATE, 'device.d.connected': false, 'device.d.presence': 'offline' });
            m.snapshot({ 'device.d.connected': true, 'device.d.presence': 'online' });
            m.redraw();
        });

        // The platform's own account of a device and of a child keeps
        // rendering while the device is gone; a reading does not.
        const platformLabels = [
            'connected', 'enabled', 'name', 'offline_detail', 'offline_reason', 'orphan_reason', 'orphaned',
            'paused', 'paused_for', 'reconnect_attempt', 'reconnect_failed', 'restarting', 'asleep',
            'wake_command', 'web_ui_url', 'gain',
        ].map((prop) => ({ id: `p_${prop}`, type: 'label', text: '', bindings: { show: { value: { key: `device.d.${prop}` } } } }));
        const childLabels = ['online', 'offline_reason', 'offline_detail', 'label', 'mute', 'connected']
            .map((prop) => ({ id: `c_${prop}`, type: 'label', text: '', bindings: { show: { value: { key: `device.d.input.1.${prop}` } } } }));
        const oddLabels = [
            ['o_four', 'device.d.input.1'], ['o_six', 'device.d.input.1.sub.online'], ['o_var', 'var.d'],
            ['o_plugin', 'plugin.d.connected'], ['o_short', 'device.d'], ['o_empty_id', 'device..gain'],
            ['o_prop_child', 'device.d.name.1.gain'], ['o_prop_four', 'device.d.enabled.x'],
        ].map(([id, key]) => ({ id, type: 'label', text: '', bindings: { show: { value: { key } } } }));
        const allLabels = [...platformLabels, ...childLabels, ...oddLabels];
        const valued = {};
        for (const e of allLabels) valued[e.bindings.show.value.key] = `v:${e.id}`;
        run('platform_keys', { elements: allLabels, state: { ...valued, 'device.d.connected': true, 'device.d.presence': 'online', '': 1 } }, (m) => {
            m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
            m.set({ 'device..connected': false });
            m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
        });

        // A wake control keeps its reading while its device is asleep on
        // purpose; one that does not wake it greys like any other.
        const wakeElements = [
            { id: 'w_power', type: 'button', label: 'Power', wake_devices: ['d'],
              bindings: { show: { look: { key: 'device.d.power', default_state: 'false',
                  states: { true: { label: 'ON', bg_color: '#00aa00' }, false: { label: 'OFF' } } } } } },
            { id: 'w_other', type: 'button', label: 'Input',
              bindings: { show: { look: { key: 'device.d.input', default_state: 'a', states: { a: { label: 'A' } } } } } },
            { id: 'w_two', type: 'label', text: '', wake_devices: ['d'],
              bindings: { show: { value: { key: 'device.e.v' } } } },
            { id: 'w_bad', type: 'label', text: '', wake_devices: 'd',
              bindings: { show: { value: { key: 'device.d.v' } } } },
        ];
        const wakeState = { 'device.d.connected': true, 'device.d.presence': 'online', 'device.e.connected': true, 'device.e.presence': 'online', 'device.d.power': false, 'device.d.input': 'a', 'device.e.v': 3, 'device.d.v': 4 };
        run('wake', { elements: wakeElements, state: wakeState }, (m) => {
            m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
            m.set({ 'device.d.asleep': true, 'device.d.presence': 'asleep' });
            m.set({ 'device.e.connected': false, 'device.e.presence': 'asleep', 'device.e.asleep': true });
            // The asleep flag alone moves nothing; the word beside it does.
            m.set({ 'device.d.asleep': 'true' });
            m.set({ 'device.d.input.1.asleep': true });
            m.set({ 'device.d.asleep': false, 'device.d.presence': 'offline' });
            m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
        });

        // The design canvas draws the control as designed, whatever the room says.
        run('design_canvas', { elements: [...READING_ELEMENTS, ...wakeElements.slice(0, 1)], state: { ...READING_STATE, 'device.d.connected': false, 'device.d.presence': 'asleep', 'device.d.asleep': true }, edit: true }, (m) => {
            m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
            m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
        });

        // A press that cannot land: nothing it reaches is up. A reading mark
        // already there wins; a control reaching nothing carries no mark.
        const actionElements = [
            { id: 'a_one', type: 'button', label: 'One', action_devices: ['d'] },
            { id: 'a_two', type: 'button', label: 'Two', action_devices: ['d', 'e'] },
            { id: 'a_none', type: 'button', label: 'None', action_devices: [] },
            { id: 'a_unset', type: 'button', label: 'Unset' },
            { id: 'a_odd', type: 'button', label: 'Odd', action_devices: 'd' },
            { id: 'a_both', type: 'button', label: 'Both', action_devices: ['d'],
              bindings: { show: { look: { key: 'device.d.mute', default_state: 'off', states: { on: { label: 'M' } } } } } },
        ];
        run('actions', { elements: actionElements, state: { 'device.d.connected': true, 'device.d.presence': 'online', 'device.e.connected': true, 'device.e.presence': 'online', 'device.d.mute': 'on' } }, (m) => {
            m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
            m.set({ 'device.e.connected': false, 'device.e.presence': 'offline' });
            m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
            m.set({ 'device.d.connected': false, 'device.d.presence': 'offline', 'device.e.connected': true, 'device.e.presence': 'online' });
            m.clear(['device.d.connected', 'device.d.presence']);
            m.set({ 'device.e.connected': false, 'device.e.presence': 'offline', 'device.d.connected': false, 'device.d.presence': 'offline' });
            m.redraw();
            // An entry with no node to mark is passed over.
            m.app.elementMap.no_node = { elementDef: { id: 'no_node', action_devices: ['d'] } };
            m.app.elementMap.no_class = { el: {}, elementDef: { id: 'no_class', action_devices: ['d'] } };
            m.set({ 'device.e.connected': true, 'device.e.presence': 'online' });
        });

        // Preview draws the Builder's copy, so what each press reaches comes
        // from the server's own definition, matched by id, and follows it.
        const served = (actions, wakes) => ({
            pages: [{ id: 'main', elements: [
                { id: 'a_one', action_devices: actions.a_one, wake_devices: wakes.a_one },
                { id: 'a_two', action_devices: actions.a_two },
                { id: 'w_power', wake_devices: wakes.w_power },
            ] }, { id: 'other' }, null, { id: 'bad', elements: 'x' }],
            master_elements: [{ id: 'a_none', action_devices: actions.a_none }],
        });
        run('preview_served', {
            elements: [...actionElements, wakeElements[0]], embedded: true,
            state: { 'device.d.connected': false, 'device.d.presence': 'asleep', 'device.e.connected': true, 'device.e.presence': 'online', 'device.d.asleep': true, 'device.d.power': true, 'device.d.mute': 'on' },
        }, (m) => {
            m.frame({ type: 'ui.definition', ui: served({ a_one: ['e'], a_two: ['d'], a_none: ['d'] }, { w_power: [] }) });
            m.set({ 'device.d.power': 'on' });
            m.set({ 'device.e.connected': false, 'device.e.presence': 'offline' });
            m.frame({ type: 'ui.definition', ui: served({ a_one: [], a_two: ['d', 'e'] }, { w_power: ['d'], a_one: ['d'] }) });
            m.set({ 'device.d.power': false });
            m.frame({ type: 'ui.definition', ui: { pages: 'none', master_elements: null } });
            m.set({ 'device.d.connected': true, 'device.d.presence': 'online' });
            m.frame({ type: 'ui.definition', ui: null });
        });
        // The design canvas keeps nothing from the server.
        run('canvas_served', { elements: actionElements, embedded: true, edit: true, state: { 'device.d.connected': false, 'device.d.presence': 'offline' } }, (m) => {
            m.frame({ type: 'ui.definition', ui: served({ a_unset: ['d'] }, {}) });
            m.set({ 'device.e.connected': false, 'device.e.presence': 'offline' });
        });

        // A matrix is marked one destination at a time, and reads its route keys by name.
        const matrixElements = (style) => [{
            id: `mx_${style}`, type: 'matrix', matrix_style: style,
            matrix_config: {
                sources: [{ value: 1, label: 'Laptop' }, { value: 2, label: 'Cam' }],
                destinations: [
                    { value: 1, label: 'Left', route_key: 'device.sw_a.route_1' },
                    { value: 2, label: 'Right', route_key: 'device.sw_b.route_1' },
                    { value: 3, label: 'Var', route_key: 'var.route_3' },
                ],
            },
        }];
        for (const style of ['dropdown', 'crosspoint', 'tile_wall']) {
            run(`matrix_${style}`, {
                elements: [...matrixElements(style), { id: 'mx_other', type: 'label', text: '', bindings: { show: { value: { key: 'device.sw_a.name' } } } }],
                state: { 'device.sw_a.connected': true, 'device.sw_a.presence': 'online', 'device.sw_a.route_1': 1, 'device.sw_b.connected': true, 'device.sw_b.presence': 'online', 'device.sw_b.route_1': 2, 'var.route_3': 1 },
            }, (m) => {
                m.set({ 'device.sw_b.connected': false, 'device.sw_b.presence': 'offline' });
                m.set({ 'device.sw_a.route_1': 2 });
                m.set({ 'device.sw_a.connected': false, 'device.sw_a.presence': 'offline' });
                m.set({ 'var.route_3': 2 });
                m.set({ 'device.sw_a.name': 'Switcher' });
                m.set({ 'device.sw_a.connected': true, 'device.sw_a.presence': 'online', 'device.sw_b.connected': true, 'device.sw_b.presence': 'online' });
            });
        }

        // Which bindings a change reaches: by a key read whole, by a key under
        // a pattern, by any of several conditions' keys, and by a device whose
        // reachability moved even though the binding's own key did not.
        const reachElements = [
            { id: 'v_all', type: 'button', label: 'All',
              bindings: { show: { visible_when: { all: [{ key: 'device.d.power', value: true }, { key: 'var.mode', value: 'x' }] } } } },
            { id: 'v_any', type: 'button', label: 'Any',
              bindings: { show: { visible_when: { any: [{ key: 'device.e.power', operator: 'truthy' }, { key: 'var.mode', operator: 'eq', value: 'y' }] } } } },
            { id: 'v_var', type: 'button', label: 'Var',
              bindings: { show: { visible_when: { key: 'var.mode', operator: 'ne', value: 'z' } } } },
            { id: 'l_items', type: 'list', items: [], bindings: { show: { items: { key_pattern: 'device.d.src.*.name' } } } },
            { id: 'l_var', type: 'list', items: [], bindings: { show: { items: { key_pattern: 'var.row_*' } } } },
            { id: 't_key', type: 'label', text: '', bindings: { show: { value: { key: 'device.e.v' } } } },
            { id: 't_var', type: 'label', text: '', bindings: { show: { value: { key: 'var.v' } } } },
            { id: 't_none', type: 'label', text: '', bindings: { show: { value: { source: 'macro_progress', macro: 'm' } } } },
        ];
        run('reach', { elements: reachElements, state: { 'device.d.connected': true, 'device.d.presence': 'online', 'device.e.connected': true, 'device.e.presence': 'online', 'device.d.power': true, 'var.mode': 'x' } }, (m) => {
            m.set({ 'var.unread': 1 });
            m.set({ 'var.mode': 'y' });
            m.set({ 'device.d.src.1.name': 'A' });
            m.set({ 'device.d.src': 'flat' });
            m.set({ 'var.row_1': 'R' });
            m.set({ 'var.row': 'no star' });
            m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
            m.set({ 'device.e.connected': false, 'device.e.presence': 'offline' });
            m.set({ 'device.e.v': 9, 'var.v': 8 });
            m.set({ 'device.d.asleep': true, 'device.d.presence': 'asleep' });
            m.set({ 'device.d.src.1.asleep': true });
            // A key that only ends in a part of the word reaches what reads it, no more.
            m.set({ 'device.d.power.connected': true });
            m.set({ 'var.d.connected': false, 'plugin.e.asleep': true, 'system.d.connected': false });
            m.set({ 7: 'numeric key' });
            m.clear(['device.e.power', 'var.v']);
            m.clear([]);
            m.frame({ type: 'state.delete' });
            m.frame({ type: 'state.update' });
            // A binding that throws is logged and the rest still draw.
            const quiet = console.error;
            console.error = () => {};
            m.app.evaluateText = () => { throw new Error('broken'); };
            try {
                m.set({ 'var.v': 'thrown', 'var.mode': 'z', 'device.e.v': 'too' });
            } finally {
                delete m.app.evaluateText;
                console.error = quiet;
            }
            m.set({ 'var.v': 'after' });
        });

        // A binding the change filter cannot read is logged and passed over;
        // every binding after it, the action marks and the overrides still
        // draw. A visible_when with no conditions reads no key, so no change
        // reaches it.
        run('malformed_binding', {
            elements: [
                { id: 'l_bad', type: 'list', items: [], bindings: { show: { items: { key_pattern: 5 } } } },
                { id: 'v_empty', type: 'button', label: 'Empty', bindings: { show: { visible_when: { all: [] } } } },
                { id: 't_after', type: 'label', text: '', bindings: { show: { value: { key: 'var.after' } } } },
                { id: 'a_after', type: 'button', label: 'A', action_devices: ['d'] },
            ],
            state: { 'device.d.connected': true, 'device.d.presence': 'online', 'var.after': 1 },
        }, (m) => {
            const quiet = console.error;
            console.error = () => {};
            try {
                m.set({ 'var.after': 2 });
                m.set({ 'device.d.connected': false, 'device.d.presence': 'offline', 'ui.a_after.bg_color': '#123456' });
                m.set({ 'var.other': 1 });
            } finally {
                console.error = quiet;
            }
        });

        // The rules underneath, asked directly.
        withFakeTime(() => {
            const app = mkApp();
            const keys = {};
            for (const key of [
                'device.amp.gain', 'device.amp.input.1.mute', 'device.amp.input.1.online', 'device.amp.input.1.label',
                'device.amp.input.1.offline_reason', 'device.amp.input.1', 'device.amp.a.b.c.d', 'device.amp',
                'device.', 'device..gain', 'device.amp.connected', 'device.amp.web_ui_url', 'device.amp.asleep',
                'devices.amp.gain', 'var.volume', 'plugin.x.y', '', 'device.amp.gain.', 'device.amp.*.name',
            ]) keys[key] = deviceOfKey(app, key);
            for (const odd of [null, undefined, 7, ['device.a.b'], { k: 1 }]) keys[`odd:${JSON.stringify(odd)}`] = deviceOfKey(app, odd);
            const bindings = {};
            const shapes = {
                key: { key: 'device.a.v' },
                keys: { _keys: ['device.a.v', 'var.x', 'device.b.input.1.mute'] },
                patterns: { _patterns: ['device.c.route_1', 'device.a.route_2'] },
                pattern: { key_pattern: 'device.d.src.*.name' },
                all: { key: 'device.a.v', _keys: ['device.b.v'], _patterns: ['device.c.v'], key_pattern: 'device.d.*' },
                platform_only: { key: 'device.a.connected' },
                vars: { key: 'var.a', key_pattern: 'var.*' },
                none: {},
                keys_not_array: { _keys: 'device.a.v', _patterns: 'device.b.v' },
            };
            for (const [name, binding] of Object.entries(shapes)) {
                const b = { binding };
                const first = devicesOfBinding(app, b);
                binding.key = 'device.z.v';
                bindings[name] = { first, cached: devicesOfBinding(app, b), same: first === devicesOfBinding(app, b) };
            }
            bindings.no_binding = devicesOfBinding(app, {});
            // A reading of two devices is spoiled while either is down.
            const twoDevices = { elementDef: { id: 'two' }, binding: { key: 'device.a.v', key_pattern: 'device.b.*' } };
            app.state = { 'device.a.connected': true, 'device.a.presence': 'online', 'device.b.connected': false, 'device.b.presence': 'offline' };
            bindings.two_devices = [app.availability.readingOffline(twoDevices)];
            app.state = { 'device.a.connected': false, 'device.a.presence': 'offline', 'device.b.connected': true, 'device.b.presence': 'online' };
            bindings.two_devices.push(app.availability.readingOffline(twoDevices));
            app.state = { 'device.a.connected': true, 'device.a.presence': 'online', 'device.b.connected': true, 'device.b.presence': 'online' };
            bindings.two_devices.push(app.availability.readingOffline(twoDevices));
            // The mark goes on the element the map knows, else the node the
            // binding draws into, else nowhere.
            const marks = [];
            const host = document.createElement('div');
            const a = { elementDef: { id: 'ghost' }, element: host, binding: { key: 'device.a.v' } };
            const b = { elementDef: { id: 'ghost' }, element: host, binding: { key: 'device.b.v' } };
            markReading(app, a, true); marks.push(host.className);
            markReading(app, b, true); marks.push(host.className);
            markReading(app, a, false); marks.push(host.className);
            markReading(app, b, false); marks.push(host.className);
            markReading(app, { ...a, element: null }, true);
            markReading(app, { ...a, element: {} }, true);
            marks.push('no host: no throw');
            got.direct = [{ keys, bindings, marks }];
        });

        comparePins('availability', got, AVAILABILITY_PINS.availability);
    },
});

// --- Macro run and failure band pins -----------------------------------------
//
// Which macro runs are this panel's: a press claims every macro its control can
// run, a run is counted from its start to its end, a step that fails inside a
// claimed run says so once, a claim nobody ever answers ages out. What a run
// shows: busy on the buttons whose press runs it, its step on a progress label.
// The failure band: one message, replaced, kept off the control just pressed,
// gone after five seconds or a tap or a page change, and the refused control
// put back. Each case draws a page and records, step by step, what changed on
// every control's nodes (`c`), on the band (`band`) and what the panel sent
// (`s`), in panel_macro_run_pins.json, recorded from the code before it moved.

const MACRO_RUN_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_macro_run_pins.json'), 'utf8'));

/** The band, as a node snapshot, or that there is none. */
function bandSnapshot() {
    const band = document.getElementById('panel-failure-message');
    return band ? nodeSnapshot(band) : { none: '1' };
}

/**
 * A page of `elements` drawn live (or on the design canvas with `edit`), on
 * the harness's clock, with `settings` on the definition and a socket that
 * records what is sent. `look()` notes what changed on each control, on the
 * band, and the frames sent since; `frame`, `press`, `run`, `send`, `advance`
 * and `at` drive it.
 */
function macroMount({ elements, state, settings, edit, pages }, advance) {
    clearFailureBand();
    const app = mkApp();
    app.editMode = !!edit;
    const sent = [];
    app.ws = { readyState: 1, send: (text) => sent.push(JSON.parse(text)) };
    const placements = {};
    elements.forEach((e, i) => { placements[e.id] = { x: 1 + (i % 4) * 24, y: 1 + Math.floor(i / 4) * 24, w: 22, h: 22 }; });
    const proj = project({ elements, placements });
    proj.ui.settings = settings || {};
    if (pages) proj.ui.pages.push(...pages);
    app.state = { ...(state || {}) };
    renderProject(app, proj);
    // The wait the server serves a panel on ui.definition (the macro engine's
    // queued-start ceiling), so a claim ages out as on a served panel.
    app.macroRuns.takeServed({ macro_queue_max_wait_seconds: 300 });
    const ids = elements.map((e) => e.id);
    const m = { app, seen: {}, band: bandSnapshot(), steps: [] };
    m.look = (extra) => {
        const step = {};
        const changed = {};
        for (const id of ids) {
            const node = app.root.querySelector(`[data-element-id="${window.CSS.escape(id)}"]`);
            const now = node ? nodeSnapshot(node) : { gone: '1' };
            const was = m.seen[id] || {};
            const diff = {};
            for (const k of new Set([...Object.keys(was), ...Object.keys(now)])) {
                if (was[k] !== now[k]) diff[k] = now[k] ?? null;
            }
            m.seen[id] = now;
            if (Object.keys(diff).length) changed[id] = diff;
        }
        if (Object.keys(changed).length) step.c = changed;
        const band = bandSnapshot();
        if (JSON.stringify(band) !== JSON.stringify(m.band)) step.band = band;
        m.band = band;
        if (sent.length) step.s = sent.splice(0).map((f) => JSON.stringify(f));
        if (extra) Object.assign(step, extra);
        m.steps.push(step);
    };
    m.frame = (msg) => { app.handleMessage(msg); m.look(); };
    m.send = (msg) => { app.send(msg); m.look(); };
    m.press = (id, interaction = 'press') => m.send({ type: `ui.${interaction}`, element_id: id });
    m.run = (macroId) => m.send({ type: 'macro.execute', macro_id: macroId });
    m.advance = (ms) => { advance(ms); m.look(); };
    /** Put a control's box `top` px down an 800 px screen (`null`: no box at all). */
    m.at = (id, top) => {
        const node = app.elementMap[id].el;
        node.getBoundingClientRect = () => (top == null
            ? { top: 0, height: 0, width: 0 }
            : { top, height: 40, width: 100 });
    };
    m.look();
    return m;
}

function macroCase(got, name, opts, script) {
    withFakeTime((advance) => {
        let m;
        try {
            m = macroMount(opts, advance);
            script(m);
        } catch (e) {
            (m ? m.steps : (got[name] = [])).push({ threw: String(e && e.message) });
        }
        if (m) got[name] = m.steps;
        clearFailureBand();
    });
}

/** A button whose press runs `macro` (as a list, or `single` as one action). */
const macroButton = (id, macro, extra) => Object.assign({
    id, type: 'button', label: id, bindings: { do: { press: [{ action: 'macro', macro }] } },
}, extra || {});
/** A label showing a macro's progress. */
const progressLabel = (id, macro, idle) => ({
    id, type: 'label', text: '', bindings: { show: { value: { source: 'macro_progress', macro, ...(idle === undefined ? {} : { idle_text: idle }) } } },
});

Object.assign(tests, {
    macro_runs_and_failures_as_today() {
        const got = {};
        const run = (name, opts, script) => macroCase(got, name, opts, script);

        // A run's busy state and its progress line, one run and two at once.
        run('progress_and_busy', {
            elements: [
                macroButton('b_list', 'm1'),
                { id: 'b_single', type: 'button', label: 'S', bindings: { do: { press: { action: 'macro', macro: 'm1' } } } },
                macroButton('b_other', 'm2'),
                { id: 'b_hold', type: 'button', label: 'H', bindings: { do: { hold: [{ action: 'macro', macro: 'm1' }] } } },
                { id: 'b_mixed', type: 'button', label: 'X', bindings: { do: { press: [{ action: 'device.command', device: 'd', command: 'c' }, { action: 'macro', macro: 'm1' }] } } },
                macroButton('b_num', '7'),
                { id: 'b_not_macro', type: 'button', label: 'N', bindings: { do: { press: [{ action: 'device.command', device: 'd', command: 'c', macro: 'm1' }] } } },
                macroButton('b_ctor', 'constructor'),
                progressLabel('p_m1', 'm1', 'Ready'),
                progressLabel('p_m2', 'm2'),
                progressLabel('p_num', '7', 'Idle 7'),
            ],
        }, (m) => {
            m.frame({ type: 'macro.started', macro_id: 'm1', total_steps: 3 });
            m.frame({ type: 'macro.progress', macro_id: 'm1', description: 'Warming up', step_index: 0, total_steps: 3 });
            m.frame({ type: 'macro.progress', macro_id: 'm1', status: 'waiting' });
            m.frame({ type: 'macro.progress', macro_id: 'm1', description: '', step_index: 1 });
            m.frame({ type: 'macro.progress', macro_id: 'm1', step_index: 2, total_steps: 4 });
            m.frame({ type: 'macro.progress', macro_id: 'm1', step_index: '3', total_steps: '9', description: null });
            m.frame({ type: 'macro.started', macro_id: 'm1', total_steps: 5 });
            m.frame({ type: 'macro.completed', macro_id: 'm1' });
            m.frame({ type: 'macro.progress', macro_id: 'm1', description: 'Second run' });
            m.frame({ type: 'macro.error', macro_id: 'm1' });
            m.frame({ type: 'macro.progress', macro_id: 'm1', description: 'After the end' });
            m.frame({ type: 'macro.started', macro_id: 'm2' });
            m.frame({ type: 'macro.progress', macro_id: 'm2', step_index: 0 });
            m.frame({ type: 'macro.progress', macro_id: 'm2', total_steps: 0, description: 'Named' });
            m.frame({ type: 'macro.cancelled', macro_id: 'm2' });
            m.frame({ type: 'macro.cancelled', macro_id: 'm2' });
            m.frame({ type: 'macro.started', macro_id: 7, total_steps: 2 });
            m.frame({ type: 'macro.completed', macro_id: '7' });
            m.frame({ type: 'macro.started', macro_id: 'constructor' });
            m.frame({ type: 'macro.completed', macro_id: 'constructor' });
            m.frame({ type: 'macro.started', macro_id: '__proto__', total_steps: 1 });
            m.frame({ type: 'macro.completed', macro_id: '__proto__' });
        });

        // Claims: what a press claims, once per run, aged out, re-armed.
        const claimer = {
            id: 'c_btn', type: 'button', label: 'Claim',
            bindings: {
                do: {
                    press: [{ action: 'macro', macro: 'm1' }],
                    hold: { action: 'macro', macro: 'm2' },
                    release: [{ action: 'device.command', device: 'd', command: 'x', off_action: { action: 'macro', macro: 'm3' } }],
                    change: { value_map: { a: [{ action: 'macro', macro: 4 }], b: { action: 'macro', macro: '' } } },
                },
                show: { value: { source: 'macro_progress', macro: 'm5' } },
            },
            matrix_config: { destinations: [{ route_action: [{ action: 'macro', macro: 'm6' }] }] },
        };
        const claimLabel = { id: 'c_val', type: 'label', text: '', bindings: { show: { value: { key: 'var.v' } } } };
        run('claims', { elements: [claimer, claimLabel, macroButton('c_other', 'm7')], state: { 'var.v': 'ten' } }, (m) => {
            m.frame({ type: 'macro.step_error', macro_id: 'm1', message: 'Nobody pressed this' });
            m.press('c_btn');
            m.frame({ type: 'macro.step_error', macro_id: 'm1', message: 'Projector unreachable' });
            m.frame({ type: 'macro.step_error', macro_id: 'm1', message: 'Second step' });
            m.frame({ type: 'macro.started', macro_id: 'm1' });
            m.frame({ type: 'macro.step_error', macro_id: 'm1', message: 'Still reported' });
            m.frame({ type: 'macro.completed', macro_id: 'm1' });
            m.frame({ type: 'macro.step_error', macro_id: 'm1', message: 'Claim gone' });
            // None of these runs from a press of it (a hold list on a tap, an
            // Off action on a release, a map with no value_map action, a route
            // on a control that is no matrix), so none is claimed or said.
            for (const id of ['m2', 'm3', '4', 'm6']) m.frame({ type: 'macro.step_error', macro_id: id, message: `From ${id}` });
            m.frame({ type: 'macro.step_error', macro_id: 'm5', message: 'Only watched' });
            m.frame({ type: 'macro.step_error', macro_id: '', message: 'Empty id' });
            m.advance(6000);
            m.press('c_btn', 'hold');
            m.frame({ type: 'macro.step_error', macro_id: 'm9', call_chain: ['m8', 'm2'], message: 'Inside m2' });
            m.press('c_btn');
            m.frame({ type: 'macro.step_error', macro_id: 'm1', call_chain: [], error: 'Chain empty, error only' });
            m.press('c_other');
            m.frame({ type: 'macro.step_error', macro_id: 'm7', call_chain: 'm7', message: '' });
            m.frame({ type: 'macro.step_error', macro_id: 'm7', message: 'Again' });
            // A chain through two claims: said once, and both count as said.
            m.press('c_btn');
            m.frame({ type: 'macro.step_error', macro_id: 'm2', call_chain: ['m1', 'm2'], message: 'Both claimed' });
            m.frame({ type: 'macro.step_error', macro_id: 'm2', message: 'm2 alone' });
            // One said already, one fresh: nothing more.
            m.press('c_other');
            m.frame({ type: 'macro.step_error', macro_id: 'm7', call_chain: ['m1', 'm7'], message: 'One said, one fresh' });
            m.frame({ type: 'macro.step_error', macro_id: 'm7', message: 'm7 alone' });
        });

        // Runs counted: a second run's end keeps the first one's claim, an end
        // before any start is somebody else's, and a claim nobody answers ages out.
        run('runs', { elements: [macroButton('r_btn', 'r1'), progressLabel('r_p', 'r1', 'Idle')] }, (m) => {
            m.run('r1');
            m.frame({ type: 'macro.started', macro_id: 'r1', total_steps: 2 });
            m.frame({ type: 'macro.started', macro_id: 'r1', total_steps: 2 });
            m.frame({ type: 'macro.completed', macro_id: 'r1' });
            m.frame({ type: 'macro.step_error', macro_id: 'r1', message: 'First run still ours' });
            m.frame({ type: 'macro.completed', macro_id: 'r1' });
            m.frame({ type: 'macro.step_error', macro_id: 'r1', message: 'Both ended' });
            m.run('r2');
            m.frame({ type: 'macro.completed', macro_id: 'r2' });
            m.frame({ type: 'macro.step_error', macro_id: 'r2', message: 'Waiting for its start' });
            m.run('r3');
            m.advance(5 * 60 * 1000);
            m.frame({ type: 'macro.step_error', macro_id: 'r3', message: 'Right at the limit' });
            m.run('r4');
            m.advance(5 * 60 * 1000 + 1);
            m.frame({ type: 'macro.step_error', macro_id: 'r4', message: 'Too old' });
            m.frame({ type: 'macro.step_error', macro_id: 'r4', message: 'Still too old' });
            m.run('r4');
            m.frame({ type: 'macro.step_error', macro_id: 'r4', message: 'Asked again' });
            m.run(5);
            m.frame({ type: 'macro.step_error', macro_id: 5, message: 'Numeric' });
            m.send({ type: 'macro.execute' });
            m.frame({ type: 'macro.step_error', message: 'No id' });
            m.send({ type: 'macro.execute', macro_id: '' });
            m.frame({ type: 'macro.step_error', macro_id: '', message: 'Empty id' });
            m.send(null);
            m.send({ type: 7, element_id: 'r_btn' });
            m.send({ type: 'ui.press' });
            m.send({ type: 'ui.press', element_id: 'ghost' });
            m.send({ type: 'state.set', element_id: 'r_btn', key: 'var.x', value: 1 });
            m.frame({ type: 'macro.step_error', macro_id: 'r1', message: 'Not from ui.' });
        });

        // The band: which frames draw it, the switch that silences it, one at a
        // time, its timer, a tap, a page change, and where it sits.
        const bandElements = [
            macroButton('top_btn', 'x1'),
            { id: 'v_lbl', type: 'label', text: '', bindings: { show: { value: { key: 'var.v' } } } },
            { id: 'low_btn', type: 'button', label: 'Low' },
            { id: 'go', type: 'page_nav', label: 'Go', target_page: 'second' },
        ];
        const second = { id: 'second', name: 'Second', page_type: 'page', elements: [], layouts: [{ id: 'landscape', orientation: 'landscape', primary: true, placements: {}, hidden: [] }] };
        run('band', { elements: bandElements, state: { 'var.v': 'set' }, pages: [second] }, (m) => {
            m.frame({ type: 'error', source_type: 'ui', message: 'That did not work' });
            m.advance(4999);
            m.advance(1);
            m.frame({ type: 'error', message: 'Rate limit exceeded' });
            m.frame({ type: 'error', source_type: 'command', message: '   ' });
            m.frame({ type: 'error', source_type: 'command', message: null });
            m.frame({ type: 'error', source_type: 'command', message: 'First' });
            m.advance(3000);
            m.frame({ type: 'error', source_type: 'command', message: 'Replaced' });
            m.advance(3000);
            m.advance(2000);
            m.frame({ type: 'command.ack', success: false, error: 'Refused by the device' });
            document.getElementById('panel-failure-message').click();
            m.look();
            m.frame({ type: 'state.set.ack', success: false, error: 'Not allowed' });
            m.frame({ type: 'command.ack', success: true, error: 'ignored' });
            m.frame({ type: 'command.ack', error: 'no success field' });
            m.press('low_btn');
            m.at('low_btn', 700);
            m.frame({ type: 'error', source_type: 'ui', message: 'Low control' });
            m.at('low_btn', 300);
            m.frame({ type: 'error', source_type: 'ui', message: 'High control' });
            m.at('low_btn', 381);
            m.frame({ type: 'error', source_type: 'ui', message: 'Just above the middle' });
            m.at('low_btn', 380);
            m.frame({ type: 'error', source_type: 'ui', message: 'Its middle on the middle' });
            m.at('low_btn', null);
            m.frame({ type: 'error', source_type: 'ui', message: 'No box' });
            m.app.elementMap.low_btn.el.getBoundingClientRect = () => ({ top: 700, height: 0, width: 0 });
            m.frame({ type: 'error', source_type: 'ui', message: 'No size, low' });
            m.at('low_btn', 700);
            m.app.renderCurrentPage();
            m.frame({ type: 'error', source_type: 'ui', message: 'Redrawn since' });
            m.app.navigateToPage('second');
            m.look();
            m.app.navigateToPage('main');
            m.look();
            m.app.uiSettings = { show_error_messages: false };
            m.frame({ type: 'error', source_type: 'ui', message: 'Switched off' });
            m.frame({ type: 'command.ack', success: false, error: 'Also off' });
            m.app.uiSettings = { show_error_messages: 0 };
            m.frame({ type: 'error', source_type: 'ui', message: 'Zero is not off' });
            m.app.uiSettings = null;
            m.frame({ type: 'error', source_type: 'ui', message: 'No settings' });
            m.frame({ type: 'error', source_type: 'ui', message: 42 });
        });

        // A refusal puts the control back to what state says, whichever frame
        // carries it and whatever the control was showing.
        run('revert', { elements: bandElements, state: { 'var.v': 'from state' } }, (m) => {
            const lbl = m.app.elementMap.v_lbl.el;
            const scribble = () => { lbl.textContent = 'operator wrote this'; m.look(); };
            scribble();
            m.frame({ type: 'error', source_type: 'ui', message: 'Refused', element_id: 'v_lbl' });
            scribble();
            m.press('v_lbl');
            m.frame({ type: 'error', message: 'Rate limit' });
            scribble();
            m.frame({ type: 'command.ack', success: false, error: 'No' });
            scribble();
            m.frame({ type: 'macro.step_error', macro_id: 'x1', message: 'Not claimed' });
            m.press('top_btn');
            m.app._lastTouchedElementId = 'v_lbl';
            m.frame({ type: 'macro.step_error', macro_id: 'x1', message: 'Claimed, revert falls back' });
            m.frame({ type: 'error', source_type: 'ui', message: 'Other', element_id: 'ghost' });
            m.app._lastTouchedElementId = null;
            scribble();
            m.frame({ type: 'command.ack', success: false, error: 'Nothing touched' });
            // A redraw whose binding throws is logged and leaves the control as it was.
            const quiet = console.error;
            console.error = () => {};
            m.app.evaluateText = () => { throw new Error('broken'); };
            try {
                m.frame({ type: 'error', source_type: 'ui', message: 'Throws', element_id: 'v_lbl' });
            } finally {
                delete m.app.evaluateText;
                console.error = quiet;
            }
            m.frame({ type: 'error', source_type: 'ui', message: 'Draws again', element_id: 'v_lbl' });
        });

        // The design canvas sends nothing, so it claims nothing.
        run('design_canvas', { elements: [macroButton('e_btn', 'e1'), progressLabel('e_p', 'e1', 'Idle')], edit: true }, (m) => {
            m.press('e_btn');
            m.run('e2');
            m.frame({ type: 'macro.step_error', macro_id: 'e1', message: 'Canvas' });
            m.frame({ type: 'macro.started', macro_id: 'e1', total_steps: 2 });
            m.frame({ type: 'macro.progress', macro_id: 'e1', description: 'Step words' });
            m.frame({ type: 'macro.completed', macro_id: 'e1' });
        });

        comparePins('macro_runs', got, MACRO_RUN_PINS.macro_runs);
    },
});

// --- Pages, layouts and the Builder link, driven whole ----------------------
//
// The three pin groups below each drive one panel through what reaches it from
// outside: a server frame, a press, a page change, a message from the
// Programmer, the clock, the glass turning round. After every step the rig
// records what the panel drew (the panel root, and every node it put on the
// document body), where its navigation stands, which page surfaces are new
// since the last step (a redraw replaces them), what it sent, what it posted
// to its parent, what it fetched, which sockets it opened, what it logged and
// what it threw. A case is plain data -- the ui, how the panel was opened,
// and its steps (PANEL_STEPS says what each does) -- and is compared with
// panel_page_pins.json, panel_layout_pins.json and
// panel_builder_link_pins.json, recorded from the code before it moved, the
// way the paint pins are (PAINT_PINS_RECORD).

const PAGE_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_page_pins.json'), 'utf8'));
const LAYOUT_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_layout_pins.json'), 'utf8'));
const BUILDER_LINK_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_builder_link_pins.json'), 'utf8'));

/** The body nodes the harness document starts with. Anything else on the body, a case drew. */
const DOCUMENT_NODES = ['panel-root', 'connection-status', 'offline-overlay', 'loading-state'];

/** A case's data, copied, with the values JSON cannot hold spelled as strings ('=NaN', '=undefined', '=Infinity'). */
function caseData(value) {
    const SPELLED = { '=NaN': NaN, '=undefined': undefined, '=Infinity': Infinity };
    const revive = (v) => {
        if (typeof v === 'string' && Object.prototype.hasOwnProperty.call(SPELLED, v)) return SPELLED[v];
        if (Array.isArray(v)) return v.map(revive);
        if (v && typeof v === 'object') {
            const out = {};
            for (const [k, x] of Object.entries(v)) out[k] = revive(x);
            return out;
        }
        return v;
    };
    return revive(JSON.parse(JSON.stringify(value)));
}

/** Let every promise and fetch the panel started run to its end. */
async function settleTasks() {
    for (let i = 0; i < 4; i++) await new Promise((r) => setImmediate(r));
}

/** A value a log line names, as text. */
function loggedText(a) {
    if (typeof a === 'string') return a;
    if (a instanceof Error || (a && typeof a.message === 'string' && typeof a.name === 'string')) return `${a.name}: ${a.message}`;
    try { return JSON.stringify(a); } catch (_) { return String(a); }
}

/** What each step of a case does, handed the rig and the step's arguments. */
const PANEL_STEPS = {
    // A frame from the server.
    msg: (m, frame) => m.app.handleMessage(frame),
    // A state change from the server, drawn when the panel next draws a batch.
    state: (m, changes) => m.app.handleMessage({ type: 'state.update', changes }),
    // A page change, the way a ui.navigate, a frame or the idle timer asks for one.
    nav: (m, pageId) => m.app.navigateToPage(pageId),
    // Several, one after another, recorded as one step.
    navs: (m, ids) => { for (const id of ids) m.app.navigateToPage(id); },
    dismiss: (m) => m.app.dismissOverlay(),
    dismissAll: (m) => m.app.dismissAllOverlays(),
    render: (m) => m.app.renderCurrentPage(),
    // A click on the first node the selector finds anywhere in the document.
    click: (m, selector) => {
        const node = document.querySelector(selector);
        if (!node) throw new Error(`nothing at ${selector}`);
        node.click();
    },
    // A person picks `value` in the first <select> the selector finds.
    pick: (m, selector, value) => {
        const node = document.querySelector(selector);
        if (!node) throw new Error(`nothing at ${selector}`);
        node.value = value;
        node.dispatchEvent(new window.Event('change', { bubbles: true }));
    },
    // A person types `text` into the first text field the selector finds.
    typeText: (m, selector, text) => {
        const node = document.querySelector(selector);
        if (!node) throw new Error(`nothing at ${selector}`);
        node.value = text;
        node.dispatchEvent(new window.Event('input', { bubbles: true }));
    },
    // A mouse event of `type` at (x, y), on the first node the selector finds
    // or on the document itself ('document'). jsdom lays nothing out, so a
    // node is given a 200 by 100 box at (10, 20) first.
    mouse: (m, target, type, x, y) => {
        const node = target === 'document' ? document : document.querySelector(target);
        if (!node) throw new Error(`nothing at ${target}`);
        if (node !== document) {
            node.getBoundingClientRect = () => ({ left: 10, top: 20, width: 200, height: 100, right: 210, bottom: 120 });
        }
        node.dispatchEvent(new window.MouseEvent(type, { clientX: x, clientY: y, bubbles: true, cancelable: true }));
    },
    // An event of `type` at the first node the selector finds: a picture
    // that loaded or could not be, which jsdom never fires by itself.
    event: (m, selector, type) => {
        const node = document.querySelector(selector);
        if (!node) throw new Error(`nothing at ${selector}`);
        node.dispatchEvent(new window.Event(type));
    },
    // Hold on to the first node the selector finds, for an event that comes
    // to it once it is off the page (`keptEvent`): a picture still loading
    // when the control stopped showing it.
    keep: (m, selector) => {
        m.kept = document.querySelector(selector);
        if (!m.kept) throw new Error(`nothing at ${selector}`);
    },
    keptEvent: (m, type) => m.kept.dispatchEvent(new window.Event(type)),
    // The CSS transition a dismissed overlay runs comes to its end (jsdom runs none).
    transitionend: () => {
        for (const o of document.querySelectorAll('.panel-overlay.dismissing')) {
            o.dispatchEvent(new window.Event('transitionend'));
        }
    },
    wait: (m, ms) => m.advance(ms),
    // The browser paints: the animation frames the panel asked for run.
    raf: (m) => m.flushFrames(),
    // Somebody used the panel.
    activity: (m) => m.app.resetIdleTimer(),
    connection: (m, up) => m.app.setConnectionStatus(up),
    // The socket drops, the way a network blink drops it (no refusal).
    drop: (m) => m.app._socketClosed({ code: 1006 }),
    // The glass changes size and fires `events`, in order, at the window.
    viewport: (m, w, h, events) => {
        setViewport(w, h);
        for (const type of events || []) m.fire(type);
    },
    // The size the document's own box reports, which the panel reads when the
    // window reports none (jsdom's is always 0).
    client: (m, w, h) => {
        for (const [k, v] of [['clientWidth', w], ['clientHeight', h]]) {
            Object.defineProperty(document.documentElement, k, { value: v, configurable: true });
        }
    },
    // A message from the Programmer (`from`: its source and origin).
    builder: (m, data, from) => m.fromParent(data, from),
    // The same message object delivered again.
    again: (m) => m.fromParent(m.lastData, m.lastFrom),
    vmin: (m, value) => layout().applyVminOverride(value),
    post: (m, msg) => m.app._postToParent(msg),
    start: (m) => { m.started = m.app.start(); },
    settle: async (m) => { await m.started; await settleTasks(); },
    // Something the panel holds is changed under it, the way a test sets it.
    set: (m, field, value) => { m.app[field] = value; },
    // The definition the panel holds is edited in place (`at` a dotted path).
    edit: (m, at, value) => {
        const keys = at.split('.');
        let o = m.app.uiDef;
        for (const k of keys.slice(0, -1)) o = o[k];
        o[keys[keys.length - 1]] = value;
    },
    // An assertion on what the panel holds now, by name (PANEL_CHECKS); one
    // that fails is the step's `threw`.
    check: (m, name, ...args) => PANEL_CHECKS[name](m, ...args),
};

/**
 * Drive one case and return its steps. A clean document first (no node an
 * earlier scenario left on the body, the root empty, the harness's own nodes
 * as the document made them, nothing inline on <html> but the root font
 * size), on the harness's clock, with the panel's window listeners for
 * Programmer messages and the glass held here instead of on the window so
 * only this panel hears what a case sends. Everything is put back after.
 */
async function driveCase(spec) {
    const c = caseData(spec);
    const steps = [];
    const doc = document.documentElement;
    const m = {
        steps, sent: [], posted: [], logged: [], fetched: [], frames: [], sockets: [], reads: null,
        listeners: { message: [], resize: [], orientationchange: [] },
        serials: new WeakMap(), nextSerial: 1, seen: {},
        // The window listeners a case that counts them (`windowListeners`)
        // has added and not removed, the sounds a case that plays them
        // (`audio`) started, and the pictures a case that watches them
        // (`images`) fetched with no node to draw them in.
        live: [], audio: [], probes: [],
    };
    const own = {
        htmlStyle: doc.getAttribute('style'),
        nodes: DOCUMENT_NODES.map((id) => {
            const n = document.getElementById(id);
            return n && { n, attrs: [...n.attributes].map((a) => [a.name, a.value]), text: id === 'panel-root' ? null : n.textContent };
        }).filter(Boolean),
        parent: Object.getOwnPropertyDescriptor(window, 'parent'),
        postMessage: Object.getOwnPropertyDescriptor(window, 'postMessage'),
        href: window.location.href,
        add: window.addEventListener,
        remove: window.removeEventListener,
        raf: window.requestAnimationFrame,
        fetch: window.fetch,
        WebSocket: window.WebSocket,
        Audio: window.Audio,
        Image: window.Image,
        console: { log: window.console.log, warn: window.console.warn, error: window.console.error },
        sheet: null,
    };
    const scrub = () => {
        for (const n of [...document.body.children]) if (!DOCUMENT_NODES.includes(n.id)) n.remove();
    };
    scrub();
    for (const id of DOCUMENT_NODES) {
        let n = document.getElementById(id);
        if (!n) { n = document.createElement('div'); n.id = id; }
        for (const a of [...n.attributes]) if (a.name !== 'id') n.removeAttribute(a.name);
        n.textContent = '';
        document.body.appendChild(n);
    }
    doc.removeAttribute('style');
    if (c.rootFont !== '') doc.style.fontSize = c.rootFont || '14px';
    if (c.css) {
        own.sheet = document.createElement('style');
        own.sheet.textContent = c.css;
        document.head.appendChild(own.sheet);
    }
    setViewport(...(c.viewport || [1280, 800]));
    if (c.url) window.history.replaceState({}, '', c.url);

    // The parent the panel posts to: the Programmer's window when framed,
    // otherwise the panel's own window, which is its own parent.
    const record = (self) => (msg, target) => {
        if (c.parentThrows) throw new Error('postMessage refused');
        const entry = target === window.location.origin ? msg : { msg, target };
        m.posted.push(self ? { self: entry } : entry);
    };
    if (c.framed) Object.defineProperty(window, 'parent', { value: { postMessage: record(false) }, configurable: true });
    else window.postMessage = record(true);
    window.addEventListener = function (type, fn, opts) {
        if (this === window && m.listeners[type]) { m.listeners[type].push(fn); return undefined; }
        if (this === window && c.windowListeners) m.live.push([type, fn]);
        return own.add.call(this, type, fn, opts);
    };
    window.removeEventListener = function (type, fn, opts) {
        if (this === window && m.listeners[type]) {
            const at = m.listeners[type].indexOf(fn);
            if (at >= 0) m.listeners[type].splice(at, 1);
            return undefined;
        }
        if (this === window && c.windowListeners) {
            const at = m.live.findIndex(([t, f]) => t === type && f === fn);
            if (at >= 0) m.live.splice(at, 1);
        }
        return own.remove.call(this, type, fn, opts);
    };
    if (c.audio) {
        window.Audio = class {
            constructor(url) { this.n = m.audio.length; m.audio.push(`new ${url}`); }
            set volume(v) { m.audio.push(`volume ${v}`); }
            set currentTime(t) { m.audio.push(`time ${t}`); }
            play() { m.audio.push('play'); return Promise.resolve(); }
            pause() { m.audio.push('pause'); }
            addEventListener(type) { m.audio.push(`listen ${type}`); }
        };
    }
    if (c.images) {
        // jsdom fetches no picture, so a probe is only seen by what it was
        // given: its src is read when the step ends.
        window.Image = function (...args) {
            const img = new own.Image(...args);
            m.probes.push(img);
            return img;
        };
        // A browser writes a picture's `loading` onto its attribute; jsdom
        // keeps it as a plain property nothing records.
        Object.defineProperty(window.HTMLImageElement.prototype, 'loading', {
            configurable: true,
            get() { return this.getAttribute('loading') || 'eager'; },
            set(v) { this.setAttribute('loading', v); },
        });
    }
    // `perfClock`: performance.now reads the case's clock, so a fader's send
    // rate counts the case's waits and not however long the run took.
    if (c.perfClock) window.performance.now = () => window.Date.now();
    if (c.raf === 'queued') window.requestAnimationFrame = (cb) => { m.frames.push(cb); return m.frames.length; };
    m.flushFrames = () => { for (const cb of m.frames.splice(0)) cb(0); };
    window.WebSocket = class extends own.WebSocket {
        constructor(url, protocols) { super(url, protocols); m.sockets.push(protocols ? [url, protocols] : [url]); }
    };
    if (c.fetch) {
        window.fetch = async (input) => {
            const url = typeof input === 'string' ? input : String((input && input.url) || input);
            m.fetched.push(url);
            const route = Object.keys(c.fetch).find((k) => url.includes(k));
            const answer = route ? c.fetch[route] : { ok: false };
            if (answer === 'reject') throw new Error('network down');
            return { ok: !!answer.ok, status: answer.ok ? 200 : 404, json: async () => answer.body };
        };
    }
    for (const level of ['log', 'warn', 'error']) {
        window.console[level] = (...args) => m.logged.push(`${level} ${args.map(loggedText).join(' ')}`);
    }
    m.fire = (type) => { for (const fn of m.listeners[type].slice()) fn.call(window, new window.Event(type)); };
    m.fromParent = (data, from = {}) => {
        // The listener the panel installed for the Programmer: the first
        // message listener it added (a frame's bridge comes later).
        const listener = m.listeners.message[0];
        if (!listener) throw new Error('no listener for the Programmer');
        const sources = { parent: () => window.parent, self: () => window, none: () => null, other: () => ({ postMessage() {} }) };
        const source = sources[from.source || 'parent']();
        const origin = Object.prototype.hasOwnProperty.call(from, 'origin') ? from.origin : window.location.origin;
        const reads = [];
        const ev = new window.Event('message');
        Object.defineProperties(ev, {
            source: { get: () => { reads.push('source'); return source; } },
            origin: { get: () => { reads.push('origin'); return origin; } },
            data: { get: () => { reads.push('data'); return data; } },
        });
        m.reads = reads;
        m.lastData = data;
        m.lastFrom = from;
        listener.call(window, ev);
    };

    const serial = (n) => {
        if (!m.serials.has(n)) m.serials.set(n, m.nextSerial++);
        return m.serials.get(n);
    };
    const changed = (key, value, step, as) => {
        // Copied as it stands now: the panel goes on changing what it holds.
        const text = typeof value === 'string' ? value : JSON.stringify(value);
        if (text !== m.seen[key]) { m.seen[key] = text; step[as || key] = typeof value === 'string' ? value : JSON.parse(text); }
    };
    const look = (op, threw) => {
        const app = m.app;
        const step = { op };
        changed('h', document.getElementById('panel-root').outerHTML, step);
        changed('o', [...document.body.children].filter((n) => !DOCUMENT_NODES.includes(n.id)).map((n) => n.outerHTML), step);
        changed('d', DOCUMENT_NODES.slice(1).map((id) => {
            const n = document.getElementById(id);
            return n ? n.outerHTML : `${id} gone`;
        }), step);
        step.f = [...document.querySelectorAll('.panel-page')].map(serial).join(',');
        step.n = `${app.currentPage}|${app.overlayStack.join(',')}|${app.pageHistory.join(',')}`;
        changed('b', app._surfaces.everyBinding().map((b) => `${b.elementDef?.id ?? '-'}:${b.type}`).join(' '), step);
        changed('v', doc.getAttribute('style') || '', step);
        changed('x', {
            edit: app.editMode, embedded: app.embedded, ui: app.uiDef ? (app.uiDef.tag ?? 'untagged') : null,
            state: app.state, ready: app.snapshotReceived, grid: app._editShowGrid ?? null, files: app._uiFilesVersion ?? null,
            drawn: app._drawnOrientation,
            listening: Object.entries(m.listeners).map(([t, l]) => `${t}:${l.length}`).join(' '),
        }, step);
        if (c.windowListeners) changed('wl', m.live.map(([t]) => t).join(' '), step);
        if (c.recordDefs) changed('def', (app.uiDef?.pages || []).map((p) => p.elements), step);
        // The element map, and which of its nodes are no longer on the document.
        if (c.elementMap) {
            changed('em', app._surfaces.everyControl()
                .map(([id, entry]) => (entry && entry.el && entry.el.isConnected ? id : `${id} (detached)`)).join(' '), step);
        }
        if (m.audio.length) step.au = m.audio.splice(0);
        if (m.probes.length) step.im = m.probes.splice(0).map((img) => img.getAttribute('src'));
        if (m.sent.length) step.s = m.sent.splice(0);
        if (m.posted.length) step.p = m.posted.splice(0);
        if (m.fetched.length) step.u = m.fetched.splice(0);
        if (m.sockets.length) step.ws = m.sockets.splice(0);
        if (m.logged.length) step.w = m.logged.splice(0);
        if (m.reads) { step.r = m.reads; m.reads = null; }
        if (threw !== undefined) step.threw = threw;
        steps.push(step);
    };

    try {
        await withFakeTime(async (advance) => {
            m.advance = advance;
            let threw;
            try {
                m.app = mkApp();
                if ('edit' in c) m.app.editMode = c.edit;
                if ('embedded' in c) m.app.embedded = c.embedded;
                // `realSend`: the panel's own send, onto a socket that is open
                // and records what went out.
                if (c.realSend) m.app.ws = { readyState: 1, send: (raw) => m.sent.push(JSON.parse(raw)) };
                else m.app.send = (frame) => m.sent.push(frame);
                if (c.state) m.app.state = { ...c.state };
                if (c.listen) m.app._setupEditModeListener();
                if (c.ui) {
                    m.app.uiDef = c.ui;
                    m.app.uiSettings = c.ui.settings || {};
                    if ('page' in c) m.app.currentPage = c.page;
                    else if (!m.app.currentPage) m.app.currentPage = (Array.isArray(c.ui.pages) && c.ui.pages[0]?.id) || '';
                    m.app.snapshotReceived = c.snapshot !== false;
                    if (c.draw !== false) m.app.renderCurrentPage();
                }
            } catch (e) {
                threw = String(e && e.message);
            }
            if (!m.app) { steps.push({ op: 'mount', threw }); return; }
            look('mount', threw);
            for (const [op, ...args] of c.steps || []) {
                // A step runs synchronously unless it is waiting on something
                // itself, so a promise the panel started settles only when a
                // case says so (`settle`), never between two steps by chance.
                let failed;
                try {
                    const out = PANEL_STEPS[op](m, ...args);
                    if (out && typeof out.then === 'function') await out;
                } catch (e) { failed = String(e && e.message); }
                look(op, failed);
            }
            // Whatever the case left in flight finishes here, unrecorded, so
            // it cannot reach into the next case.
            await settleTasks();
        });
    } finally {
        for (const [type, fn] of m.live) own.remove.call(window, type, fn);
        window.Audio = own.Audio;
        window.Image = own.Image;
        if (c.images) delete window.HTMLImageElement.prototype.loading;
        window.addEventListener = own.add;
        window.removeEventListener = own.remove;
        window.requestAnimationFrame = own.raf;
        window.fetch = own.fetch;
        window.WebSocket = own.WebSocket;
        Object.assign(window.console, own.console);
        if (own.parent) Object.defineProperty(window, 'parent', own.parent);
        else delete window.parent;
        if (own.postMessage) Object.defineProperty(window, 'postMessage', own.postMessage);
        else delete window.postMessage;
        window.history.replaceState({}, '', own.href);
        setViewport(1280, 800);
        delete document.documentElement.clientWidth;
        delete document.documentElement.clientHeight;
        if (c.perfClock) delete window.performance.now;
        if (own.sheet) own.sheet.remove();
        scrub();
        document.getElementById('panel-root').textContent = '';
        for (const { n, attrs, text } of own.nodes) {
            for (const a of [...n.attributes]) n.removeAttribute(a.name);
            for (const [k, v] of attrs) n.setAttribute(k, v);
            if (text !== null) n.textContent = text;
            document.body.appendChild(n);
        }
        if (own.htmlStyle === null) doc.removeAttribute('style');
        else doc.setAttribute('style', own.htmlStyle);
    }
    return steps;
}

/** Every case of a group driven in order, into `got` by name. */
async function driveCases(got, cases) {
    for (const [name, spec] of Object.entries(cases)) {
        try { got[name] = await driveCase(spec); } catch (e) { got[name] = [{ threw: `rig: ${e && e.message}` }]; }
    }
    return got;
}

// --- Builders for the cases' definitions -------------------------------------

/** A page with one primary landscape arrangement placing `elements` at `placements`. */
function pinPage(id, extra = {}) {
    const { placements, hidden, ...rest } = extra;
    return {
        id, name: id, elements: [],
        layouts: [{ id: 'landscape', orientation: 'landscape', primary: true, placements: placements || {}, hidden: hidden || [] }],
        ...rest,
    };
}
const pinLabel = (id, extra) => ({ id, type: 'label', text: id, ...extra });
const pinNav = (id, target, extra) => ({ id, type: 'page_nav', label: id, target_page: target, ...extra });
const pinUi = (tag, pages, extra) => ({ tag, settings: {}, master_elements: [], pages, ...extra });
/** A box of percentages that differs from every other `n`. */
const box = (n) => ({ x: n, y: n + 1, w: 10 + n, h: 20 + n });

// --- The page rules: which page draws, what goes over it, and back ----------

/** Page Navs on every page, one per kind of target, lit or not by what is showing. */
const NAV_MASTERS = [
    pinNav('mn_home', 'home', { pages: '*', highlight_current: true, placements: { landscape: { x: 0, y: 90, w: 10, h: 10 } } }),
    pinNav('mn_main', 'main', { pages: '*', highlight_current: true, placements: { landscape: { x: 10, y: 90, w: 10, h: 10 } } }),
    pinNav('mn_dlg', 'dlg', { pages: '*', highlight_current: true, placements: { landscape: { x: 20, y: 90, w: 10, h: 10 } } }),
    pinNav('mn_side', 'side', { pages: '*', highlight_current: true, placements: { landscape: { x: 30, y: 90, w: 10, h: 10 } } }),
    pinNav('mn_back', '$back', { pages: '*', highlight_current: true, placements: { landscape: { x: 40, y: 90, w: 10, h: 10 } } }),
    pinNav('mn_plain', 'main', { pages: '*', placements: { landscape: { x: 50, y: 90, w: 10, h: 10 } } }),
];

/** A building's worth of pages: two regular, an overlay, a sidebar and a run of plain pages. */
const NAV_PAGES = () => [
    pinPage('home', { elements: [pinLabel('h1')], placements: { h1: { x: 5, y: 5, w: 20, h: 10 } } }),
    pinPage('main', { page_type: 'page', elements: [pinLabel('m1', { bindings: { show: { value: { key: 'var.x' } } } })],
        placements: { m1: { x: 5, y: 5, w: 20, h: 10 } } }),
    pinPage('dlg', { page_type: 'overlay', elements: [pinLabel('d1', { bindings: { show: { value: { key: 'var.x' } } } })],
        placements: { d1: { x: 10, y: 10, w: 80, h: 30 } } }),
    pinPage('side', { page_type: 'sidebar', elements: [pinLabel('s1')] }),
    pinPage('p2', { elements: [pinLabel('p2l')] }),
    pinPage('p3', { elements: [pinLabel('p3l')] }),
    pinPage('p4', { elements: [pinLabel('p4l')] }),
];
const NAV_UI = pinUi('nav', NAV_PAGES(), { master_elements: NAV_MASTERS });

/** One overlay page `o` over a plain page `home`, opened. */
function overlayBoxCase(overlayPage, extra = {}) {
    const { steps, ...rest } = extra;
    return {
        ui: pinUi('box', [pinPage('home', { elements: [pinLabel('h1')] }), { id: 'o', name: 'o', elements: [pinLabel('o1')], layouts: [], ...overlayPage }]),
        steps: [['nav', 'o'], ...(steps || [])],
        ...rest,
    };
}

/** The pages a Preview is shown, by the Programmer naming them. */
const PREVIEW_PAGES = () => [
    pinPage('home', { elements: [pinLabel('h1')] }),
    pinPage('main', { page_type: 'page', elements: [pinLabel('m1')] }),
    pinPage('dlg', { page_type: 'overlay', elements: [pinLabel('d1'), pinNav('d_back', '$back')] }),
    pinPage('side', { page_type: 'sidebar', elements: [pinLabel('s1')] }),
];
const PREVIEW = { url: '/panel?preview=1', framed: true, listen: true };
const init = (ui, more) => ['builder', { type: 'openavc:editor-init', ui, ...more }];
const showPage = (more) => ['builder', { type: 'openavc:editor-page', ...more }];

/** A page of a type the panel does not know (`popup`) beside a regular page and a dialog. */
const POPUP_UI = pinUi('popup', [
    pinPage('home', { elements: [pinLabel('h1')] }),
    pinPage('pop', { page_type: 'popup', elements: [pinLabel('pp1')] }),
    pinPage('dlg', { page_type: 'overlay', elements: [pinLabel('d1')] }),
]);

/** A page and the master elements standing on it, drawn. */
const mastersOn = (pageId, masters, pageExtra) => ({
    ui: pinUi('masters', [pinPage('home', { ...pageExtra }), pinPage('main', { elements: [pinLabel('m1')] })], { master_elements: masters }),
    page: pageId,
});
const anyMaster = (id, pages, extra) => pinLabel(id, { pages, placements: { landscape: { x: 1, y: 1, w: 9, h: 9 } }, ...extra });

/** A ui.files push to a panel showing `pageId` of `ui`. */
const filesCase = (ui, pageId, extra) => ({ ui, page: pageId, steps: [['msg', { type: 'ui.files', version: 3 }], ['msg', { type: 'ui.files', version: 'b 4' }]], ...extra });
const customEl = (id, extra) => ({ id, type: 'custom', custom_file: 'card.html', ...extra });

const PAGE_CASES = {
    // A run of page changes: nothing to go back to, nothing to dismiss, a page
    // that is not there, the same page again, an overlay and a sidebar over
    // a page, back and dismiss taking them down (after the transition, or
    // after the half second it is given), and back through the history.
    navigation: {
        ui: NAV_UI,
        steps: [
            ['nav', '$back'], ['nav', '$dismiss'], ['nav', 'nowhere'], ['nav', ''],
            ['nav', 'main'], ['nav', 'main'],
            ['nav', 'dlg'], ['state', { 'var.x': 5 }],
            ['nav', 'side'], ['nav', '$back'], ['wait', 499], ['wait', 1],
            ['nav', '$dismiss'], ['transitionend'], ['wait', 500],
            ['nav', '$dismiss'],
            ['nav', '$back'], ['nav', '$back'],
            ['nav', 'p2'], ['nav', 'p3'], ['nav', '$back'], ['nav', '$back'],
            // A regular page while overlays are up takes them all down at once.
            ['nav', 'dlg'], ['nav', 'side'], ['nav', 'main'],
            ['dismiss'], ['dismissAll'],
            ['nav', 'side'], ['dismissAll'], ['nav', '$back'],
        ],
    },
    // The same overlay opened twice, and dismissed twice inside half a second.
    same_overlay_twice: {
        ui: NAV_UI,
        steps: [['nav', 'dlg'], ['nav', 'dlg'], ['dismiss'], ['wait', 100], ['dismiss'], ['wait', 400], ['wait', 100]],
    },
    // A dismissed overlay that is reopened before its half second is up.
    reopened_while_leaving: {
        ui: NAV_UI,
        steps: [['nav', 'dlg'], ['nav', '$back'], ['nav', 'dlg'], ['wait', 500], ['nav', '$back'], ['transitionend']],
    },
    // Fifty pages of history and no more, the oldest let go first.
    history_holds_fifty: {
        ui: NAV_UI,
        steps: [
            ['navs', Array.from({ length: 56 }, (_, i) => ['main', 'p2', 'p3', 'p4'][i % 4])],
            ['nav', '$back'], ['nav', '$back'],
            ['navs', Array.from({ length: 48 }, () => '$back')],
            ['nav', '$back'],
        ],
    },
    // Back to a page that has since gone, and a page change that throws (the
    // master elements written as a mapping, not a list): the next change still
    // goes into the history.
    back_to_a_page_that_went: {
        ui: NAV_UI,
        steps: [
            ['nav', 'p2'], ['nav', 'p3'], ['edit', 'pages', NAV_PAGES().filter((p) => p.id !== 'p2')],
            ['nav', '$back'], ['nav', 'main'],
            ['edit', 'master_elements', {}], ['nav', '$back'],
            ['edit', 'master_elements', []], ['nav', 'p4'],
        ],
    },
    // A press failing on a page, then a page change: the band goes with the page;
    // a page that is not there leaves it.
    failure_band_goes_with_the_page: {
        ui: NAV_UI,
        steps: [
            ['msg', { type: 'error', source_type: 'device', message: 'Projector refused' }], ['nav', 'nowhere'],
            ['nav', 'main'],
            ['msg', { type: 'error', source_type: 'device', message: 'Again' }], ['nav', 'dlg'],
        ],
    },
    // A page or overlay id with a quote in it.
    quoted_ids: {
        ui: pinUi('quoted', [
            pinPage('a"b', { elements: [pinLabel('q"1')] }),
            pinPage('o"v', { page_type: 'overlay', elements: [pinLabel('in"o', { bindings: { show: { value: { key: 'var.q' } } } })] }),
        ]),
        steps: [['nav', 'o"v'], ['nav', '$back'], ['nav', 'o"v'], ['wait', 500]],
    },

    // The overlay box: a dialog or a sidebar, its size, side, position,
    // backdrop and animation, sizes that are numbers, strings and neither.
    box_dialog_defaults: overlayBoxCase({ page_type: 'overlay' }),
    box_dialog_sized: overlayBoxCase({ page_type: 'overlay', overlay: { width: 50, height: '40', position: 'top', backdrop: 'blur', animation: 'slide-up' } }),
    box_dialog_not_numbers: overlayBoxCase({ page_type: 'overlay', overlay: { width: 'abc', height: null, position: '' } }),
    box_dialog_strings_zero_negative: overlayBoxCase({ page_type: 'overlay', overlay: { width: '12.5%', height: 0 } }),
    box_dialog_negative: overlayBoxCase({ page_type: 'overlay', overlay: { width: -5, height: '7.25' } }),
    box_sidebar_defaults: overlayBoxCase({ page_type: 'sidebar' }),
    box_sidebar_left: overlayBoxCase({ page_type: 'sidebar', overlay: { side: 'left', width: '30', height: 50, position: 'top', backdrop: 'none', animation: 'slide' } }),
    box_sidebar_not_a_number: overlayBoxCase({ page_type: 'sidebar', overlay: { width: {} } }),
    // The backdrop: a click dismisses, unless dismiss_on_backdrop is false (and only false).
    backdrop_click_dismisses: overlayBoxCase({ page_type: 'overlay' }, { steps: [['click', '.overlay-backdrop']] }),
    backdrop_kept_when_false: overlayBoxCase({ page_type: 'overlay', overlay: { dismiss_on_backdrop: false } }, { steps: [['click', '.overlay-backdrop']] }),
    backdrop_string_false_still_dismisses: overlayBoxCase({ page_type: 'overlay', overlay: { dismiss_on_backdrop: 'false' } }, { steps: [['click', '.overlay-backdrop']] }),
    backdrop_click_on_the_content_stays: overlayBoxCase({ page_type: 'overlay' }, { steps: [['click', '.overlay-content']] }),
    // A custom page as a dialog: the author's frame inside the box, its elements not drawn.
    box_custom_dialog: overlayBoxCase({ page_type: 'overlay', render_mode: 'custom', custom_file: 'dialog.html' }),
    box_custom_without_a_file: overlayBoxCase({ page_type: 'overlay', render_mode: 'custom' }),
    // Its own background, and elements placed in percentages of the box.
    box_background_and_placements: overlayBoxCase({
        page_type: 'overlay', background: { color: '#203040' },
        elements: [pinLabel('o1'), { id: 'ogrp', type: 'group', label: 'G', style: { border_width: 0.2, border_color: '#ff0000' } }, pinLabel('oc', { parent: 'ogrp' })],
        layouts: [{ id: 'l', orientation: 'landscape', primary: true, placements: { o1: { x: 10, y: 20, w: 30, h: 40 }, ogrp: { x: 50, y: 50, w: 40, h: 40 }, oc: { x: 5, y: 5, w: 50, h: 50 } }, hidden: [] }],
    }),
    // Opened while offline it takes no touches; the connection coming back gives them back.
    box_opened_offline: overlayBoxCase({ page_type: 'overlay' }, {
        steps: [['dismissAll'], ['connection', false], ['nav', 'o'], ['connection', true], ['wait', 3000]],
    }),
    // `active` goes on at the next animation frame, not before.
    box_active_after_a_frame: overlayBoxCase({ page_type: 'sidebar', overlay: { animation: 'slide' } }, { raf: 'queued', steps: [['raf']] }),
    // Elements in an overlay never run an entry animation.
    box_no_entry_animation: overlayBoxCase({ page_type: 'overlay' }, { steps: [['wait', 100]] }),

    // Which page draws: the one named, else the first regular page, else the
    // first page of any kind; no pages at all says so.
    choice_first_regular_page: {
        ui: pinUi('choice', [pinPage('ov', { page_type: 'overlay', elements: [pinLabel('ovl')] }), pinPage('sb', { page_type: 'sidebar' }), pinPage('reg', { elements: [pinLabel('r1')] }), pinPage('reg2', { page_type: 'page' })]),
        page: 'gone',
        steps: [['set', 'currentPage', 'also gone'], ['render'], ['set', 'currentPage', 'reg2'], ['render']],
    },
    choice_only_overlays: {
        ui: pinUi('choice', [pinPage('sb', { page_type: 'sidebar', elements: [pinLabel('sbl')] }), pinPage('ov', { page_type: 'overlay' })]),
        page: 'gone',
    },
    choice_no_pages: { ui: pinUi('none', []), steps: [['nav', 'x'], ['edit', 'pages', '=undefined'], ['render']] },
    choice_no_definition: { draw: false, steps: [['render'], ['nav', 'main'], ['nav', '$back']] },
    // A page change animated: the page leaving keeps drawing for the
    // transition, the page arriving runs its own; two in one transition, each
    // leaving page gone when its own transition ends.
    transition_between_pages: {
        ui: pinUi('moving', NAV_PAGES(), { settings: { page_transition: 'slide', page_transition_duration: 300 } }),
        steps: [['nav', 'main'], ['wait', 299], ['wait', 1], ['nav', 'p2'], ['nav', 'p3'], ['wait', 300]],
    },
    transition_default_duration: {
        ui: pinUi('moving', NAV_PAGES(), { settings: { page_transition: 'fade' } }),
        steps: [['nav', 'main'], ['wait', 199], ['wait', 1]],
    },
    transition_not_on_the_design_canvas: {
        ui: pinUi('moving', NAV_PAGES(), { settings: { page_transition: 'fade', element_entry: 'fade' } }),
        edit: true,
        steps: [['nav', 'main']],
    },

    // Master elements: on every page, on the pages named, not on others,
    // never when hidden, on every page when `pages` is left out (the project
    // schema's default), and a bare page id is not a list.
    masters_on_a_page: mastersOn('home', [
        anyMaster('all', '*'), anyMaster('named', ['home', 'main']), anyMaster('other', ['main']),
        anyMaster('hidden', '*', { hidden: true }), anyMaster('nowhere'), anyMaster('bare', 'home'),
        anyMaster('empty_list', []),
    ], { elements: [pinLabel('own')] }),
    masters_follow_the_page: { ...mastersOn('home', [anyMaster('all', '*'), anyMaster('other', ['main'])]), steps: [['nav', 'main'], ['nav', '$back']] },

    // A page with nothing on it says so, unless something draws there.
    empty_page_says_so: mastersOn('home', []),
    empty_page_elements_not_a_list: mastersOn('home', [], { elements: 'none' }),
    empty_page_with_a_master: mastersOn('home', [anyMaster('all', '*')]),
    empty_page_with_a_master_naming_it: mastersOn('home', [anyMaster('named', ['home'])]),
    empty_page_with_a_master_elsewhere: mastersOn('home', [anyMaster('other', ['main'])]),
    empty_page_with_a_hidden_master: mastersOn('home', [anyMaster('hidden', '*', { hidden: true })]),
    empty_page_with_a_master_it_cannot_draw: mastersOn('home', [{ id: 'mystery', type: 'nope', pages: '*' }]),
    empty_page_custom: mastersOn('home', [], { render_mode: 'custom', custom_file: 'page.html' }),
    empty_page_custom_without_a_file: mastersOn('home', [], { render_mode: 'custom' }),
    empty_page_on_the_design_canvas: { ...mastersOn('home', []), edit: true },
    empty_overlay_page: { ...mastersOn('home', []), steps: [['edit', 'pages', [pinPage('home'), pinPage('ov', { page_type: 'overlay' })]], ['nav', 'ov']] },

    // A ui/ file changed: redrawn only where the page shows author markup.
    files_plain_page: filesCase(pinUi('files', [pinPage('plain', { elements: [pinLabel('l1')] })]), 'plain'),
    files_custom_page: filesCase(pinUi('files', [pinPage('cp', { render_mode: 'custom', custom_file: 'page.html' })]), 'cp'),
    files_custom_page_without_a_file: filesCase(pinUi('files', [pinPage('cp', { render_mode: 'custom', elements: [pinLabel('l1')] })]), 'cp'),
    files_custom_control_on_the_page: filesCase(pinUi('files', [pinPage('plain', { elements: [pinLabel('l1'), customEl('c1')] })]), 'plain'),
    files_custom_master_everywhere: filesCase(pinUi('files', [pinPage('plain', { elements: [pinLabel('l1')] })], { master_elements: [customEl('cm', { pages: '*' })] }), 'plain'),
    files_custom_master_naming_the_page: filesCase(pinUi('files', [pinPage('plain', { elements: [pinLabel('l1')] })], { master_elements: [customEl('cm', { pages: ['plain'] })] }), 'plain'),
    files_custom_master_elsewhere: filesCase(pinUi('files', [pinPage('plain', { elements: [pinLabel('l1')] })], { master_elements: [customEl('cm', { pages: ['other'] })] }), 'plain'),
    files_hidden_custom_master: filesCase(pinUi('files', [pinPage('plain', { elements: [pinLabel('l1')] })], { master_elements: [customEl('cm', { pages: '*', hidden: true })] }), 'plain'),
    files_plain_master: filesCase(pinUi('files', [pinPage('plain', { elements: [pinLabel('l1')] })], { master_elements: [anyMaster('lm', '*')] }), 'plain'),
    files_page_not_there: { ...filesCase(pinUi('files', [pinPage('plain', { elements: [customEl('c1')] })], { master_elements: [customEl('cm', { pages: '*' })] }), 'plain'),
        steps: [['set', 'currentPage', 'gone'], ['msg', { type: 'ui.files', version: 5 }], ['edit', 'master_elements', [customEl('cm', { pages: ['plain'] })]], ['set', 'currentPage', 'gone'], ['msg', { type: 'ui.files', version: 6 }]] },
    files_before_the_first_state: { ...filesCase(pinUi('files', [pinPage('cp', { render_mode: 'custom', custom_file: 'page.html' })]), 'cp'), snapshot: false },
    files_in_the_preview: { ...filesCase(pinUi('files', [pinPage('cp', { render_mode: 'custom', custom_file: 'page.html' })]), 'cp'), embedded: true, framed: true },
    files_version_cleared: { ...filesCase(pinUi('files', [pinPage('cp', { render_mode: 'custom', custom_file: 'page.html' })]), 'cp'),
        steps: [['msg', { type: 'ui.files', version: 7 }], ['msg', { type: 'ui.files', version: null }], ['msg', { type: 'ui.files' }], ['msg', { type: 'ui.files', version: 0 }]] },

    // Nobody touched it: back to the idle page, overlays closed, history
    // forgotten; nothing at all when it is already there with nothing open.
    idle_goes_home: {
        ui: pinUi('idle', NAV_PAGES(), { settings: { idle_timeout_seconds: 2, idle_page: 'home' } }),
        steps: [
            ['nav', 'main'], ['nav', 'p2'], ['nav', 'dlg'], ['activity'], ['wait', 1999], ['wait', 1],
            ['activity'], ['wait', 2000],
            ['nav', 'side'], ['activity'], ['wait', 2000],
        ],
    },
    idle_page_not_named: {
        ui: pinUi('idle', NAV_PAGES(), { settings: { idle_timeout_seconds: 1 } }),
        steps: [['nav', 'p3'], ['activity'], ['wait', 1000]],
    },
    idle_page_that_is_not_there: {
        ui: pinUi('idle', NAV_PAGES().filter((p) => p.id !== 'main'), { settings: { idle_timeout_seconds: 1, idle_page: 'gone' } }),
        page: 'p3',
        steps: [['nav', 'p4'], ['activity'], ['wait', 1000]],
    },

    // The Programmer's Preview names a page: a regular page draws; an
    // overlay opens over the page it was on, or over the first regular page
    // when that was not one; with no regular page it opens over nothing.
    preview_regular_page: { ...PREVIEW, steps: [init(pinUi('pv', PREVIEW_PAGES()), { pageId: 'main' })] },
    preview_overlay_over_its_page: {
        ...PREVIEW,
        steps: [init(pinUi('pv', PREVIEW_PAGES()), { pageId: 'main' }), showPage({ pageId: 'dlg' }), showPage({ pageId: 'dlg' }),
            ['click', '[data-element-id="d_back"]'], ['nav', '$back'], showPage({ pageId: 'dlg' }), showPage({}),
            ['nav', '$back'], ['wait', 500], showPage({}), showPage({ pageId: 'side' }), showPage({ pageId: 'home' })],
    },
    preview_overlay_first: { ...PREVIEW, steps: [init(pinUi('pv', PREVIEW_PAGES()), { pageId: 'dlg' }), ['nav', '$back'], ['wait', 500]] },
    preview_sidebar_over_a_sidebar: { ...PREVIEW, url: '/panel?preview=1&page=side', steps: [init(pinUi('pv', PREVIEW_PAGES()))] },
    preview_no_regular_page: {
        ...PREVIEW,
        steps: [init(pinUi('pv', PREVIEW_PAGES().filter((p) => p.page_type === 'overlay' || p.page_type === 'sidebar')), { pageId: 'dlg' }), showPage({ pageId: 'side' })],
    },
    preview_unknown_page: { ...PREVIEW, steps: [init(pinUi('pv', PREVIEW_PAGES()), { pageId: 'nowhere' }), showPage({ pageId: 'also-nowhere' })] },
    // Every overlay up goes at once, not only the top one.
    dismiss_all_takes_every_overlay: { ui: NAV_UI, steps: [['nav', 'dlg'], ['nav', 'side'], ['dismissAll'], ['nav', '$back']] },
    // A script's colour on a lit Page Nav survives the overlay it lit for closing.
    dismiss_keeps_a_nav_override: {
        ui: NAV_UI,
        steps: [['nav', 'dlg'], ['state', { 'ui.mn_dlg.bg_color': '#ff00ff', 'ui.mn_home.text_color': '#00ffff' }], ['dismiss'], ['wait', 500]],
    },
    // A page naming a custom file but not drawn as custom draws its elements.
    custom_file_without_custom_mode: {
        ...mastersOn('home', [], { custom_file: 'page.html', render_mode: 'elements', elements: [pinLabel('own')] }),
        steps: [['msg', { type: 'ui.files', version: 9 }], ['edit', 'pages.0.render_mode', '=undefined'], ['render'], ['msg', { type: 'ui.files', version: 10 }]],
    },
    // The idle timer firing after the pages have gone still takes the overlay down.
    idle_after_the_pages_went: {
        ui: pinUi('idle', NAV_PAGES(), { settings: { idle_timeout_seconds: 1, idle_page: 'home' } }),
        steps: [['nav', 'dlg'], ['edit', 'pages', []], ['activity'], ['wait', 1000]],
    },
    // A Page Nav with a look lights only when it is set to; one with no look and no highlight is never redrawn.
    nav_look_without_highlight: {
        ui: pinUi('navs', [pinPage('home', {
            elements: [
                pinNav('look_only', 'home', { bindings: { show: { look: { key: 'var.mode', states: { a: { bg_color: '#123456' } } } } } }),
                pinNav('look_lit', 'home', { highlight_current: true, bindings: { show: { look: { key: 'var.mode', states: { a: { bg_color: '#123456' } } } } } }),
                pinNav('plain', 'home'), pinNav('lit_other', 'main', { highlight_current: true }),
            ],
            placements: { look_only: box(1), look_lit: box(20), plain: box(40), lit_other: box(60) },
        }), pinPage('main')]),
        steps: [['state', { 'var.mode': 'a' }], ['nav', 'main'], ['nav', '$back']],
    },
    // A page whose id starts with $ is a place, but its tab never lights.
    dollar_page_tab_never_lights: {
        ui: pinUi('dollar', [pinPage('home'), pinPage('$lobby', { elements: [pinLabel('lobby')] }), pinPage('$room', { page_type: 'overlay' })], {
            master_elements: [pinNav('to_lobby', '$lobby', { pages: '*', highlight_current: true }), pinNav('to_room', '$room', { pages: '*', highlight_current: true })],
        }),
        steps: [['nav', '$lobby'], ['nav', '$room'], ['nav', '$back'], ['nav', '$back']],
    },
    // A dismiss keeps every binding that names no element.
    dismiss_keeps_a_binding_with_no_id: {
        ui: pinUi('anon', [pinPage('home'), pinPage('dlg', { page_type: 'overlay', elements: [pinLabel('d1', { bindings: { show: { value: { key: 'var.x' } } } })] })], {
            master_elements: [{ type: 'label', text: '', pages: '*', bindings: { show: { value: { key: 'var.x' } } } }],
        }),
        steps: [['nav', 'dlg'], ['dismiss'], ['state', { 'var.x': 2 }]],
    },
    // A definition with no settings and no master elements at all.
    bare_definition: {
        ui: { tag: 'bare', pages: [pinPage('home'), pinPage('other', { elements: [pinLabel('o1')] })] },
        steps: [['msg', { type: 'ui.files', version: 1 }], ['nav', 'other'], ['nav', '$back']],
    },
    // A master of a type the panel cannot draw is left out, and the one after it still draws.
    master_that_draws_nothing: mastersOn('home', [{ id: 'mystery', type: 'nope', pages: '*' }, anyMaster('after', '*')]),
    // A ui/ file changing before any definition has arrived.
    files_with_no_definition: { draw: false, steps: [['msg', { type: 'state.snapshot', state: {} }], ['msg', { type: 'ui.files', version: 2 }]] },
    preview_vmin_keeps_the_dialog_open: {
        ...PREVIEW,
        steps: [init(pinUi('pv', PREVIEW_PAGES()), { pageId: 'home' }), showPage({ pageId: 'dlg' }), showPage({ pageId: 'dlg', vmin: 6 }), showPage({ vmin: 7 })],
    },
    // A page of a type the panel does not know: navigation shows it in place of
    // the page on screen and puts that page on the history, as a regular page.
    unknown_page_type_navigated_to: {
        ui: POPUP_UI,
        steps: [['nav', 'pop'], ['nav', 'dlg'], ['nav', '$back'], ['wait', 500], ['nav', '$back'], ['nav', 'pop'], ['nav', 'home']],
    },
    // The Preview shows it as a regular page too, and a dialog shown after it
    // opens over it, so the dialog's `$back` lands on it.
    unknown_page_type_in_the_preview: {
        ...PREVIEW,
        steps: [init(POPUP_UI, { pageId: 'home' }), showPage({ pageId: 'pop' }), showPage({ pageId: 'pop' }), showPage({ pageId: 'dlg' }),
            ['nav', '$back'], ['wait', 500], showPage({ pageId: 'pop' }), showPage({ pageId: 'home' })],
    },
};

Object.assign(tests, {
    async pages_navigate_and_overlay_as_today() {
        const got = await driveCases({}, PAGE_CASES);
        comparePins('pages', got, PAGE_PINS.pages);
    },
});

// --- What a page or a dialog leaves running when it goes --------------------
//
// A control on a dialog starts things while it is on screen: a keypad's
// auto send, a dropdown's quiet send, a fader's drag, its bindings and its
// entry in the element map. These cases close the dialog every way a dialog
// goes (its own close, every dialog closed at once, a page drawn over it),
// open and close it in the orders that leave a second copy, change the page
// faster than its transition, and draw a page while a macro is running, then
// record what is still sending, still bound and still on screen. Driven by
// the page rig (driveCase) and compared with panel_surface_pins.json.

const SURFACE_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_surface_pins.json'), 'utf8'));

/** A regular page `home` and a dialog `dlg` holding `element` across its box; the dialog is opened. */
function dialogCase(element, steps, extra) {
    return {
        ui: pinUi('surface', [
            pinPage('home', { elements: [pinLabel('h1')] }),
            pinPage('dlg', { page_type: 'overlay', elements: [element], placements: { [element.id]: { x: 5, y: 5, w: 90, h: 90 } } }),
        ]),
        state: { 'device.d.connected': true, 'device.d.presence': 'online', 'device.d.v': 40, 'var.x': 0 },
        elementMap: true,
        steps: [['nav', 'dlg'], ...steps],
        ...extra,
    };
}

const SURFACE_KEYPAD = { id: 'kp', type: 'keypad', label: 'PIN', digits: 4, auto_send: true, auto_send_delay_ms: 1500 };
const SURFACE_DROPDOWN = { id: 'dd', type: 'select', label: 'Source', options: [{ label: 'A', value: 'a' }, { label: 'B', value: 'b' }] };
const SURFACE_FADER = { id: 'fd', type: 'fader', label: 'Volume', min: 0, max: 100, bindings: { show: { value: { key: 'device.d.v' } } } };
const SURFACE_LABEL = pinLabel('d1', { bindings: { show: { value: { key: 'var.x' } } } });

/** One digit typed on the dialog's keypad, which sends itself after a pause of 1500 ms. */
const TYPE_ONE = ['click', '.panel-overlay [data-element-id="kp"] [aria-label="Key 1"]'];
/** B picked on the dialog's dropdown, which sends 100 ms after the last pick. */
const PICK_B = ['pick', '.panel-overlay [data-element-id="dd"] select', 'b'];
/** The dialog's fader taken hold of near the top of its track. */
const GRAB = ['mouse', '.panel-overlay [data-element-id="fd"] .fader-track-wrap', 'mousedown', 60, 30];
const DRAG = ['mouse', 'document', 'mousemove', 60, 100];
const LET_GO = ['mouse', 'document', 'mouseup', 60, 100];

/** The three ways a dialog goes: its own close, every dialog closed at once, the page drawn over it. */
const DIALOG_GOES = { closed: ['dismiss'], all_closed: ['dismissAll'], page_drawn: ['render'] };

/** Two regular pages, the second running a macro from a button and showing its progress. */
const MACRO_PAGES = () => pinUi('macro', [
    pinPage('home', { elements: [pinLabel('h1')] }),
    pinPage('main', {
        elements: [
            { id: 'b_run', type: 'button', label: 'Run', bindings: { do: { press: [{ action: 'macro', macro: 'm1' }] } } },
            { id: 'p_run', type: 'label', text: '', bindings: { show: { value: { source: 'macro_progress', macro: 'm1', idle_text: 'Ready' } } } },
        ],
        placements: { b_run: box(1), p_run: box(30) },
    }),
]);

const SURFACE_CASES = {
    // A digit typed, then the dialog goes before the keypad sends it.
    ...Object.fromEntries(Object.entries(DIALOG_GOES).map(([how, step]) => [
        `keypad_entry_when_the_dialog_is_${how}`,
        dialogCase(SURFACE_KEYPAD, [TYPE_ONE, step, ['wait', 1500]]),
    ])),
    // A choice picked, then the dialog goes before the dropdown sends it.
    ...Object.fromEntries(Object.entries(DIALOG_GOES).map(([how, step]) => [
        `dropdown_choice_when_the_dialog_is_${how}`,
        dialogCase(SURFACE_DROPDOWN, [PICK_B, step, ['wait', 100]]),
    ])),
    // A fader held, the dialog goes, and the hand keeps moving, then lets go.
    ...Object.fromEntries(Object.entries(DIALOG_GOES).map(([how, step]) => [
        `fader_drag_when_the_dialog_is_${how}`,
        dialogCase(SURFACE_FADER, [GRAB, step, ['wait', 100], DRAG, ['wait', 100], LET_GO, ['wait', 500]], { perfClock: true }),
    ])),
    // The same dialog opened twice, then closed twice: which copy each close
    // takes down, and whether the other copy still shows what changes.
    dialog_opened_twice: dialogCase(SURFACE_LABEL, [
        ['nav', 'dlg'], ['state', { 'var.x': 1 }],
        ['dismiss'], ['state', { 'var.x': 2 }],
        ['dismiss'], ['state', { 'var.x': 3 }],
        ['wait', 500], ['nav', '$dismiss'], ['state', { 'var.x': 4 }],
    ]),
    // Closed, opened again and closed again inside the half second the first
    // close is given to animate away.
    dialog_reopened_inside_its_half_second: dialogCase(SURFACE_LABEL, [
        ['nav', '$back'], ['nav', 'dlg'], ['state', { 'var.x': 1 }],
        ['nav', '$back'], ['state', { 'var.x': 2 }],
        ['nav', '$dismiss'], ['wait', 500], ['state', { 'var.x': 3 }],
    ]),
    // A dialog whose id has a quote in it, closed.
    dialog_with_a_quote_in_its_id: {
        ui: pinUi('surface', [
            pinPage('home', { elements: [pinLabel('h1')] }),
            pinPage('o"v', { page_type: 'overlay', elements: [pinLabel('in"o', { bindings: { show: { value: { key: 'var.x' } } } })] }),
        ]),
        state: { 'var.x': 0 },
        elementMap: true,
        steps: [['nav', 'o"v'], ['nav', '$back'], ['state', { 'var.x': 1 }], ['wait', 500], ['nav', '$dismiss']],
    },
    // Three page changes inside one page transition: each leaving page goes
    // when its own transition ends, and the last page asked for stays.
    three_page_changes_inside_one_transition: {
        ui: pinUi('moving', NAV_PAGES(), { settings: { page_transition: 'slide', page_transition_duration: 300 } }),
        steps: [['nav', 'main'], ['wait', 300], ['nav', 'p2'], ['nav', 'p3'], ['nav', 'p4'], ['wait', 300]],
    },
    // A double tap on the page showing, inside one page transition, then a
    // reading for it.
    double_tap_on_the_page_showing_inside_one_transition: {
        ui: pinUi('moving', NAV_PAGES(), { settings: { page_transition: 'slide', page_transition_duration: 300 } }),
        state: { 'var.x': 1 },
        steps: [['nav', 'main'], ['wait', 300], ['nav', 'main'], ['nav', 'main'], ['wait', 300], ['state', { 'var.x': 2 }]],
    },
    // A macro already running when its page is drawn, and a run that starts
    // on its page before the page is drawn again: the button's busy mark and
    // the progress line.
    page_drawn_while_a_macro_runs: {
        ui: MACRO_PAGES(),
        steps: [
            ['msg', { type: 'macro.started', macro_id: 'm1', total_steps: 3 }],
            ['msg', { type: 'macro.progress', macro_id: 'm1', description: 'Warming up', step_index: 0, total_steps: 3 }],
            ['nav', 'main'],
            ['msg', { type: 'macro.progress', macro_id: 'm1', description: 'Lights', step_index: 1, total_steps: 3 }],
            ['msg', { type: 'macro.completed', macro_id: 'm1' }],
            ['msg', { type: 'macro.started', macro_id: 'm1', total_steps: 2 }],
            ['msg', { type: 'macro.progress', macro_id: 'm1', description: 'Screen down', step_index: 0, total_steps: 2 }],
            ['render'],
            ['msg', { type: 'macro.progress', macro_id: 'm1', description: 'Projector on', step_index: 1, total_steps: 2 }],
            ['msg', { type: 'macro.completed', macro_id: 'm1' }],
        ],
    },
};

Object.assign(tests, {
    async surfaces_tear_down_as_today() {
        const got = await driveCases({}, SURFACE_CASES);
        comparePins('surfaces', got, SURFACE_PINS.surfaces);
    },
});

// --- Page changes faster than the page transition ---------------------------

/** What the root holds, one entry per node: the first control on each page, else its class. */
function pagesInRoot(m) {
    return [...m.app.root.children].map((n) => n.querySelector('[data-element-id]')?.dataset.elementId || n.className);
}

/** The page rig's checks (its `check` step), each throwing when the panel is not as named. */
/** Overlay boxes a style inside was read from before the box was `active`. */
const STYLE_READ_BEFORE_OPEN = new WeakSet();

const PANEL_CHECKS = {
    // The root holds these pages, by their first control, and nothing else.
    rootHolds: (m, want) => {
        const have = pagesInRoot(m);
        assert(JSON.stringify(have) === JSON.stringify(want), `the root holds ${JSON.stringify(have)}, not ${JSON.stringify(want)}`);
    },
    // The control `id` on screen shows `text`.
    shows: (m, id, text) => {
        const node = m.app.root.querySelector(`[data-element-id="${id}"]`);
        assert(node && node.textContent === text, `${id} shows ${node && JSON.stringify(node.textContent)}, not ${JSON.stringify(text)}`);
    },
    // The node a `keep` step held has had no entry animation started on it.
    keptStillHidden: (m) => {
        const waiting = (node) => !!node && node.classList.contains('element-entry-waiting');
        assert(waiting(m.kept) || waiting(m.kept.parentElement),
            `the node shows: class ${JSON.stringify(m.kept.className)}`);
    },
    // How many Theme Studio name tags the document holds.
    nameTags: (m, want) => {
        const n = [...document.body.children].filter((t) => t.style && t.style.zIndex === '9999' && t.style.position === 'fixed').length;
        assert(n === want, `${n} name tags on the document, not ${want}`);
    },
    // How many overlay boxes the document holds, leaving ones included.
    overlays: (m, want) => {
        const n = document.querySelectorAll('.panel-overlay').length;
        assert(n === want, `${n} overlays on the document, not ${want}`);
    },
    // The overlays open, by page id, oldest first.
    stack: (m, want) => {
        const have = [...m.app.overlayStack];
        assert(JSON.stringify(have) === JSON.stringify(want), `the overlays open are ${JSON.stringify(have)}, not ${JSON.stringify(want)}`);
    },
    // The control `id` on the overlay showing shows `text`.
    overlayShows: (m, id, text) => {
        const node = document.querySelector(`.panel-overlay:not(.dismissing) [data-element-id="${id}"]`);
        assert(node && node.textContent === text, `${id} on the overlay shows ${node && JSON.stringify(node.textContent)}, not ${JSON.stringify(text)}`);
    },
    // The page drawn, which a dialog's `$back` lands on.
    page: (m, want) => {
        assert(m.app.currentPage === want, `the page drawn is ${JSON.stringify(m.app.currentPage)}, not ${JSON.stringify(want)}`);
    },
    // The controls on screen, by element id.
    controls: (m, want) => {
        const have = m.app._surfaces.everyControl().map(([id]) => id).sort();
        assert(JSON.stringify(have) === JSON.stringify(want), `the controls on screen are ${JSON.stringify(have)}, not ${JSON.stringify(want)}`);
    },
    // The control `id` on screen, on the page or the overlay showing, is
    // marked busy with the macro `macro` (`null`: not marked).
    busy: (m, id, macro) => {
        const nodes = [...document.querySelectorAll(`[data-element-id="${id}"]`)].filter((n) => !n.closest('.panel-overlay.dismissing'));
        assert(nodes.length === 1, `${nodes.length} controls ${id} on screen, not 1`);
        const have = nodes[0].classList.contains('macro-busy') ? nodes[0].getAttribute('data-macro-busy') : null;
        assert(have === macro, `${id} is busy with ${JSON.stringify(have)}, not ${JSON.stringify(macro)}`);
    },
    // The root holds one page, standing still (`still`): no page transition
    // on it or leaving beside it, and no control on it animating in. Not
    // still: the page arriving runs its transition.
    stillPage: (m, still = true) => {
        const pages = [...m.app.root.children].filter((n) => n.classList.contains('panel-page'));
        const moving = pages.flatMap((n) => [...n.classList].filter((c) => c.startsWith('page-enter-') || c.startsWith('page-exit-')));
        if (!still) {
            assert(moving.some((c) => c.startsWith('page-enter-')), `the page arrived with no transition: ${JSON.stringify(moving)}`);
            return;
        }
        assert(pages.length === 1, `the root holds ${pages.length} pages, not 1`);
        assert(moving.length === 0, `the page moves: ${JSON.stringify(moving)}`);
        const entering = [...pages[0].querySelectorAll('[data-element-id]')]
            .filter((n) => n.style.opacity === '0' || [...n.classList].some((c) => c.startsWith('element-entry-')))
            .map((n) => n.dataset.elementId);
        assert(entering.length === 0, `controls animate in: ${JSON.stringify(entering)}`);
    },
    // Every overlay box on the document is open now, with no animation still
    // to start, none leaving, and each taking touches.
    openAtOnce: (m) => {
        const boxes = [...document.querySelectorAll('.panel-overlay')];
        const late = boxes.filter((o) => !o.classList.contains('active') || o.classList.contains('dismissing') || o.style.pointerEvents === 'none');
        assert(late.length === 0, `overlays not open at once: ${JSON.stringify(late.map((o) => `${o.dataset.pageId} ${o.className} ${o.style.pointerEvents}`))}`);
    },
    // The frame inside the first node `selector` finds loads an address holding `part`.
    frameLoads: (m, selector, part) => {
        const frame = document.querySelector(`${selector} iframe`);
        const src = frame ? frame.getAttribute('src') || '' : null;
        assert(src !== null && src.includes(part), `the frame at ${selector} loads ${JSON.stringify(src)}, not an address with ${JSON.stringify(part)}`);
    },
    // No overlay box on the document had a style inside it read before it
    // was `active` (STYLE_READ_BEFORE_OPEN, filled by a case that watches).
    openBeforeStyleRead: () => {
        const early = [...document.querySelectorAll('.panel-overlay')].filter((o) => STYLE_READ_BEFORE_OPEN.has(o));
        assert(early.length === 0, `styles read before open in ${JSON.stringify(early.map((o) => o.dataset.pageId))}`);
    },
    // The Page Nav `id` is lit (`lit`), as it is while its page is showing.
    navLit: (m, id, lit) => {
        const node = m.app.root.querySelector(`[data-element-id="${id}"]`);
        const have = !!node && node.classList.contains('nav-current');
        assert(node && have === lit, `${id} is ${node ? (have ? 'lit' : 'not lit') : 'not on screen'}, not ${lit ? 'lit' : 'unlit'}`);
    },
};

/** A failed check's message, else nothing: each step's `threw`. */
function failedChecks(steps) {
    return steps.filter((s) => s.op === 'check' && s.threw).map((s) => s.threw);
}

Object.assign(tests, {
    async page_changes_inside_one_transition_leave_the_page_asked_for() {
        const failures = [];
        const taps = {
            two: [['p2', 'p3'], 'p3l'],
            three: [['p2', 'p3', 'p4'], 'p4l'],
            double_tap_on_the_page_showing: [['main', 'main'], 'm1'],
            triple_tap_on_the_page_showing: [['main', 'main', 'main'], 'm1'],
        };
        for (const transition of ['slide', 'fade']) {
            for (const [name, [pages, shows]] of Object.entries(taps)) {
                const steps = await driveCase({
                    ui: pinUi('moving', NAV_PAGES(), { settings: { page_transition: transition, page_transition_duration: 300 } }),
                    state: { 'var.x': 1 },
                    steps: [
                        ['nav', 'main'], ['wait', 300],
                        ...pages.map((p) => ['nav', p]),
                        ['wait', 300], ['check', 'rootHolds', [shows]],
                        // Readings reach the page on screen.
                        ['state', { 'var.x': 2 }], ...(shows === 'm1' ? [['check', 'shows', 'm1', '2']] : []),
                        // The next change shows the page it asks for, and only it.
                        ['nav', 'p2'], ['wait', 300], ['check', 'rootHolds', ['p2l']],
                    ],
                });
                for (const why of failedChecks(steps)) failures.push(`${transition} ${name}: ${why}`);
            }
        }
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_page_change_inside_a_transition_lets_each_leaving_page_go_on_its_own_time() {
        // The first page starts leaving at 0 and the second at 200: the first
        // is gone at 300, the second still leaving until 500.
        const steps = await driveCase({
            ui: pinUi('moving', NAV_PAGES(), { settings: { page_transition: 'slide', page_transition_duration: 300 } }),
            steps: [
                ['nav', 'main'], ['wait', 300],
                ['nav', 'p2'], ['wait', 200], ['nav', 'p3'],
                ['wait', 100], ['check', 'rootHolds', ['p2l', 'p3l']],
                ['wait', 200], ['check', 'rootHolds', ['p3l']],
            ],
        });
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    the_surface_record_ends_what_it_was_given_once() {
        const { Surface } = panelModule('surface.js');
        withFakeTime((advance) => {
            const ran = [];
            const s = new Surface();
            s.keep(setTimeout(() => ran.push('kept timeout'), 100));
            s.keep(setInterval(() => ran.push('kept interval'), 100));
            s.onEnd(() => ran.push('end a'));
            const unhook = s.onEnd(() => ran.push('unhooked'));
            unhook();
            s.onEnd(() => { throw new Error('one end fails'); });
            s.onEnd(() => ran.push('end b'));
            s.bindings.push({ type: 'text' });
            s.elementMap.x = { el: null };
            const logged = [];
            const realError = console.error;
            console.error = (...a) => logged.push(a.map(String).join(' '));
            try { s.end(); s.end(); } finally { console.error = realError; }
            advance(500);
            assert(JSON.stringify(ran) === JSON.stringify(['end a', 'end b']), `ran ${JSON.stringify(ran)}`);
            assert(logged.length === 1 && /one end fails/.test(logged[0]), `logged ${JSON.stringify(logged)}`);
            assert(s.bindings.length === 0 && Object.keys(s.elementMap).length === 0, 'bindings and element map let go');
            // Given after it ended: a timer cleared at once, an end run at once.
            s.keep(setTimeout(() => ran.push('late timeout'), 10));
            s.onEnd(() => ran.push('late end'));
            advance(100);
            assert(JSON.stringify(ran) === JSON.stringify(['end a', 'end b', 'late end']), `after the end, ran ${JSON.stringify(ran)}`);
        });
    },

    a_page_that_goes_starts_none_of_its_entry_animations() {
        const ids = ['a', 'b', 'c', 'd'];
        const steps = driveCase({
            ui: pinUi('entry', [
                pinPage('p', { elements: ids.map((id) => pinLabel(id)), placements: Object.fromEntries(ids.map((id, i) => [id, box(i + 1)])) }),
                pinPage('q', { elements: [pinLabel('qa')] }),
            ], { settings: { element_entry: 'stagger', element_stagger_ms: 100 } }),
            steps: [['wait', 150], ['keep', '[data-element-id="d"]'], ['nav', 'q'], ['wait', 1000],
                ['check', 'keptStillHidden']],
        });
        return steps.then((got) => {
            const failures = failedChecks(got);
            assert(failures.length === 0, failures.join('\n'));
        });
    },

    async the_design_canvas_keeps_one_name_tag_however_often_it_is_drawn() {
        const steps = await driveCase({
            ui: pinUi('canvas', NAV_PAGES()),
            edit: true,
            steps: [['check', 'nameTags', 1], ['render'], ['render'], ['nav', 'p2'], ['check', 'nameTags', 1]],
        });
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },
});

// --- What a dialog's controls leave behind when it closes --------------------

/** A text field on the dialog, which sends 300 ms after the last keystroke. */
const SURFACE_TEXT = { id: 'tx', type: 'text_input', label: 'Name' };
/** A dialog's control, the step that starts its pending send, and how long that send waits. */
const PENDING_SENDS = {
    keypad: [SURFACE_KEYPAD, TYPE_ONE, 1500],
    dropdown: [SURFACE_DROPDOWN, PICK_B, 100],
    text_field: [SURFACE_TEXT, ['typeText', '.panel-overlay [data-element-id="tx"] input', 'Al'], 300],
};

/** What a case sent from step `from` on, one entry per frame. */
const sentFrom = (steps, from) => steps.slice(from).flatMap((s) => s.s || []);

Object.assign(tests, {
    async a_dialog_sends_nothing_once_it_closes() {
        const failures = [];
        for (const [control, [element, start, pause]] of Object.entries(PENDING_SENDS)) {
            for (const [how, step] of Object.entries(DIALOG_GOES)) {
                // mount, open, start the send: the close is step 3.
                const steps = await driveCase(dialogCase(element, [start, step, ['wait', pause]]));
                const late = sentFrom(steps, 3);
                if (late.length) failures.push(`${control}, dialog ${how}: sent ${JSON.stringify(late)}`);
            }
        }
        assert(failures.length === 0, failures.join('\n'));
    },

    async the_same_keypad_on_a_page_still_sends() {
        const steps = await driveCase({
            ui: pinUi('surface', [pinPage('home', { elements: [SURFACE_KEYPAD], placements: { kp: box(1) } })]),
            steps: [['click', '[data-element-id="kp"] [aria-label="Key 1"]'], ['wait', 1500]],
        });
        const sent = sentFrom(steps, 0);
        assert(JSON.stringify(sent) === JSON.stringify([{ type: 'ui.submit', element_id: 'kp', value: '1' }]),
            `sent ${JSON.stringify(sent)}`);
    },

    async a_dialog_opened_while_it_is_open_is_drawn_once_and_one_close_takes_it_down() {
        const steps = await driveCase(dialogCase(SURFACE_LABEL, [
            ['nav', 'dlg'], ['check', 'overlays', 1], ['check', 'stack', ['dlg']],
            // Its readings keep coming.
            ['state', { 'var.x': 1 }], ['check', 'overlayShows', 'd1', '1'],
            ['dismiss'], ['check', 'stack', []], ['wait', 500], ['check', 'overlays', 0],
        ]));
        const failures = [...failedChecks(steps), ...steps.filter((s) => s.op !== 'check' && s.threw).map((s) => `${s.op} threw ${s.threw}`)];
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_dialog_under_another_overlay_is_not_opened_again() {
        const steps = await driveCase({
            ui: pinUi('surface', [
                pinPage('home', { elements: [pinLabel('h1')] }),
                pinPage('dlg', { page_type: 'overlay', elements: [pinLabel('d1')] }),
                pinPage('side', { page_type: 'sidebar', elements: [pinLabel('s1')] }),
            ]),
            steps: [['nav', 'dlg'], ['nav', 'side'], ['nav', 'dlg'], ['check', 'overlays', 2], ['check', 'stack', ['dlg', 'side']]],
        });
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async two_quick_closes_of_a_dialog_reopened_while_leaving_leave_nothing_drawn() {
        const steps = await driveCase(dialogCase(SURFACE_LABEL, [
            ['nav', '$back'], ['nav', 'dlg'], ['state', { 'var.x': 1 }], ['check', 'overlayShows', 'd1', '1'],
            ['nav', '$back'], ['check', 'stack', []],
            ['wait', 500], ['check', 'overlays', 0],
        ]));
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_dialog_with_a_quote_in_its_id_closes() {
        const steps = await driveCase({
            ui: pinUi('surface', [
                pinPage('home', { elements: [pinLabel('h1')] }),
                pinPage('o"v', { page_type: 'overlay', elements: [pinLabel('in"o')] }),
            ]),
            steps: [['nav', 'o"v'], ['nav', '$back'], ['check', 'stack', []], ['wait', 500], ['check', 'overlays', 0]],
        });
        const failures = [...failedChecks(steps), ...steps.filter((s) => s.op !== 'check' && s.threw).map((s) => `${s.op} threw ${s.threw}`)];
        assert(failures.length === 0, failures.join('\n'));
    },
});

// --- The doors into a page draw ----------------------------------------------
//
// A page is drawn because a definition arrived, a theme landed, the Programmer
// sent the canvas or the Preview something, the glass turned, or somebody went
// to a page. Each goes in through one entry: no draw runs inside another, a
// theme put on by the draw itself is that draw, a page drawn before its theme
// landed is drawn again when it does, and a draw ends what was on screen
// whatever it draws next.

/** The theme pages' button and gauge, and a label reading `var.x`, which registers one binding. */
const DOOR_ELEMENTS = [
    { id: 'b1', type: 'button', label: 'Go' },
    { id: 'g1', type: 'gauge', label: 'Level' },
    { id: 'l1', type: 'label', text: 'x', bindings: { show: { value: { key: 'var.x' } } } },
];

/** A theme rig's steps from `from` on that leave more than one page, or a binding twice. */
function stackedDraws(steps, from = 0) {
    return steps.slice(from).map((s, i) => [i + from, s])
        .filter(([, s]) => s.bg.length > 1 || s.nb > 1)
        .map(([i, s]) => `step ${i}: ${s.bg.length} pages, ${s.nb} bindings`);
}

/** The pages a Preview is shown with a second regular page, `main2`, to stand behind a dialog. */
const DOOR_PREVIEW_PAGES = () => [...PREVIEW_PAGES(), pinPage('main2', { elements: [pinLabel('m2')] })];

/** A theme whose button defaults differ from no theme at all. */
const DOOR_THEME = {
    id: 'late', name: 'late', variables: { panel_bg: '#101820' },
    element_defaults: { button: { bg_color: '#123456' } }, page_defaults: {},
};

Object.assign(tests, {
    async a_theme_put_on_by_a_page_draw_draws_that_page_once() {
        const got = {};
        const t1 = themeFixture('t1');
        const t2 = themeFixture('t2', { element_defaults: { button: { bg_color: '#654321' } } });
        // The Theme Studio's working copy, and a change to it that moves a control's defaults.
        await themeStudioCase(got, 'studio', async (m) => {
            m.init({ theme_id: 't1' }, t1, { elements: DOOR_ELEMENTS });
            m.init({ theme_id: 't1' }, { ...t2, id: 't1' }, { elements: DOOR_ELEMENTS });
        });
        // A running panel naming the theme in hand again after one that could not be had.
        await themeCase(got, 'live', { answers: { t1 } }, async (m) => {
            m.snapshot(); m.definition({ theme_id: 't1' }, { elements: DOOR_ELEMENTS }); await m.wait(10);
            m.definition({ theme_id: 'gone' }, { elements: DOOR_ELEMENTS }); await m.wait(10);
            m.definition({ theme_id: 't1' }, { elements: DOOR_ELEMENTS }); await m.wait(10);
        });
        const failures = [...stackedDraws(got.studio), ...stackedDraws(got.live)];
        const draws = got.studio.map((s) => s.n);
        if (JSON.stringify(draws) !== '[1,2]') failures.push(`the Theme Studio drew ${JSON.stringify(draws)} times, not once per message`);
        const live = got.live.map((s) => s.n);
        if (live[live.length - 1] - live[live.length - 3] !== 1) failures.push(`the last definition drew ${live[live.length - 1] - live[live.length - 3]} times, not once`);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_page_drawn_before_its_theme_lands_is_drawn_again_when_it_does() {
        const got = {};
        const t1 = themeFixture('t1');
        await themeCase(got, 'navigated', { answers: { t1: { after: 200, answer: t1 } } }, async (m) => {
            m.definition({ theme_id: 't1' });
            m.app.handleMessage({ type: 'ui.navigate', page_id: 'main' }); m.look();
            await m.wait(200);
        });
        const last = got.navigated[got.navigated.length - 1];
        assert(last.n === 2, `the page was drawn ${last.n} times, not again when its theme landed`);
        assert(/rgb\(18, 52, 86\)/.test(last.b[0] || ''), `the button kept its unthemed look: ${last.b[0]}`);
    },

    async a_preview_dialog_opens_over_the_page_the_preview_was_showing() {
        const ui = pinUi('pv', DOOR_PREVIEW_PAGES());
        const steps = await driveCase({
            ...PREVIEW,
            steps: [
                init(ui, { pageId: 'main2' }), ['check', 'page', 'main2'],
                // The Programmer sends the project again with the dialog chosen, as every edit does.
                ['builder', { type: 'openavc:editor-project', ui, pageId: 'dlg' }],
                ['check', 'page', 'main2'], ['check', 'stack', ['dlg']], ['check', 'rootHolds', ['m2']],
                ['nav', '$back'], ['check', 'page', 'main2'],
            ],
        });
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_theme_that_lands_after_a_dialog_opened_leaves_it_open() {
        const failures = [];
        const fetch = { '/api/themes/late': { ok: true, body: DOOR_THEME } };
        // The Programmer's Preview, shown the dialog before the theme answers.
        const preview = await driveCase({
            ...PREVIEW, fetch,
            steps: [
                init(pinUi('pv', PREVIEW_PAGES(), { settings: { theme_id: 'late' } }), { pageId: 'dlg' }), ['check', 'stack', ['dlg']],
                ['settle'], ['check', 'stack', ['dlg']], ['check', 'overlays', 1], ['check', 'rootHolds', ['h1']],
            ],
        });
        for (const why of failedChecks(preview)) failures.push(`Preview: ${why}`);
        // A running panel, the dialog opened before the theme answers.
        const live = await driveCase({
            ui: pinUi('live', NAV_PAGES(), { settings: { theme_id: 'late' } }), fetch,
            steps: [['nav', 'dlg'], ['settle'], ['check', 'stack', ['dlg']], ['check', 'overlays', 1], ['check', 'rootHolds', ['h1']]],
        });
        for (const why of failedChecks(live)) failures.push(`panel: ${why}`);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_definition_with_no_pages_ends_the_page_and_every_dialog() {
        const pageKeypad = { ...SURFACE_KEYPAD, id: 'kp2' };
        const steps = await driveCase({
            ui: pinUi('surface', [
                pinPage('home', { elements: [pageKeypad], placements: { kp2: box(1) } }),
                pinPage('dlg', { page_type: 'overlay', elements: [SURFACE_KEYPAD], placements: { kp: box(2) } }),
            ]),
            elementMap: true,
            steps: [
                ['click', '[data-element-id="kp2"] [aria-label="Key 1"]'], ['nav', 'dlg'], TYPE_ONE,
                ['set', 'uiDef', pinUi('none', [])], ['render'],
                ['check', 'stack', []], ['check', 'overlays', 0], ['check', 'controls', []],
                ['wait', 1500],
            ],
        });
        const failures = failedChecks(steps);
        const late = sentFrom(steps, 4);
        if (late.length) failures.push(`sent after the pages went: ${JSON.stringify(late)}`);
        assert(failures.length === 0, failures.join('\n'));
    },

    a_draw_asked_for_inside_a_draw_runs_after_it() {
        const app = mkApp();
        app.send = () => {};
        app.uiDef = pinUi('nested', [pinPage('home', {
            elements: [pinLabel('a', { bindings: { show: { value: { key: 'var.x' } } } }), pinLabel('b')],
            placements: { a: box(1), b: box(2) },
        })]);
        app.currentPage = 'home';
        app.snapshotReceived = true;
        // The first control drawn asks for the page again, once.
        const draw = app.renderElement.bind(app);
        let asked = false;
        app.renderElement = (def) => {
            if (!asked) { asked = true; app.renderCurrentPage(); }
            return draw(def);
        };
        try {
            app.renderCurrentPage();
            const pages = app.root.querySelectorAll(':scope > .panel-page');
            assert(pages.length === 1, `${pages.length} pages in the root, not 1`);
            const bound = app._surfaces.everyBinding().map((b) => b.elementDef?.id);
            assert(JSON.stringify(bound) === '["a"]', `bound ${JSON.stringify(bound)}, not a once`);
            const drawn = app._surfaces.everyControl().map(([id]) => id).sort();
            assert(JSON.stringify(drawn) === '["a","b"]', `controls ${JSON.stringify(drawn)}`);
            assert(pages[0].querySelectorAll('[data-element-id]').length === 2, 'the page holds both controls');
        } finally {
            app.root.textContent = '';
        }
    },

    a_draw_that_fails_leaves_the_next_one_free_to_draw() {
        const app = mkApp();
        app.send = () => {};
        app.uiDef = pinUi('fails', [pinPage('home', { elements: [pinLabel('a')], placements: { a: box(1) } })]);
        app.currentPage = 'home';
        app.snapshotReceived = true;
        // The first control drawn fails, once.
        const draw = app.renderElement.bind(app);
        let failed = false;
        app.renderElement = (def) => {
            if (!failed) { failed = true; throw new Error('a control failed to draw'); }
            return draw(def);
        };
        try {
            let threw = false;
            try { app.renderCurrentPage(); } catch (e) { threw = true; }
            assert(threw, 'the failing draw did not fail');
            app.renderCurrentPage();
            const pages = app.root.querySelectorAll(':scope > .panel-page');
            assert(pages.length === 1, `${pages.length} pages in the root after the next draw, not 1`);
            assert(pages[0].querySelector('[data-element-id="a"]'), 'the next draw did not draw the page');
        } finally {
            app.root.textContent = '';
        }
    },

    async a_page_drawn_while_a_macro_runs_draws_its_busy_buttons_and_its_step() {
        const steps = await driveCase({
            ui: RUN_PAGES(),
            steps: [
                M1_STARTED(3), M1_STEP('Warming up', 0, 3),
                // A page gone to while it runs.
                ['nav', 'main'], ['check', 'busy', 'b_run', 'm1'], ['check', 'shows', 'p_run', 'Warming up'],
                // A dialog opened over it while it runs.
                ['nav', 'dlg'], ['check', 'busy', 'd_run', 'm1'], ['check', 'overlayShows', 'd_prog', 'Warming up'],
                ['check', 'busy', 'b_run', 'm1'],
                // The page drawn again while it runs (a save, a theme that lands).
                ['render'], ['check', 'busy', 'b_run', 'm1'], ['check', 'shows', 'p_run', 'Warming up'],
                // It ends, and a page drawn after it is not busy.
                M1_ENDED, ['check', 'busy', 'b_run', null], ['check', 'shows', 'p_run', 'Ready'],
                ['render'], ['check', 'busy', 'b_run', null], ['check', 'shows', 'p_run', 'Ready'],
                // A run whose steps have not reported yet reads its first step.
                M1_STARTED(2), ['render'], ['check', 'busy', 'b_run', 'm1'], ['check', 'shows', 'p_run', 'Step 1 of 2'],
            ],
        });
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_dropped_connection_marks_no_run_it_can_no_longer_hear_end() {
        const steps = await driveCase({
            ui: RUN_PAGES(),
            steps: [
                ['nav', 'main'], M1_STARTED(3), M1_STEP('Warming up', 0, 3), ['check', 'busy', 'b_run', 'm1'],
                // The socket drops: the run may end while the panel is away,
                // and its end would reach nobody.
                ['drop'], ['check', 'busy', 'b_run', null], ['check', 'shows', 'p_run', 'Ready'],
                // The page drawn again when it connects: still not busy.
                ['render'], ['check', 'busy', 'b_run', null], ['check', 'shows', 'p_run', 'Ready'],
                // A run that starts once it is back is drawn, and ends.
                M1_STARTED(2), ['check', 'busy', 'b_run', 'm1'],
                M1_ENDED, ['check', 'busy', 'b_run', null], ['check', 'shows', 'p_run', 'Ready'],
            ],
        });
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_panel_that_connects_mid_run_draws_the_run_and_counts_it_to_its_end() {
        const steps = await driveCase({
            ui: RUN_PAGES(),
            steps: [
                // Told of the run before the page is drawn, and after.
                M1_RUNNING(1, 'Warming up'),
                ['nav', 'main'], ['check', 'busy', 'b_run', 'm1'], ['check', 'shows', 'p_run', 'Warming up'],
                // The run goes on as any other, and its end is its end.
                M1_STEP('Lights', 1, 3), ['check', 'shows', 'p_run', 'Lights'],
                M1_ENDED, ['check', 'busy', 'b_run', null], ['check', 'shows', 'p_run', 'Ready'],
                // Reconnected mid-run, with a second run beside the first:
                // busy again at once, until both have ended.
                M1_STARTED(3), ['drop'], ['check', 'busy', 'b_run', null],
                M1_RUNNING(2, ''), ['check', 'busy', 'b_run', 'm1'], ['check', 'shows', 'p_run', 'Step 1 of 3'],
                M1_ENDED, ['check', 'busy', 'b_run', 'm1'],
                M1_ENDED, ['check', 'busy', 'b_run', null], ['check', 'shows', 'p_run', 'Ready'],
            ],
        });
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },
});

/** The macro pages, and a dialog holding a button that runs m1 and m1's progress line. */
const RUN_PAGES = () => pinUi('runs', [
    ...MACRO_PAGES().pages,
    pinPage('dlg', {
        page_type: 'overlay',
        elements: [
            { id: 'd_run', type: 'button', label: 'Run', bindings: { do: { press: [{ action: 'macro', macro: 'm1' }] } } },
            { id: 'd_prog', type: 'label', text: '', bindings: { show: { value: { source: 'macro_progress', macro: 'm1', idle_text: 'Idle' } } } },
        ],
        placements: { d_run: box(2), d_prog: box(40) },
    }),
]);
const M1_STARTED = (total) => ['msg', { type: 'macro.started', macro_id: 'm1', total_steps: total }];
const M1_STEP = (description, index, total) => ['msg', { type: 'macro.progress', macro_id: 'm1', description, step_index: index, total_steps: total }];
const M1_ENDED = ['msg', { type: 'macro.completed', macro_id: 'm1' }];
const M1_RUNNING = (count, description) => ['msg', { type: 'macro.running', macro_id: 'm1', name: 'M1', count, description, step_index: 0, total_steps: 3 }];

// --- A redraw keeps the dialogs open over it ---------------------------------
//
// The project comes again (a save, every reconnect) while a page is up: the
// page on screen is drawn again where it stands, with no exit or entry
// transition and no control animating in again, and each dialog or sidebar
// that was open is opened again over it, in order and at once, while its page
// is still there and still opens over the page. A digit half typed on a
// dialog's keypad is not kept.

/** NAV_PAGES with its Page Navs, the page transition and the entry animation on, as saved (`tag`). */
const keptUi = (tag, pages = NAV_PAGES()) => pinUi(tag, pages, {
    master_elements: NAV_MASTERS,
    settings: { page_transition: 'slide', page_transition_duration: 300, element_entry: 'fade' },
});
/** The project arriving from the server, as a save and every reconnect send it. */
const arrives = (ui) => ['msg', { type: 'ui.definition', ui }];
/** A running panel whose first definition has drawn, gone to `page`, with `open` opened over it. */
const keptCase = (steps, { page = 'home', open = ['dlg', 'side'], ui = keptUi('first'), ...extra } = {}) => ({
    ui, draw: false, fetch: {}, raf: 'queued',
    steps: [
        arrives(ui), ['settle'], ['wait', 1000],
        ...(page === 'home' ? [] : [['nav', page], ['wait', 1000]]),
        ...open.map((id) => ['nav', id]), ['raf'],
        ...steps,
    ],
    ...extra,
});
/** NAV_PAGES with the dialog showing a second label, `d2`: a save that changed it. */
const NAV_PAGES_EDITED = () => NAV_PAGES().map((p) => (p.id === 'dlg'
    ? { ...p, elements: [...p.elements, pinLabel('d2')], layouts: [{ ...p.layouts[0], placements: { ...p.layouts[0].placements, d2: box(50) } }] }
    : p));
/** NAV_PAGES without the pages named, and with those named in `retyped` made regular pages. */
const navPagesWithout = (gone, retyped = []) => NAV_PAGES()
    .filter((p) => !gone.includes(p.id))
    .map((p) => (retyped.includes(p.id) ? { ...p, page_type: 'page' } : p));

Object.assign(tests, {
    async a_saved_project_keeps_each_open_dialog_open_in_order() {
        const steps = await driveCase(keptCase([
            arrives(keptUi('second', NAV_PAGES_EDITED())),
            ['check', 'stack', ['dlg', 'side']], ['check', 'overlays', 2], ['check', 'openAtOnce'],
            ['check', 'page', 'home'],
            // Drawn from what was saved, the Page Navs lit for what is open.
            ['check', 'overlayShows', 'd2', 'd2'], ['check', 'navLit', 'mn_dlg', true], ['check', 'navLit', 'mn_side', true],
            ['check', 'navLit', 'mn_home', true],
            // The newest goes first, as before the save.
            ['nav', '$back'], ['check', 'stack', ['dlg']], ['check', 'navLit', 'mn_side', false],
        ]));
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_reconnect_keeps_each_open_dialog_open() {
        const steps = await driveCase(keptCase([
            ['drop'], ['connection', true],
            ['msg', { type: 'state.snapshot', state: { 'var.x': 7 } }],
            arrives(keptUi('again')),
            ['check', 'stack', ['dlg', 'side']], ['check', 'overlays', 2], ['check', 'openAtOnce'],
            ['check', 'overlayShows', 'd1', '7'],
        ]));
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_saved_project_redraws_the_page_on_screen_without_its_transition() {
        const steps = await driveCase(keptCase([
            arrives(keptUi('second')), ['check', 'stillPage'], ['wait', 1000], ['check', 'stillPage'],
            // With no dialog open too.
            ['dismissAll'], arrives(keptUi('third')), ['check', 'stillPage'], ['wait', 1000], ['check', 'stillPage'],
            // Going to another page still runs the transition.
            ['nav', 'main'], ['check', 'stillPage', false],
        ]));
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_dialog_whose_page_went_or_no_longer_opens_over_is_not_reopened() {
        const failures = [];
        const saves = {
            sidebar_deleted: [navPagesWithout(['side']), ['dlg']],
            dialog_made_a_page: [navPagesWithout([], ['dlg']), ['side']],
            both: [navPagesWithout(['side'], ['dlg']), []],
        };
        for (const [name, [pages, stack]] of Object.entries(saves)) {
            const steps = await driveCase(keptCase([
                arrives(keptUi(name, pages)), ['check', 'stack', stack], ['check', 'overlays', stack.length],
                ['check', 'page', 'home'],
            ]));
            for (const why of failedChecks(steps)) failures.push(`${name}: ${why}`);
        }
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_dialog_stays_open_over_the_page_standing_in_for_one_deleted() {
        const steps = await driveCase(keptCase([
            arrives(keptUi('second', navPagesWithout(['main']))),
            ['check', 'page', 'home'], ['check', 'stack', ['dlg']], ['check', 'overlays', 1], ['check', 'openAtOnce'],
            // Another page than the one on screen: it arrives the way a page change does.
            ['check', 'stillPage', false],
        ], { page: 'main', open: ['dlg'] }));
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_half_typed_entry_on_a_kept_dialog_is_not_sent() {
        const ui = pinUi('surface', [
            pinPage('home', { elements: [pinLabel('h1')] }),
            pinPage('dlg', { page_type: 'overlay', elements: [SURFACE_KEYPAD], placements: { kp: box(2) } }),
        ]);
        const steps = await driveCase(keptCase([
            TYPE_ONE, arrives({ ...ui, tag: 'second' }), ['wait', 1500],
            ['check', 'stack', ['dlg']],
            // The dialog opened again sends what is typed on it.
            TYPE_ONE, ['wait', 1500],
        ], { ui, open: ['dlg'] }));
        const failures = failedChecks(steps);
        const at = steps.findIndex((s) => s.op === 'msg' && s.x && s.x.ui === 'second');
        const sent = sentFrom(steps, at).filter((f) => f.type === 'ui.submit').map((f) => f.value);
        if (JSON.stringify(sent) !== '["1"]') failures.push(`after the save the keypad sent ${JSON.stringify(sent)}, not only the digit typed on the dialog opened again`);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_dialog_opened_again_is_open_before_any_style_in_it_is_read() {
        // A Container reads its border off the cascade once it is on the
        // document; a box whose style resolves before it is `active` runs
        // its animation in when `active` lands.
        const pages = NAV_PAGES().map((p) => (p.id === 'dlg'
            ? { ...p, elements: [{ id: 'grp', type: 'group', label: 'Box' }, pinLabel('in_grp', { parent: 'grp' })],
                layouts: [{ ...p.layouts[0], placements: { grp: box(5), in_grp: box(10) } }] }
            : p));
        const own = window.getComputedStyle;
        window.getComputedStyle = function (el, ...rest) {
            const box = el && el.closest ? el.closest('.panel-overlay') : null;
            if (box && !box.classList.contains('active')) STYLE_READ_BEFORE_OPEN.add(box);
            return own.call(this, el, ...rest);
        };
        let steps;
        try {
            steps = await driveCase(keptCase([
                arrives(keptUi('second', pages)),
                ['check', 'stack', ['dlg']], ['check', 'overlayShows', 'in_grp', 'in_grp'], ['check', 'openBeforeStyleRead'],
            ], { ui: keptUi('first', pages), open: ['dlg'] }));
        } finally {
            window.getComputedStyle = own;
        }
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_turn_of_the_glass_keeps_each_open_dialog_open() {
        const kept = [['check', 'stack', ['dlg', 'side']], ['check', 'overlays', 2], ['check', 'openAtOnce'], ['check', 'stillPage']];
        const steps = await driveCase(keptCase([
            ['viewport', ...PORTRAIT, ['resize']], ...kept,
            ['viewport', 1280, 800, ['orientationchange']], ...kept,
        ]));
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_changed_ui_file_redraws_an_open_dialog_running_it() {
        const pages = NAV_PAGES().map((p) => (p.id === 'dlg'
            ? { ...p, elements: [...p.elements, customEl('c1')], layouts: [{ ...p.layouts[0], placements: { ...p.layouts[0].placements, c1: box(40) } }] }
            : p));
        const steps = await driveCase(keptCase([
            ['msg', { type: 'ui.files', version: 2 }],
            ['check', 'stack', ['dlg']], ['check', 'openAtOnce'], ['check', 'frameLoads', '.panel-overlay [data-element-id="c1"]', 'v=2'],
        ], { ui: keptUi('dialog files', pages), open: ['dlg'] }));
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },

    async a_changed_ui_file_keeps_each_open_dialog_open() {
        const pages = NAV_PAGES().map((p) => (p.id === 'home' ? { ...p, elements: [...p.elements, customEl('c1')] } : p));
        const steps = await driveCase(keptCase([
            ['msg', { type: 'ui.files', version: 2 }],
            ['check', 'stack', ['dlg', 'side']], ['check', 'overlays', 2], ['check', 'openAtOnce'], ['check', 'stillPage'],
        ], { ui: keptUi('files', pages) }));
        const failures = failedChecks(steps);
        assert(failures.length === 0, failures.join('\n'));
    },
});

// --- Layout: which arrangement draws, and where each element goes -----------

const LAY_ELEMENTS = ['a', 'b', 'c', 'h1', 'h2'].map((id) => pinLabel(id));
/** One page `p` of five labels, in `layouts` (anything, as the project holds it). */
const layoutCase = (layouts, extra = {}) => {
    const { pageExtra, elements, ...rest } = extra;
    return { ui: pinUi('lay', [{ id: 'p', name: 'p', elements: elements || LAY_ELEMENTS, layouts, ...pageExtra }]), ...rest };
};
const landscape = (placements, extra) => ({ id: 'L', orientation: 'landscape', primary: true, placements, hidden: [], ...extra });
const portrait = (placements, extra) => ({ id: 'P', orientation: 'portrait', placements, hidden: [], ...extra });
const PORTRAIT = [800, 1280];

/** Master labels, one per way a master can carry its boxes. */
const MASTER_BOXES = [
    ['both', { landscape: box(1), portrait: box(2) }],
    ['land_only', { landscape: box(3) }],
    ['port_only', { portrait: box(4) }],
    ['first_key', { wide: box(5), tall: box(6) }],
    ['falsy_land', { landscape: null, portrait: box(7) }],
    ['empty', {}],
    ['absent', '=undefined'],
    ['null', null],
];
const boxMasters = () => MASTER_BOXES.map(([id, placements]) => pinLabel(`m_${id}`, { pages: '*', placements }));
/** A custom page draws no page elements, so what is left drawn is the last master's orientation. */
const orientationOf = MASTER_BOXES.flatMap(([id, placements]) => [
    ['edit', 'master_elements', [pinLabel(`m_${id}`, { pages: '*', placements })]], ['render'],
]);
const tileWall = (id, placements) => ({
    id, type: 'matrix', matrix_style: 'tiles', pages: '*', placements,
    matrix_config: { sources: [{ value: 1, label: 'Laptop' }], destinations: Array.from({ length: 8 }, (_, i) => ({ value: i + 1, label: `D${i + 1}` })) },
});

/** Labels with every kind of aspect_lock, and every kind of odd placement. */
const LOCKS = [['n15', 1.5], ['s2', '2'], ['zero', 0], ['neg', -1], ['abc', 'abc'], ['nan', '=NaN'],
    ['nul', null], ['inf', '=Infinity'], ['lead', '1.5x'], ['tiny', '0.001']];
const lockElements = () => [
    ...LOCKS.map(([id, lock]) => pinLabel(`k_${id}`, { aspect_lock: lock })),
    pinLabel('k_absent'),
    pinLabel('k_class', { aspect_lock: 2, css_class: 'mine  other' }),
    pinLabel('u_class', { css_class: 'mine' }),
    pinLabel('p_str'), pinLabel('p_nan'), pinLabel('p_missing'), pinLabel('p_null'), pinLabel('p_partial'), pinLabel('p_big'),
    pinLabel('p_locked', { aspect_lock: 2 }),
];
const lockPlacements = () => {
    const out = {};
    for (const [id] of LOCKS) out[`k_${id}`] = { x: 10, y: 10, w: 20, h: 20 };
    Object.assign(out, {
        k_absent: { x: 10, y: 10, w: 20, h: 20 }, k_class: { x: 1, y: 2, w: 3, h: 4 }, u_class: { x: 5, y: 6, w: 7, h: 8 },
        p_str: { x: '10', y: '12.5%', w: 'abc', h: null }, p_nan: { x: '=NaN', y: '=Infinity', w: -5, h: 0 },
        p_null: null, p_partial: { x: 50 }, p_big: { x: 150, y: -20, w: 200, h: 300 }, p_locked: { x: '5' },
    });
    return out;
};

/** A page of containers: nested, an orphan, a duplicate id, two parent cycles, hidden ones, broken entries. */
const TREE_ELEMENTS = () => [
    { id: 'early', type: 'label', text: 'early', parent: 'box2' },
    { id: 'box', type: 'group', label: 'Box' },
    pinLabel('c1', { parent: 'box' }),
    { id: 'inner', type: 'group', label: 'Inner', parent: 'box' },
    pinLabel('c3', { parent: 'inner' }),
    pinLabel('orphan', { parent: 'ghost' }),
    pinLabel('c1', { text: 'duplicate', parent: '' }),
    pinLabel('x1', { parent: 'x2' }), pinLabel('x2', { parent: 'x1' }),
    pinLabel('self', { parent: 'self' }),
    { id: 'hbox', type: 'group', label: 'Hidden' }, pinLabel('hc', { parent: 'hbox' }),
    { id: 'shown', type: 'group', label: 'Shown' }, pinLabel('hchild', { parent: 'shown' }),
    null, { type: 'label', text: 'no id' }, { id: '', type: 'label' },
    { id: 'bad', type: 'nope' }, pinLabel('bc', { parent: 'bad' }),
    { id: 'box2', type: 'group', label: 'Box 2' },
    pinLabel('c4', { parent: 'box' }),
];
const TREE_PLACEMENTS = {
    box: box(10), c1: box(1), inner: box(20), c3: box(2), orphan: box(30), x1: box(3), x2: box(4), self: box(5),
    hbox: box(40), hc: box(6), shown: box(50), hchild: box(7), bad: box(8), bc: box(9), box2: box(60), early: box(11), c4: box(12),
};

/** Labels, and a container with a child, for the entry animations. */
const entryCase = (settings, extra) => ({
    ui: pinUi('entry', [pinPage('p', {
        elements: [pinLabel('a'), pinLabel('b'), { id: 'g', type: 'group', label: 'G' }, pinLabel('gc', { parent: 'g' })],
        placements: { a: box(1), b: box(2), g: box(3), gc: box(4) },
    }), pinPage('q', { elements: [pinLabel('qa')] })], { settings, master_elements: [pinLabel('m', { pages: '*' })] }),
    steps: [['wait', 0], ['wait', 29], ['wait', 1], ['wait', 30], ['wait', 30], ['wait', 100]],
    ...extra,
});

/** An aspect-locked label and one that is not, and a container holding a locked child, for the entry animations. */
const lockedEntryCase = (settings) => ({
    ui: pinUi('entry', [pinPage('p', {
        elements: [pinLabel('free'), pinLabel('lk', { aspect_lock: 1 }), { id: 'g', type: 'group', label: 'G' }, pinLabel('glk', { parent: 'g', aspect_lock: 2 })],
        placements: { free: box(1), lk: box(2), g: box(3), glk: box(4) },
    })], { settings }),
    steps: [['wait', 0], ['wait', 30], ['wait', 30], ['wait', 100]],
});

/** Containers framed every way a border can reach them. */
const FRAME_CSS = '[data-element-id="ss"] { border: 3px dashed rgb(1, 2, 3); } '
    + '[data-element-id="sw"] { border-width: 2px; } '
    + '[data-element-id="szero"] { border: 0px solid rgb(9, 9, 9); } '
    + '[data-element-id="sfrac"] { border: 1.5px solid rgb(4, 5, 6); }';
const framed = (id, extra) => [{ id, type: 'group', label: id, ...extra }, pinLabel(`${id}_in`, { parent: id })];

const placementsMsg = (placements) => ['builder', { type: 'openavc:editor-placements', placements }];
const liveCase = (extra) => ({
    listen: true,
    ui: pinUi('live', [pinPage('p', {
        elements: [pinLabel('a'), pinLabel('lk', { aspect_lock: 2 }), pinLabel('q"x'), pinLabel('1st'), pinLabel('a b'),
            { id: 'g', type: 'group', label: 'G' }, pinLabel('gc', { parent: 'g' }), pinLabel('0')],
        placements: { a: box(1), lk: box(2), 'q"x': box(3), '1st': box(4), 'a b': box(5), g: box(6), gc: box(7), 0: box(8) },
    })]),
    steps: [
        placementsMsg({ a: { x: 1, y: 2, w: 3, h: 4 }, lk: { x: 5, y: 6, w: 7, h: 8 } }),
        placementsMsg({ a: null, gc: { x: 'abc', y: '5', w: null, h: '=NaN' }, zz: { x: 1 } }),
        placementsMsg({ 'q"x': { x: 9 }, '1st': { y: 9 }, 'a b': { w: 9 } }),
        placementsMsg({ zz: { x: 1 }, a: { x: 33 } }),
        placementsMsg('x'), placementsMsg(null), placementsMsg(5), placementsMsg([]), placementsMsg([{ x: 3 }]),
        placementsMsg({ a: 0 }), placementsMsg({ a: 'str' }), ['builder', { type: 'openavc:editor-placements' }],
        ['render'],
    ],
    ...extra,
});

const snapPage = (snap) => ['edit', 'pages.0.snap', snap];
const SNAPS = [{ x: 10, y: 20 }, { x: '5', y: '2.5' }, '=undefined', {}, { x: 0, y: 5 }, { x: 5, y: -1 },
    { x: 'abc', y: 'def' }, { x: '=NaN', y: 4 }, { x: '=Infinity', y: 5 }, { x: 1e-9, y: '7%' }, null];

const ORIENTED_UI = () => pinUi('oriented', [{
    id: 'p', name: 'p', elements: [pinLabel('a'), pinLabel('b')],
    layouts: [landscape({ a: box(1), b: box(2) }), portrait({ a: box(3) }, { inherits: 'L', hidden: ['b'] })],
}]);

const LAYOUT_CASES = {
    // Which arrangement: none, the primary, the one for this way round, the
    // first when none is primary; inherits folded base first with the chosen
    // one winning and hidden added up along the way; a cycle, a name that
    // matches nothing, entries that are not layouts at all.
    select_no_layouts: layoutCase('=undefined'),
    select_layouts_not_a_list: layoutCase('landscape'),
    select_empty_list: layoutCase([]),
    select_primary_in_portrait: layoutCase([landscape({ a: box(1) })], { viewport: PORTRAIT }),
    select_by_orientation: layoutCase([landscape({ a: box(1), b: box(1) }), portrait({ a: box(2) })], {
        viewport: PORTRAIT, steps: [['viewport', 1280, 800], ['render'], ['viewport', 1000, 1000], ['render']],
    }),
    select_no_primary: layoutCase([portrait({ a: box(3) }, { id: 'x' }), portrait({ a: box(4) }, { id: 'y' })]),
    select_primary_not_first: layoutCase([portrait({ a: box(3) }, { id: 'x' }), { id: 'y', primary: true, placements: { a: box(5) } }]),
    select_inherits_chain: layoutCase([
        landscape({ a: box(1), b: box(1), c: box(1) }, { id: 'R', hidden: ['h1'] }),
        { id: 'M', orientation: 'square', inherits: 'R', placements: { b: box(2) }, hidden: ['h2'] },
        portrait({ c: box(3) }, { inherits: 'M', hidden: '=undefined' }),
    ], { viewport: PORTRAIT, steps: [['viewport', 1280, 800], ['render']] }),
    select_inherits_cycle: layoutCase([
        portrait({ a: box(3) }, { inherits: 'M' }),
        { id: 'M', orientation: 'square', inherits: 'P', placements: { a: box(2), b: box(2) }, hidden: ['h1'] },
    ], { viewport: PORTRAIT }),
    select_inherits_itself: layoutCase([portrait({ a: box(3) }, { inherits: 'P' })], { viewport: PORTRAIT }),
    select_inherits_nothing: layoutCase([landscape({ b: box(1) }), portrait({ a: box(3) }, { inherits: 'ghost' })], { viewport: PORTRAIT }),
    select_null_entries: layoutCase([null, landscape({ a: box(6), b: box(6) }), null, portrait({ a: box(7) }, { inherits: 'L' })], {
        viewport: PORTRAIT, steps: [['viewport', 1280, 800], ['render']],
    }),
    select_only_nulls: layoutCase([null, null]),
    // A window that reports no size reads the document's box instead.
    select_window_size_from_the_document: layoutCase([landscape({ a: box(1) }), portrait({ a: box(2) })], {
        viewport: [0, 0],
        steps: [['client', 600, 900], ['render'], ['client', 900, 600], ['render'], ['viewport', 0, 500], ['render']],
    }),
    // visible_when on an aspect-locked element hides the box that places it.
    visible_when_on_a_locked_element: {
        ui: pinUi('vw', [pinPage('p', {
            elements: [pinLabel('lk', { aspect_lock: 2, bindings: { show: { visible_when: { key: 'var.show', operator: 'eq', value: true } } } }),
                pinLabel('free', { bindings: { show: { visible_when: { key: 'var.show', operator: 'eq', value: true } } } })],
            placements: { lk: box(1), free: box(30) },
        })]),
        state: { 'var.show': false },
        steps: [['state', { 'var.show': true }], ['state', { 'var.show': false }]],
    },
    // A window that reports no width is portrait as soon as it has a height.
    select_zero_viewport: layoutCase([landscape({ a: box(1) }), portrait({ a: box(2) })], {
        viewport: [0, 800], steps: [['viewport', 0, 0], ['render'], ['viewport', 800, 0], ['render']],
    }),
    select_bare_layout: layoutCase([{ id: 'L', orientation: 'landscape' }]),
    select_hidden_as_text: layoutCase([landscape({ a: box(1) }, { hidden: 'ab' })], { elements: [pinLabel('a'), pinLabel('b'), pinLabel('ab')] }),
    // An overlay's own arrangement decides what is drawn next too.
    select_overlay_arrangement: {
        ui: pinUi('lay', [pinPage('p', { elements: [pinLabel('a')] }), {
            id: 'o', name: 'o', page_type: 'overlay', elements: [pinLabel('oa')],
            layouts: [landscape({ oa: box(1) }), portrait({ oa: box(2) })],
        }]),
        viewport: PORTRAIT,
        steps: [['nav', 'o'], ['dismiss'], ['viewport', 1280, 800], ['nav', 'o']],
    },

    // A master element's box for this way round, then the landscape box, the
    // portrait one, the first one it has, or the whole page.
    masters_in_landscape: { ui: pinUi('masters', [pinPage('p', { elements: [pinLabel('own')] })], { master_elements: boxMasters() }) },
    masters_in_portrait: { ui: pinUi('masters', [pinPage('p', { elements: [pinLabel('own')] })], { master_elements: boxMasters() }), viewport: PORTRAIT },
    masters_orientation_in_landscape: { ui: pinUi('masters', [pinPage('cp', { render_mode: 'custom', custom_file: 'page.html' })]), steps: orientationOf },
    masters_orientation_in_portrait: { ui: pinUi('masters', [pinPage('cp', { render_mode: 'custom', custom_file: 'page.html' })]), viewport: PORTRAIT, steps: orientationOf },
    masters_tile_walls_take_their_box_shape: {
        ui: pinUi('walls', [pinPage('p')], { master_elements: [tileWall('w_both', { landscape: box(1), portrait: box(2) }), tileWall('w_port', { portrait: box(3) })] }),
        steps: [['viewport', ...PORTRAIT], ['render']],
    },

    // The placement path: an aspect-locked element sits in a placement box
    // that holds the position; anything else is placed itself; coordinates
    // that are not numbers fall to 0, 0, 100, 100; the author's classes land
    // on the element.
    placement_and_aspect_locks: {
        ui: pinUi('locks', [pinPage('p', { elements: lockElements(), placements: lockPlacements() })], {
            master_elements: [
                { type: 'label', text: 'anonymous', pages: '*', aspect_lock: 2, placements: { landscape: box(1) } },
                pinLabel('m_locked', { pages: '*', aspect_lock: '0.5', css_class: 'brand', placements: { landscape: box(2) } }),
            ],
        }),
    },

    // Containers: children are placed inside the container and are
    // percentages of it; an orphan draws on the page; an id listed twice draws
    // once; parent cycles draw nothing; a hidden container takes its children
    // with it; broken entries are passed over.
    containers_and_children: {
        ui: pinUi('tree', [{ id: 'p', name: 'p', elements: TREE_ELEMENTS(), layouts: [landscape(TREE_PLACEMENTS, { hidden: ['hbox', 'hchild'] })] }]),
    },
    containers_elements_not_a_list: { ui: pinUi('tree', [{ id: 'p', name: 'p', elements: { a: 1 }, layouts: [] }]) },

    // Entry animations: every element starts transparent and gets its class
    // in turn, children before their container; masters and the design canvas never animate.
    entry_fade: entryCase({ element_entry: 'fade' }),
    entry_stagger_zoom: entryCase({ element_entry: 'stagger', element_stagger_style: 'zoom', element_stagger_ms: 50 }),
    entry_stagger_default_style: entryCase({ element_entry: 'stagger' }),
    entry_none: entryCase({ element_entry: 'none', element_stagger_ms: 50 }),
    entry_zero_ms: entryCase({ element_entry: 'fade', element_stagger_ms: 0 }),
    entry_on_the_design_canvas: entryCase({ element_entry: 'fade' }, { edit: true }),
    entry_redrawn_midway: entryCase({ element_entry: 'slide' }, { steps: [['wait', 30], ['render'], ['wait', 30], ['nav', 'q'], ['wait', 100]] }),

    // A container's coordinate space is its whole box: an inline border
    // becomes an outline, a stylesheet border is asked for and converted too,
    // no border leaves it alone, and a leaf keeps its border.
    coordinate_spaces: {
        css: FRAME_CSS,
        ui: pinUi('frames', [pinPage('p', {
            elements: [
                ...framed('ib', { style: { border_width: 0.2, border_color: '#123456', border_style: 'dashed' } }),
                ...framed('iw', { style: { border_width: 0.1 } }),
                ...framed('ss'), ...framed('sw'), ...framed('szero'), ...framed('sfrac'), ...framed('plain'),
                ...framed('zero', { style: { border_width: 0 } }),
                pinLabel('leaf', { style: { border_width: 0.2, border_color: '#00ff00' } }),
            ],
        })]),
    },
    coordinate_spaces_in_an_overlay: {
        css: FRAME_CSS,
        ui: pinUi('frames', [pinPage('p'), { id: 'o', name: 'o', page_type: 'overlay', layouts: [],
            elements: [...framed('ss'), ...framed('ib', { style: { border_width: 0.2, border_color: '#123456' } })] }]),
        steps: [['nav', 'o']],
    },

    // A drag on the design canvas moves the nodes that are there: the
    // placement box of a locked element, the element otherwise, ids with
    // characters a selector has to escape; anything that is not a set of
    // boxes moves nothing, and the Preview moves nothing at all.
    live_placements_on_the_canvas: liveCase({ edit: true }),
    live_placements_in_the_preview: liveCase({ url: '/panel?preview=1', framed: true }),

    // The type scale pinned to a vmin, and handed back.
    vmin_override: {
        draw: false,
        steps: [['vmin', '8'], ['vmin', 'abc'], ['vmin', '0'], ['vmin', '-3'], ['vmin', ''], ['vmin', 8], ['vmin', '12.5px'],
            ['vmin', null], ['vmin', 6], ['vmin', '=undefined'], ['vmin', 'Infinity'], ['vmin', '=NaN'], ['vmin', 0.5]],
    },
    vmin_from_the_address: { draw: false, url: '/panel?vmin=9' },
    vmin_from_the_address_not_a_number: { draw: false, url: '/panel?vmin=abc' },
    vmin_from_the_address_zero: { draw: false, url: '/panel?vmin=0' },

    // The snap ruler on the design canvas: the page's increment, the old
    // 12 by 8 grid when it has none, nothing for a step that is not above
    // zero; off when the Builder says so; never in a Preview or on a custom page.
    snap_ruler_on_the_canvas: {
        edit: true, listen: true,
        ui: pinUi('snap', [pinPage('p', { elements: [pinLabel('a')] })]),
        steps: [
            ...SNAPS.flatMap((s) => [snapPage(s), ['render']]),
            ['builder', { type: 'openavc:editor-project', ui: pinUi('snap', [pinPage('p', { snap: { x: 20, y: 25 } })]), showGrid: false }],
            ['builder', { type: 'openavc:editor-project', ui: pinUi('snap', [pinPage('p', { snap: { x: 20, y: 25 } })]), showGrid: 'yes' }],
            ['builder', { type: 'openavc:editor-project', ui: pinUi('snap', [pinPage('p', { snap: { x: 20, y: 25 } })]), showGrid: true }],
            ['builder', { type: 'openavc:editor-project', ui: pinUi('snap', [pinPage('cp', { render_mode: 'custom', custom_file: 'page.html', snap: { x: 20, y: 25 } })]) }],
        ],
    },
    snap_ruler_not_in_the_preview: { ui: pinUi('snap', [pinPage('p', { snap: { x: 10, y: 10 } })]) },

    // Turning the glass round redraws once, into the other arrangement; a
    // resize that keeps the orientation redraws nothing; the listener is set
    // up once however many definitions arrive.
    viewport_turns: {
        edit: true, listen: true,
        steps: [
            ['builder', { type: 'openavc:editor-init', ui: ORIENTED_UI() }],
            ['builder', { type: 'openavc:editor-project', ui: ORIENTED_UI() }],
            ['viewport', 1000, 800, ['resize']],
            ['viewport', 800, 1000, ['orientationchange']], ['viewport', 800, 1000, ['resize']],
            ['viewport', 800, 1200, ['resize', 'orientationchange']],
            ['viewport', 1280, 800, ['resize']], ['viewport', 1280, 800, ['orientationchange']],
            ['set', 'uiDef', null], ['viewport', 800, 1280, ['resize']], ['viewport', 1280, 800, ['resize']],
        ],
    },
    viewport_listener_from_the_server: {
        ui: ORIENTED_UI(), draw: false,
        steps: [
            ['msg', { type: 'ui.definition', ui: ORIENTED_UI() }], ['wait', 1000], ['msg', { type: 'ui.definition', ui: ORIENTED_UI() }],
            ['viewport', ...PORTRAIT, ['resize']], ['viewport', ...PORTRAIT, ['resize']],
        ],
    },

    // An id listed twice draws its first copy, and a script's override of
    // that id lands on the copy that was drawn.
    duplicate_id_takes_the_override: {
        ui: pinUi('dup', [pinPage('p', {
            elements: [{ id: 'c1', type: 'button', label: 'first' }, pinLabel('other'), { id: 'c1', type: 'button', label: 'second' }],
            placements: { c1: box(1), other: box(20) },
        })]),
        steps: [['state', { 'ui.c1.bg_color': '#ff0000' }], ['state', { 'ui.c1.label': 'Scripted' }], ['state', { 'ui.c1.bg_color': null }]],
    },
    // Under an entry animation an aspect-locked element's placement box is
    // what starts transparent and takes the class, not the element inside it.
    entry_fade_aspect_locked: lockedEntryCase({ element_entry: 'fade' }),
    entry_stagger_aspect_locked: lockedEntryCase({ element_entry: 'stagger' }),
};

Object.assign(tests, {
    async layout_places_elements_as_today() {
        const got = await driveCases({}, LAYOUT_CASES);
        comparePins('layout', got, LAYOUT_PINS.layout);
    },
});

// --- The Builder link: what the Programmer's frames take and send -----------

const LINK_PAGES = () => [
    pinPage('home', {
        elements: [pinLabel('h1', { bindings: { show: { value: { key: 'var.demo' } } } }), { id: 'btn', type: 'button', label: 'Press' }],
        placements: { h1: box(1), btn: box(30) },
    }),
    pinPage('main', { elements: [pinLabel('m1')] }),
    pinPage('dlg', { page_type: 'overlay', elements: [pinLabel('d1')] }),
];
const linkUi = (tag, extra) => pinUi(tag, LINK_PAGES(), extra);
const CANVAS = { url: '/panel?edit=1', framed: true, listen: true };
const PREVIEWED = { url: '/panel?preview=1', framed: true, listen: true };
const from = (data, source, origin) => {
    const f = {};
    if (source !== undefined) f.source = source;
    if (origin !== undefined) f.origin = origin;
    return ['builder', data, f];
};
const take = (more) => ['builder', { type: 'openavc:editor-init', ui: linkUi('taken'), pageId: 'home', ...more }];
const RESOLVED = (ui) => ({ '/api/ui/resolved': { ok: true, body: { ui } } });
const TEXT_CSS = '[data-element-id="t1"] { font-size: 21px; } [data-element-id="t2"] { font-size: 7px; }';
const textUi = () => pinUi('text', [pinPage('home', {
    elements: [pinLabel('t1'), pinLabel('t2', { style: { font_size: 2 } }), { id: 'tb', type: 'button', label: 'Go', style: { font_size: 1.5 } },
        pinLabel('t3', { bindings: { show: { value: { key: 'var.words' } } } })],
    placements: { t1: box(1), t2: box(2), tb: box(3), t3: box(4) },
})]);
const opened = (url, isFramed) => ({ url, framed: isFramed, draw: false });
const pageVmin = (vmin) => ['builder', { type: 'openavc:editor-page', vmin }];
const VMIN_HANDED_BACK = [take(), pageVmin(8), pageVmin(null), pageVmin(8), pageVmin('=undefined'), ['builder', { type: 'openavc:editor-page' }]];

const BUILDER_LINK_CASES = {
    // Who may speak to the panel: the parent window, on the panel's own
    // origin, with a message that is an object of a type it knows. Each
    // refusal does nothing at all, and reads no further than it has to.
    refusals_in_order: {
        ...CANVAS,
        steps: [
            from({ type: 'openavc:editor-init', ui: linkUi('self') }, 'self'),
            from({ type: 'openavc:editor-init', ui: linkUi('none') }, 'none'),
            from({ type: 'openavc:editor-init', ui: linkUi('other') }, 'other'),
            from({ type: 'openavc:editor-init', ui: linkUi('evil') }, 'parent', 'https://evil.example'),
            from({ type: 'openavc:editor-init', ui: linkUi('null') }, 'parent', 'null'),
            from({ type: 'openavc:editor-init', ui: linkUi('slash') }, 'parent', 'http://localhost:8080/'),
            from({ type: 'openavc:editor-init', ui: linkUi('port') }, 'parent', 'http://localhost:8081'),
            from({ type: 'openavc:editor-init', ui: linkUi('undef') }, 'parent', '=undefined'),
            from({ type: 'openavc:editor-init', ui: linkUi('https') }, 'other', 'https://evil.example'),
            from(null), from('openavc:editor-init'), from(42), from(true), from(0), from(''),
            from([]), from({}), from({ type: 'openavc:editor-nope', ui: linkUi('nope') }),
            from({ type: 'OPENAVC:EDITOR-INIT', ui: linkUi('caps') }),
            from({ type: 'openavc:editor-init', ui: linkUi('taken') }),
        ],
    },
    // A definition: from project.ui, from ui, project.ui first, neither (no
    // ready either), anything truthy taken as one; the page named or kept.
    definition_shapes: {
        ...CANVAS,
        steps: [
            ['builder', { type: 'openavc:editor-init', project: { ui: linkUi('A') } }],
            ['builder', { type: 'openavc:editor-init', ui: linkUi('B'), pageId: 'main' }],
            ['builder', { type: 'openavc:editor-init', project: { ui: linkUi('C') }, ui: linkUi('D') }],
            ['builder', { type: 'openavc:editor-project', project: {}, ui: linkUi('E'), pageId: 'dlg' }],
            ['builder', { type: 'openavc:editor-init', project: { ui: null }, ui: '=undefined', pageId: 'home' }],
            ['builder', { type: 'openavc:editor-init' }],
            ['builder', { type: 'openavc:editor-init', ui: '', pageId: 'home' }],
            ['builder', { type: 'openavc:editor-init', ui: 0 }],
            ['builder', { type: 'openavc:editor-project', project: null, ui: linkUi('F'), pageId: '' }],
            ['builder', { type: 'openavc:editor-project', ui: 'text', pageId: 'home' }],
            ['builder', { type: 'openavc:editor-project', ui: linkUi('G') }],
        ],
    },
    // The ruler's switch: a boolean is taken, anything else leaves it as it was.
    show_grid: {
        ...CANVAS,
        steps: [take({ showGrid: false }), take(), take({ showGrid: 'false' }), take({ showGrid: true }), take({ showGrid: 1 }),
            take({ showGrid: false }), take({ showGrid: null })],
    },
    // The ui/ files version rides on a custom control's address once it is
    // given, is replaced by every message that carries one (even undefined),
    // and is kept by a message that does not.
    files_version: {
        ...CANVAS,
        steps: ['=absent', 3, '=absent', 'a/b c', '=undefined', 4, null, 0, 'x'].map((v) => ['builder', {
            type: 'openavc:editor-project', ui: pinUi('files', [pinPage('p', { elements: [customEl('cc')] })]),
            ...(v === '=absent' ? {} : { uiFilesVersion: v }),
        }]),
    },
    // The type scale a message hands over, kept until another says otherwise.
    vmin_in_messages: {
        ...CANVAS,
        steps: [take({ vmin: 9 }), take(), take({ vmin: 'abc' }), take({ vmin: '=undefined' }), take({ vmin: '4.5' }), take({ vmin: null }),
            ['builder', { type: 'openavc:editor-page', vmin: 3 }], ['builder', { type: 'openavc:editor-page' }]],
    },
    // The Theme Studio's working copy: drawn from without a fetch, kept by a
    // message that names none, dropped by one that names it as nothing.
    theme_working_copy: {
        ...CANVAS,
        steps: [
            take({ inlineTheme: { id: 'dark-default', variables: { accent: '#123456', panel_bg: '#010203' }, element_defaults: { label: { text_color: '#00ff00' } } } }),
            take(), take({ inlineTheme: 'not a theme' }), take({ inlineTheme: null }), take({ inlineTheme: { id: 'other-theme', element_defaults: { label: { text_color: '#0000ff' } } } }),
        ],
    },
    // The design canvas draws the state it is handed, a copy of it, or none;
    // the Preview keeps the state its socket gave it.
    demo_state_on_the_canvas: {
        ...CANVAS,
        steps: [
            take({ demoState: { 'var.demo': 'Hello' } }), ['state', { 'var.demo': 'Changed' }], ['again'],
            take({ demoState: 'text' }), take({ demoState: { 'var.demo': 'Again' } }), take(), take({ demoState: null }), take({ demoState: ['x', 'y'] }),
        ],
    },
    demo_state_not_in_the_preview: {
        ...PREVIEWED, state: { 'var.demo': 'Live' },
        steps: [take({ demoState: { 'var.demo': 'Hello' } }), take({ demoState: '=undefined' })],
    },
    // A definition taken in the Preview shows its page as the runtime would,
    // puts the lock up when there is one, and starts the idle timer; the
    // design canvas does neither.
    preview_lock_and_idle: {
        ...PREVIEWED,
        steps: [
            take({ ui: linkUi('locked', { settings: { lock_code: '1234' } }), pageId: 'main' }),
            take({ ui: linkUi('idle', { settings: { idle_timeout_seconds: 2, idle_page: 'home' } }), pageId: 'main' }),
            ['wait', 2000],
        ],
    },
    canvas_no_lock_or_idle: {
        ...CANVAS,
        steps: [take({ ui: linkUi('both', { settings: { lock_code: '1234', idle_timeout_seconds: 1, idle_page: 'main' } }) }), ['wait', 1000]],
    },
    // In-place text editing opens only on the design canvas, for an element
    // named by its id (as text); the cancel ends it.
    text_editing_by_message: {
        ...CANVAS,
        ui: pinUi('words', [pinPage('home', { elements: [pinLabel('h1'), pinLabel('5')], placements: { h1: box(1), 5: box(2) } })]),
        steps: [
            ['builder', { type: 'openavc:editor-edit-text' }], ['builder', { type: 'openavc:editor-edit-text', elementId: '' }],
            ['builder', { type: 'openavc:editor-edit-text', elementId: 'h1' }], ['builder', { type: 'openavc:editor-cancel-text' }],
            ['builder', { type: 'openavc:editor-edit-text', elementId: 5 }], ['builder', { type: 'openavc:editor-cancel-text' }],
            ['builder', { type: 'openavc:editor-cancel-text' }],
        ],
    },
    text_editing_not_in_the_preview: {
        ...PREVIEWED,
        ui: pinUi('words', [pinPage('home', { elements: [pinLabel('h1')] })]),
        steps: [['builder', { type: 'openavc:editor-edit-text', elementId: 'h1' }], ['builder', { type: 'openavc:editor-cancel-text' }]],
    },
    // A page change from the Builder: the Preview shows it through the
    // runtime's own path (a vmin always does), the canvas redraws for a new
    // page or a vmin and for nothing else.
    page_change_in_the_preview: {
        ...PREVIEWED,
        steps: [take({ pageId: 'main' }), ['builder', { type: 'openavc:editor-page', pageId: 'main' }],
            ['builder', { type: 'openavc:editor-page', pageId: 'home' }], ['builder', { type: 'openavc:editor-page' }],
            ['builder', { type: 'openavc:editor-page', vmin: 4 }], ['builder', { type: 'openavc:editor-page', pageId: 'gone' }],
            ['builder', { type: 'openavc:editor-page', pageId: 'dlg' }], ['builder', { type: 'openavc:editor-page', pageId: '' }]],
    },
    page_change_on_the_canvas: {
        ...CANVAS,
        steps: [take({ pageId: 'main' }), ['builder', { type: 'openavc:editor-page', pageId: 'main' }],
            ['builder', { type: 'openavc:editor-page', pageId: 'home' }], ['builder', { type: 'openavc:editor-page', vmin: 3 }],
            ['builder', { type: 'openavc:editor-page', pageId: 'home', vmin: 2 }], ['builder', { type: 'openavc:editor-page', pageId: '' }],
            ['builder', { type: 'openavc:editor-page' }], ['builder', { type: 'openavc:editor-page', pageId: 'dlg' }]],
    },
    page_change_in_the_preview_before_any_definition: {
        ...PREVIEWED,
        steps: [['builder', { type: 'openavc:editor-page', pageId: 'main' }], ['builder', { type: 'openavc:editor-page', pageId: 'main' }]],
    },
    page_change_before_any_definition: {
        ...CANVAS,
        steps: [['builder', { type: 'openavc:editor-page', pageId: 'main' }], ['builder', { type: 'openavc:editor-placements', placements: { a: box(1) } }]],
    },

    // The design canvas starting: the page's own status goes, it asks the
    // server for the resolved project and says it is ready at once; what the
    // server answers is drawn with no state, unless the Programmer got there
    // first or there is nothing to draw.
    start_canvas_draws_what_the_server_has: {
        url: '/panel?edit=1', framed: true, fetch: RESOLVED(linkUi('served')), state: { 'var.demo': 'stale' },
        steps: [['start'], ['settle'], ['viewport', 800, 1280, ['resize']]],
    },
    start_canvas_the_programmer_first: {
        url: '/panel?edit=1', framed: true, fetch: RESOLVED(linkUi('served')),
        steps: [['start'], take({ demoState: { 'var.demo': 'Mine' } }), ['settle']],
    },
    start_canvas_served_without_settings: {
        url: '/panel?edit=1', framed: true, fetch: RESOLVED({ tag: 'bare', pages: [pinPage('home', { elements: [pinLabel('h1')] })] }),
        steps: [['start'], ['settle']],
    },
    start_canvas_no_ui_served: { url: '/panel?edit=1', framed: true, fetch: { '/api/ui/resolved': { ok: true, body: { project: 1 } } }, steps: [['start'], ['settle']] },
    start_canvas_nothing_served: { url: '/panel?edit=1', framed: true, fetch: { '/api/ui/resolved': { ok: true } }, steps: [['start'], ['settle']] },
    start_canvas_refused_with_a_body: {
        url: '/panel?edit=1', framed: true, fetch: { '/api/ui/resolved': { ok: false, body: { ui: linkUi('error page') } } },
        steps: [['start'], ['settle']],
    },
    start_canvas_refused: { url: '/panel?edit=1', framed: true, fetch: { '/api/ui/resolved': { ok: false } }, steps: [['start'], ['settle']] },
    start_canvas_unreachable: { url: '/panel?edit=1', framed: true, fetch: { '/api/ui/resolved': 'reject' }, steps: [['start'], ['settle']] },
    start_canvas_not_framed: { url: '/panel?edit=1', fetch: RESOLVED(linkUi('served')), steps: [['start'], ['settle']] },
    start_preview: { url: '/panel?preview=1', framed: true, fetch: {}, steps: [['start'], ['settle'], take({ pageId: 'main' })] },

    // The text sizes the canvas reports: each element's size before its own
    // font size, in rem of the root at four decimals, its own put back; not
    // when the panel is not framed or the root size cannot be read.
    text_defaults_reported: { ...CANVAS, css: TEXT_CSS, ui: textUi(), steps: [['render']] },
    // A label a script is setting the words of is refused, and says why.
    text_defaults_with_scripted_words: { ...CANVAS, css: TEXT_CSS, ui: textUi(), state: { 'ui.tb.label': 'Scripted', 'ui.t1.label': 'Also' } },
    text_defaults_odd_root: { ...CANVAS, css: TEXT_CSS, rootFont: '13px', ui: textUi() },
    text_defaults_root_unreadable: { ...CANVAS, css: TEXT_CSS, rootFont: '', ui: textUi() },
    text_defaults_root_zero: { ...CANVAS, css: TEXT_CSS, rootFont: '0px', ui: textUi() },
    text_defaults_not_framed: { edit: true, embedded: true, css: TEXT_CSS, ui: textUi() },
    text_defaults_in_the_preview: { ...PREVIEWED, css: TEXT_CSS, ui: textUi() },

    // Which panels count as the Programmer's: framed and marked preview or
    // edit; framed and unmarked, or not framed, is an ordinary panel.
    opened_framed_preview: opened('/panel?preview=1', true),
    opened_framed_edit: opened('/panel?edit=1', true),
    opened_framed_both: opened('/panel?preview=1&edit=1&page=main', true),
    opened_framed_unmarked: opened('/panel?page=main', true),
    opened_framed_other_values: opened('/panel?preview=true&edit=yes', true),
    opened_tab_preview: opened('/panel?preview=1', false),
    opened_tab_edit: opened('/panel?edit=1', false),

    // Posting to the parent: only when embedded, only to this origin, and a
    // parent that throws is ignored.
    post_not_embedded: { framed: true, draw: false, steps: [['post', { type: 'openavc:x' }]] },
    post_embedded: { framed: true, embedded: true, draw: false, steps: [['post', { type: 'openavc:x', n: 1 }]] },
    post_parent_throws: { framed: true, embedded: true, parentThrows: true, draw: false, steps: [['post', { type: 'openavc:x' }]] },
    post_to_its_own_window: { embedded: true, draw: false, steps: [['post', { type: 'openavc:x' }]] },

    // A page change that carries a vmin of null (or undefined) hands the type
    // scale back to the viewport and redraws, as a vmin does; one that
    // carries none leaves both alone.
    vmin_handed_back_on_the_canvas: { ...CANVAS, steps: VMIN_HANDED_BACK },
    vmin_handed_back_in_the_preview: { ...PREVIEWED, steps: VMIN_HANDED_BACK },
};

Object.assign(tests, {
    async builder_link_takes_and_sends_as_today() {
        const got = await driveCases({}, BUILDER_LINK_CASES);
        comparePins('builder_link', got, BUILDER_LINK_PINS.builder_link);
    },
});

// --- A button's press, a control's words, visibility and the server's frames -
//
// Four more groups driven the same way (driveCase). The press cases fire
// pointer and touch events at a control the way a browser delivers them,
// bubbling up to the window, and record the window listeners a press leaves
// behind (`wl`) and the definition the panel was handed (`def`), which a
// renderer may write to. The frame cases send through the panel's own `send`
// onto an open socket that records what went out (`realSend`), with sounds
// recorded (`au`) rather than played. Compared with panel_press_pins.json,
// panel_words_pins.json, panel_visibility_pins.json and
// panel_message_pins.json, recorded from the code before it moved.

const PRESS_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_press_pins.json'), 'utf8'));
const WORDS_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_words_pins.json'), 'utf8'));
const VISIBILITY_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_visibility_pins.json'), 'utf8'));
const MESSAGE_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_message_pins.json'), 'utf8'));

/** The event a browser hands a listener for `type`: a mouse event for the pointer, a plain one for the rest. */
function browserEvent(type, init) {
    const Kind = type.startsWith('mouse') ? window.MouseEvent : window.Event;
    return new Kind(type, init);
}

/** The pointer leaving or entering a node is the one event here a browser does not bubble. */
const NOT_BUBBLED = new Set(['mouseleave', 'mouseenter']);

Object.assign(PANEL_STEPS, {
    // A pointer or touch event at the first node the selector finds, bubbling
    // up through the document to the window, cancelable, as a browser sends it.
    fire: (m, selector, type, init) => {
        const node = document.querySelector(selector);
        if (!node) throw new Error(`nothing at ${selector}`);
        node.dispatchEvent(browserEvent(type, { bubbles: !NOT_BUBBLED.has(type), cancelable: true, ...init }));
    },
    // The same at the window itself: a release the browser delivered
    // somewhere else, or the window losing focus.
    winfire: (m, type, init) => window.dispatchEvent(browserEvent(type, { bubbles: true, ...init })),
    // A touch event as a browser numbers its fingers, at the first node the
    // selector finds (the window, for null), bubbling and cancelable:
    // `changed` the numbers of the touches it is for, `down` the numbers of
    // those on the glass after it.
    touch: (m, selector, type, changed, down) => {
        const node = selector === null ? window : document.querySelector(selector);
        if (!node) throw new Error(`nothing at ${selector}`);
        const e = new window.Event(type, { bubbles: true, cancelable: true });
        const at = (identifier) => ({ identifier, target: node === window ? null : node, clientX: 0, clientY: 0 });
        e.changedTouches = changed.map(at);
        e.touches = down.map(at);
        node.dispatchEvent(e);
    },
    // The panel goes to the background (true), or comes back to the front.
    hidden: (m, hidden) => {
        Object.defineProperty(document, 'hidden', { value: hidden, configurable: true });
        document.dispatchEvent(new window.Event('visibilitychange'));
        delete document.hidden;
    },
    // What the frames on the page are sent from here on is recorded with the posts.
    tapFrames: (m) => {
        for (const frame of document.querySelectorAll('iframe')) {
            const win = frame.contentWindow;
            const owner = frame.closest('[data-element-id]')?.dataset.elementId;
            if (win) win.postMessage = (msg, target) => m.posted.push({ frame: owner, msg, target });
        }
    },
});

// --- The press ---------------------------------------------------------------

const pinButton = (id, press, extra) => ({ id, type: 'button', label: id, ...(press === undefined ? {} : { bindings: { do: { press } } }), ...extra });
const onePage = (tag, elements, extra) => pinUi(tag, [pinPage('home', { elements })], extra);
const atEl = (id) => `[data-element-id="${id}"]`;
const PRESSING = { realSend: true, windowListeners: true, raf: 'queued', fetch: {} };
const MACRO = { action: 'macro', macro: 'm1' };
/** A press, the steps between, and a release, at one control. */
const pressAndLetGo = (id, between = [], down = 'mousedown', up = 'mouseup') =>
    [['fire', atEl(id), down], ...between, ['fire', atEl(id), up]];
const snapshot = (state) => ['msg', { type: 'state.snapshot', state }];
const toggle = (extra) => [{ ...MACRO, mode: 'toggle', toggle_key: 'var.t', toggle_value: 'on', ...extra }];

const PRESS_CASES = {
    // A tap by mouse: the press, the release at the button (which bubbles to
    // the window and takes the window's fallbacks away), a second release
    // nobody pressed for, a release delivered only to the window, and the
    // pointer leaving before the release.
    tap_mouse: {
        ...PRESSING, ui: onePage('tap', [pinButton('b1', [MACRO])]),
        steps: [
            ...pressAndLetGo('b1'), ['fire', atEl('b1'), 'mouseup'], ['winfire', 'mouseup'],
            ['fire', atEl('b1'), 'mousedown'], ['winfire', 'mouseup'],
            ['fire', atEl('b1'), 'mousedown'], ['fire', atEl('b1'), 'mouseleave'], ['winfire', 'mouseup'],
            ['fire', atEl('b1'), 'mousedown'], ['fire', atEl('b1'), 'mousedown'], ['fire', atEl('b1'), 'mouseup'],
        ],
    },
    // A tap by touch: lifted, cancelled, lifted somewhere the button never
    // heard, cancelled there, and the window losing focus mid-press.
    tap_touch: {
        ...PRESSING, ui: onePage('touch', [pinButton('b1', [MACRO])]),
        steps: [
            ...pressAndLetGo('b1', [], 'touchstart', 'touchend'),
            ...pressAndLetGo('b1', [], 'touchstart', 'touchcancel'),
            ['fire', atEl('b1'), 'touchstart'], ['winfire', 'touchend'],
            ['fire', atEl('b1'), 'touchstart'], ['winfire', 'touchcancel'],
            ['fire', atEl('b1'), 'touchstart'], ['winfire', 'blur'],
            ['fire', atEl('b1'), 'touchstart'], ['fire', atEl('b1'), 'touchend', { cancelable: false }],
            // Each release heard by the button alone, never reaching the window.
            ...pressAndLetGo('b1', [], 'touchstart', 'touchend').map((s, i) => (i ? [...s, { bubbles: false }] : s)),
            ...pressAndLetGo('b1', [], 'touchstart', 'touchcancel').map((s, i) => (i ? [...s, { bubbles: false }] : s)),
            ...pressAndLetGo('b1').map((s, i) => (i ? [...s, { bubbles: false }] : s)),
            ['winfire', 'blur'],
        ],
    },
    // A release that cannot be cancelled is still a release.
    tap_release_not_cancelable: {
        ...PRESSING, ui: onePage('tap', [pinButton('b1', [MACRO])]),
        steps: [['fire', atEl('b1'), 'mousedown'], ['fire', atEl('b1'), 'mouseup', { cancelable: false }]],
    },
    // A button with no press, an empty press list, a press that is one
    // action rather than a list, and a mode nobody knows: each a tap, or nothing.
    press_shapes: {
        ...PRESSING,
        ui: onePage('shapes', [
            pinButton('none'), pinButton('empty', []), pinButton('one', { ...MACRO }),
            pinButton('odd', [{ ...MACRO, mode: 'double' }]), pinButton('nul', [null]),
            { id: 'nodo', type: 'button', label: 'nodo', bindings: { show: {} } },
            // The mode is the first action's, whatever the others say.
            pinButton('first_holds', [{ ...MACRO, mode: 'hold_repeat' }, { ...MACRO, mode: 'tap' }]),
            pinButton('first_taps', [{ ...MACRO }, { ...MACRO, mode: 'hold_repeat' }]),
        ]),
        steps: ['none', 'empty', 'one', 'odd', 'nul', 'nodo', 'first_holds', 'first_taps'].flatMap((id) => pressAndLetGo(id, [['wait', 250]])),
    },
    // Hold to repeat: a press at once and one per interval while held, for as
    // long as it is held, ended by the release, the pointer leaving, the
    // panel going to the background, a redraw, and a second press of the same
    // button (one timer, never two).
    hold_repeat_default: {
        ...PRESSING, ui: onePage('hold', [pinButton('h1', [{ ...MACRO, mode: 'hold_repeat' }]), pinButton('h2', [{ ...MACRO, mode: 'hold_repeat', hold_repeat_ms: 0 }])]),
        steps: [
            ['fire', atEl('h1'), 'mousedown'], ['wait', 199], ['wait', 1], ['wait', 400], ['fire', atEl('h1'), 'mouseup'], ['wait', 400],
            ['fire', atEl('h1'), 'mousedown'], ['fire', atEl('h1'), 'mouseleave'], ['wait', 400], ['winfire', 'mouseup'],
            ['fire', atEl('h1'), 'mousedown'], ['hidden', true], ['wait', 400], ['winfire', 'mouseup'],
            ['fire', atEl('h1'), 'mousedown'], ['hidden', false], ['wait', 200], ['render'], ['wait', 400], ['winfire', 'mouseup'],
            ['fire', atEl('h1'), 'touchstart'], ['fire', atEl('h1'), 'touchstart'], ['wait', 200], ['fire', atEl('h1'), 'touchend'], ['wait', 400],
            ['fire', atEl('h2'), 'mousedown'], ['wait', 200], ['fire', atEl('h2'), 'mouseup'],
        ],
    },
    // Its own interval, a press that is one action, and two held at once.
    hold_repeat_own_interval: {
        ...PRESSING,
        ui: onePage('hold', [
            pinButton('h1', [{ ...MACRO, mode: 'hold_repeat', hold_repeat_ms: 50 }]),
            pinButton('h2', { ...MACRO, mode: 'hold_repeat', hold_repeat_ms: 75 }),
        ]),
        steps: [
            ['fire', atEl('h1'), 'mousedown'], ['wait', 120], ['fire', atEl('h2'), 'touchstart'], ['wait', 160],
            ['fire', atEl('h1'), 'mouseup'], ['wait', 100], ['winfire', 'touchcancel'], ['wait', 100],
        ],
    },
    // A hold kept going while the socket drops, and on the design canvas.
    hold_repeat_offline_and_canvas: {
        ...PRESSING,
        ui: onePage('hold', [pinButton('h1', [{ ...MACRO, mode: 'hold_repeat' }])]),
        steps: [
            ['fire', atEl('h1'), 'mousedown'], ['wait', 200], ['connection', false], ['wait', 200], ['winfire', 'mouseup'],
            ['connection', true], ['set', 'editMode', true], ['fire', atEl('h1'), 'mousedown'], ['wait', 400], ['fire', atEl('h1'), 'mouseup'],
        ],
    },
    // Tap or hold: decided at the release, by how long it was held.
    tap_hold: {
        ...PRESSING,
        ui: onePage('taphold', [
            pinButton('t1', [{ ...MACRO, mode: 'tap_hold' }]),
            pinButton('t2', [{ ...MACRO, mode: 'tap_hold', hold_threshold_ms: 100 }]),
            pinButton('t3', [{ ...MACRO, mode: 'tap_hold', hold_threshold_ms: 0 }]),
        ]),
        steps: [
            ...pressAndLetGo('t1', [['wait', 499]]), ...pressAndLetGo('t1', [['wait', 500]]),
            ...pressAndLetGo('t1', [['wait', 900]], 'touchstart', 'touchend'),
            ['fire', atEl('t1'), 'mousedown'], ['wait', 600], ['winfire', 'blur'],
            ['fire', atEl('t1'), 'mousedown'], ['wait', 600], ['fire', atEl('t1'), 'mouseleave'], ['winfire', 'mouseup'],
            ...pressAndLetGo('t2', [['wait', 99]]), ...pressAndLetGo('t2', [['wait', 100]]),
            ...pressAndLetGo('t3', [['wait', 499]]), ...pressAndLetGo('t3', [['wait', 500]]),
        ],
    },
    // A toggle: pressed while off it presses, while on it turns off. The
    // reading is compared as words apart from case, so a boolean, a number
    // and a word in capitals all count; the button draws on and off too.
    toggle_by_reading: {
        ...PRESSING,
        ui: onePage('toggle', [pinButton('t1', toggle()), pinButton('tb', toggle({ toggle_key: 'var.b', toggle_value: true })),
            pinButton('tn', toggle({ toggle_key: 'var.n', toggle_value: '1' }))]),
        steps: [
            ...pressAndLetGo('t1'),
            ...[['on'], ['ON'], ['off'], [null], [true], [0], ['']].flatMap(([v]) => [snapshot({ 'var.t': v, 'var.b': v, 'var.n': v }), ...pressAndLetGo('t1'), ...pressAndLetGo('tb')]),
            snapshot({ 'var.b': 'TRUE', 'var.n': 1 }), ...pressAndLetGo('tb'), ...pressAndLetGo('tn'),
            snapshot({ 'var.b': false, 'var.n': 1.0 }), ...pressAndLetGo('tb'), ...pressAndLetGo('tn'),
            snapshot({ 'var.n': '1.0' }), ...pressAndLetGo('tn'),
            ['fire', atEl('t1'), 'touchstart'], ['fire', atEl('t1'), 'touchend'],
        ],
    },
    // A toggle with no key is a tap; one with no value, or a null value, a
    // reading of null or the word "null", and a key nobody has reported.
    toggle_edges: {
        ...PRESSING,
        ui: onePage('toggle', [
            pinButton('nokey', toggle({ toggle_key: undefined })), pinButton('emptykey', toggle({ toggle_key: '' })),
            pinButton('noval', toggle({ toggle_value: undefined })), pinButton('nulval', toggle({ toggle_value: null })),
            pinButton('wordnull', toggle({ toggle_value: 'null' })),
        ]),
        steps: [
            ...['nokey', 'emptykey', 'noval', 'nulval', 'wordnull'].flatMap((id) => pressAndLetGo(id)),
            snapshot({ 'var.t': null }),
            ...['nokey', 'emptykey', 'noval', 'nulval', 'wordnull'].flatMap((id) => pressAndLetGo(id)),
            snapshot({ 'var.t': 'null' }),
            ...['noval', 'nulval', 'wordnull'].flatMap((id) => pressAndLetGo(id)),
            // A toggle with no value is never on, even for the word "undefined".
            snapshot({ 'var.t': 'undefined' }),
            ...['noval', 'nulval', 'wordnull'].flatMap((id) => pressAndLetGo(id)),
        ],
    },
    // A toggle's own words and look against a look binding of its own (which
    // takes the whole job), its words named on a press that is one action,
    // and while its device is away.
    toggle_words_and_look: {
        ...PRESSING,
        ui: onePage('toggle', [
            pinButton('w1', toggle({ on_label: 'Muted', off_label: 'Live' })),
            pinButton('w2', { ...toggle({ on_label: 'On', off_label: '' })[0] }),
            pinButton('w3', toggle(), { bindings: { do: { press: toggle() }, show: { look: { key: 'var.t', condition: { equals: 'on' }, style_active: { bg_color: '#ff0000', label: 'Look on' } } } } }),
            pinButton('w4', toggle({ toggle_key: 'device.amp.mute', toggle_value: true, on_label: 'Muted' }), { icon: 'volume-x' }),
        ]),
        steps: [
            snapshot({ 'var.t': 'on', 'device.amp.mute': true, 'device.amp.connected': true, 'device.amp.presence': 'online' }), ['raf'],
            ...pressAndLetGo('w1'), ...pressAndLetGo('w2'), ...pressAndLetGo('w3'), ...pressAndLetGo('w4'),
            ['state', { 'var.t': 'off', 'device.amp.mute': false }], ['raf'],
            ['state', { 'device.amp.mute': true, 'device.amp.connected': false, 'device.amp.presence': 'offline' }], ['raf'],
            ...pressAndLetGo('w4'),
        ],
    },
    // A definition edited in place after it was drawn: a press reads the
    // toggle's key and value, and the control's id, as they are when pressed.
    edited_in_place: {
        ...PRESSING,
        ui: onePage('edited', [pinButton('t1', toggle()), pinButton('t2', [MACRO])]),
        state: { 'var.t': 'off', 'var.u': 'on' },
        steps: [
            ...pressAndLetGo('t1'),
            ['edit', 'pages.0.elements.0.bindings.do.press.0.toggle_value', 'off'], ...pressAndLetGo('t1'),
            ['edit', 'pages.0.elements.0.bindings.do.press.0.toggle_key', 'var.u'], ...pressAndLetGo('t1'),
            ['edit', 'pages.0.elements.1.id', 'renamed'], ...pressAndLetGo('t2'),
        ],
    },
    // A two-state look whose value is the word "undefined", on a key nobody
    // has reported: inactive, as a missing reading always is.
    look_equals_the_word_undefined: {
        ...PRESSING,
        ui: onePage('word', [
            pinButton('u1', [MACRO], { bindings: { do: { press: [MACRO] }, show: { look: { key: 'var.none', condition: { equals: 'undefined' }, style_active: { bg_color: '#00ff00', label: 'Active' } } } } }),
            pinLabel('u2', { bindings: { show: { look: { key: 'var.none', condition: { equals: 'undefined' }, style_active: { label: 'Active' } }, value: { key: 'var.none', condition: { equals: 'undefined' }, text_true: 'Yes', text_false: 'No' } } } }),
        ]),
        steps: [snapshot({}), snapshot({ 'var.none': 'undefined' })],
    },
    // On the design canvas: the press draws its pressed look and sends
    // nothing; the words a toggle draws say where they were authored.
    press_on_the_canvas: {
        ...PRESSING, edit: true, embedded: true,
        ui: onePage('canvas', [
            pinButton('c1', [MACRO]), pinButton('c2', [{ ...MACRO, mode: 'hold_repeat' }]),
            pinButton('c3', toggle({ on_label: 'On', off_label: 'Off' })), pinButton('c4', toggle({ on_label: 'On', off_label: 'Off' })[0]),
        ]),
        state: { 'var.t': 'on' },
        steps: [...pressAndLetGo('c1'), ['fire', atEl('c2'), 'mousedown'], ['wait', 400], ['winfire', 'mouseup'], snapshot({ 'var.t': 'off' })],
    },
    // A button drawn icon-only takes its icon to the middle, written onto the
    // definition it was handed; one that names a side keeps it.
    icon_only_centres_its_icon: {
        ...PRESSING, recordDefs: true,
        ui: onePage('icons', [
            pinButton('i1', [MACRO], { display_mode: 'icon_only', icon: 'power' }),
            pinButton('i2', [MACRO], { display_mode: 'icon_only', icon: 'power', icon_position: 'top' }),
            pinButton('i3', [MACRO], { display_mode: 'icon_only' }),
            pinButton('i4', [MACRO], { display_mode: 'image', icon: 'power' }),
        ]),
        steps: [['render']],
    },
    // The camera preset's press, a tap: pressed and let go by mouse and by
    // touch, cancelled, let go where only the window heard, the window losing
    // focus, a release nobody pressed for, the pointer leaving before the
    // release, and a preset whose action names a mode, still a tap.
    camera_preset_press: {
        ...PRESSING,
        ui: onePage('cam', [
            { id: 'p1', type: 'camera_preset', label: 'Wide', preset_number: 2 }, { id: 'p2', type: 'camera_preset' },
            { id: 'p3', type: 'camera_preset', bindings: { do: { press: [{ ...MACRO, mode: 'hold_repeat' }] } } },
        ]),
        steps: [
            ...pressAndLetGo('p1'), ...pressAndLetGo('p1', [], 'touchstart', 'touchend'),
            ...pressAndLetGo('p1', [], 'touchstart', 'touchcancel'),
            ['fire', atEl('p1'), 'touchstart'], ['winfire', 'touchend'],
            ['fire', atEl('p1'), 'touchstart'], ['winfire', 'blur'],
            ['fire', atEl('p1'), 'mouseup'],
            ['fire', atEl('p2'), 'mousedown'], ['fire', atEl('p2'), 'mouseleave'], ['winfire', 'mouseup'],
            ['fire', atEl('p3'), 'mousedown'], ['wait', 400], ['fire', atEl('p3'), 'mouseup'],
        ],
    },
};

Object.assign(tests, {
    async button_press_sends_as_today() {
        const got = await driveCases({}, PRESS_CASES);
        comparePins('press', got, PRESS_PINS.press);
    },
});

// --- A camera preset's press ends however the release arrives ---------------
//
// Kiosk WebViews and mobile browsers sometimes swallow a control's own
// touchend. A preset pressed and never let go would stay drawn pressed, and
// its release would never reach the server.

/** The frames a step sent, as `type` words. */
const sentTypes = (step) => (step.s || []).map((f) => f.type);
/** Whether the preset is drawn pressed after a step. */
const drawnPressed = (step) => /panel-button pressing/.test(step.h || '');

Object.assign(tests, {
    async a_camera_preset_press_ends_however_the_release_arrives() {
        const at = atEl('p1');
        const ui = onePage('cam', [{ id: 'p1', type: 'camera_preset', label: 'Wide', preset_number: 2 }]);
        const endings = {
            'a release only the window heard': ['touchstart', [['winfire', 'touchend']]],
            'a cancel at the preset': ['touchstart', [['fire', at, 'touchcancel']]],
            'a cancel only the window heard': ['touchstart', [['winfire', 'touchcancel']]],
            'the window losing focus': ['touchstart', [['winfire', 'blur']]],
            'a release the browser will not let be cancelled': ['touchstart', [['fire', at, 'touchend', { cancelable: false }]]],
            'a mouse let go after leaving the preset': ['mousedown', [['fire', at, 'mouseleave'], ['winfire', 'mouseup']]],
        };
        for (const [how, [down, ending]] of Object.entries(endings)) {
            // Every other way a release can arrive, after the first: none sends a second.
            const after = [['winfire', 'mouseup'], ['winfire', 'touchend'], ['winfire', 'touchcancel'], ['winfire', 'blur']];
            const steps = await driveCase({ ...PRESSING, ui, steps: [['fire', at, down], ...ending, ...after] });
            const [, pressed, ...rest] = steps;
            assert(!pressed.threw && sentTypes(pressed).join() === 'ui.press' && drawnPressed(pressed),
                `${how}: the press sends ui.press and draws it pressed, got ${JSON.stringify(pressed)}`);
            const ended = rest.slice(0, ending.length);
            const released = ended.flatMap(sentTypes);
            assert(released.join() === 'ui.release', `${how}: one ui.release, got ${JSON.stringify(released)}`);
            assert(!drawnPressed(ended[ended.length - 1]), `${how}: the preset is no longer drawn pressed`);
            const later = rest.slice(ending.length).flatMap(sentTypes);
            assert(later.length === 0, `${how}: nothing more once it was let go, got ${JSON.stringify(later)}`);
        }
        // A release nobody pressed for sends nothing.
        const [, unpressed] = await driveCase({ ...PRESSING, ui, steps: [['fire', at, 'mouseup']] });
        assert(sentTypes(unpressed).length === 0, `a release with no press sends nothing, got ${JSON.stringify(unpressed.s)}`);
    },
});

// --- A fader's or a crosspoint's drag ends however the browser ends it ------
//
// A tablet can take a touch away mid-drag (a notification pulled down, a
// system gesture), and the panel can lose focus with a finger or the mouse
// still down. A drag that never hears its end keeps listening: a fader stays
// held, ignoring its device's readings and following the next finger
// anywhere on the page, and a crosspoint keeps its line on the screen and
// routes on the next release anywhere.

/** A mouse event at (`x`, `y`) on `target`, bubbling to the window as a browser's does. */
const mouseAt = (target, type, x, y) => target.dispatchEvent(new window.MouseEvent(type,
    { clientX: x, clientY: y, bubbles: true, cancelable: true }));
/** A touch event on `target`, one finger at (`x`, `y`) when given, bubbling to the window. */
const touchAt = (target, type, x, y) => {
    const e = new window.Event(type, { bubbles: true, cancelable: true });
    if (x !== undefined) e.touches = [{ clientX: x, clientY: y }];
    target.dispatchEvent(e);
};
/** An event at the window alone, as its losing focus is. */
const atTheWindow = (type) => window.dispatchEvent(new window.Event(type));
/**
 * One finger, a palm or the mouse, as a browser numbers it: `finger(target,
 * type, x, y)` dispatches its pointer events, carrying its pointerId, and
 * `finger.touch(target, type, x, y, down)` its touch events, carrying its own
 * touch in changedTouches and `down` (the touches still on the glass) in
 * touches. jsdom has no PointerEvent, so the pointer's fields are put on a
 * MouseEvent. A browser numbers a touch's pointer and its touch apart.
 */
function pointer({ pointerId, touchId = null, type = 'touch', primary = true }) {
    const finger = (target, eventType, x, y) => {
        const e = new window.MouseEvent(eventType, { clientX: x, clientY: y, bubbles: true, cancelable: true });
        Object.assign(e, { pointerId, pointerType: type, isPrimary: primary });
        target.dispatchEvent(e);
    };
    finger.point = (target, x, y) => ({ identifier: touchId, target, clientX: x, clientY: y });
    finger.touch = (target, eventType, x, y, down = []) => {
        const e = new window.Event(eventType, { bubbles: true, cancelable: true });
        e.changedTouches = [finger.point(target, x, y)];
        e.touches = down;
        target.dispatchEvent(e);
    };
    return finger;
}
/**
 * A matrix of two sources (1, 2) by two destinations (11, 12) on a page:
 * `cell(src, dst)` is a crosspoint's cell, `dot` its dot, `routes()` the
 * routes sent and `lines()` the drag lines on the screen.
 */
function twoByTwoMatrix() {
    const app = mkApp();
    app.ws = { readyState: 1, sent: [], send(msg) { this.sent.push(JSON.parse(msg)); } };
    renderProject(app, project({
        elements: [{
            id: 'mx', type: 'matrix',
            matrix_config: {
                sources: [{ value: 1, label: 'A' }, { value: 2, label: 'B' }],
                destinations: [
                    { value: 11, label: 'L', route_key: 'device.sw.route_1' },
                    { value: 12, label: 'R', route_key: 'device.sw.route_2' },
                ],
            },
        }],
        placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
    }));
    const dot = (src, dst) => app.root.querySelector(`.matrix-crosspoint[data-input="${src}"][data-output="${dst}"]`);
    return {
        app,
        dot,
        cell: (src, dst) => dot(src, dst).parentElement,
        routes: () => app.ws.sent.filter((msg) => msg.type === 'ui.route'),
        lines: () => document.querySelectorAll('.matrix-drag-line').length,
    };
}
/**
 * Run `fn` with jsdom's missing layout stood in for: (40, 40) is over the
 * crosspoint routing source 1 to R, (70, 70) over source 2 to L.
 */
function withCrosspointsUnder(dot, fn) {
    document.elementFromPoint = (x, y) => (x === 40 && y === 40 ? dot(1, 12) : x === 70 && y === 70 ? dot(2, 11) : null);
    try { fn(); } finally {
        // The stub was the document's own property; the prototype's (if any) shows again.
        delete document.elementFromPoint;
    }
}
/** How many listeners `run` put on the window and left there (one per type and handler). */
function leftAtTheWindow(run) {
    // Each handler's types still on the window.
    const live = new Map();
    const { addEventListener: add, removeEventListener: remove } = window;
    window.addEventListener = function (type, fn, opts) {
        if (!live.has(fn)) live.set(fn, new Set());
        live.get(fn).add(type);
        add.call(this, type, fn, opts);
    };
    window.removeEventListener = function (type, fn, opts) {
        live.get(fn)?.delete(type);
        remove.call(this, type, fn, opts);
    };
    try { run(); } finally {
        window.addEventListener = add;
        window.removeEventListener = remove;
    }
    return [...live.values()].reduce((n, types) => n + types.size, 0);
}

Object.assign(tests, {
    a_fader_drag_ends_on_a_cancel_and_a_lost_focus() {
        // Each ending, by the input that held the fader: [how it was held, how it ended].
        const endings = {
            'a touch the browser cancelled': ['touch', (wrap) => touchAt(wrap, 'touchcancel')],
            'a touch pointer the browser cancelled': ['touch', (wrap) => mouseAt(wrap, 'pointercancel', 0, 0)],
            'the window losing focus during a touch': ['touch', () => atTheWindow('blur')],
            'the window losing focus during a mouse drag': ['mouse', () => atTheWindow('blur')],
        };
        for (const [how, [by, end]] of Object.entries(endings)) {
            withFakeClock((advance) => {
                const m = levelMount(levelDef('fader')('fd', { min: 0, max: 100, send_on_release: true }), LIVE_WITH_READING);
                const wrap = m.node().querySelector('.fader-track-wrap');
                const handle = m.node().querySelector('.fader-handle');
                wrap.getBoundingClientRect = () => ({ left: 10, top: 20, width: 200, height: 100, right: 210, bottom: 120 });
                const shown = () => handle.getAttribute('aria-valuenow');
                const frames = () => m.sent.splice(0).map(frameLine);
                const [down, move, up] = by === 'touch'
                    ? [(y) => touchAt(wrap, 'touchstart', 60, y), (y) => touchAt(document, 'touchmove', 60, y), () => touchAt(document, 'touchend')]
                    : [(y) => mouseAt(wrap, 'mousedown', 60, y), (y) => mouseAt(document, 'mousemove', 60, y), () => mouseAt(document, 'mouseup', 60, 0)];
                // Held a quarter of the way up, dragged to three quarters, and ended.
                down(95); advance(10); move(45); advance(10);
                assert(frames().length === 0, `${how}: a send-on-release fader sends nothing mid-drag`);
                end(wrap);
                const landed = frames();
                assert(JSON.stringify(landed) === JSON.stringify(['ui.change fd 75']),
                    `${how}: the end lands the value it was dragged to, got ${JSON.stringify(landed)}`);
                // No longer held: a reading draws again, and the next finger elsewhere moves nothing.
                m.set(LEVEL_KEY, 12);
                assert(shown() === '12', `${how}: a reading after the end draws on the handle, got ${shown()}`);
                move(110); advance(500); up(); advance(500);
                const later = frames();
                assert(later.length === 0, `${how}: a move and a release after the end send nothing, got ${JSON.stringify(later)}`);
                assert(shown() === '12', `${how}: a move after the end leaves the handle on the reading, got ${shown()}`);
                // And the next drag is one drag, sending once.
                down(95); move(45); up(); atTheWindow('blur');
                const next = frames();
                assert(JSON.stringify(next) === JSON.stringify(['ui.change fd 75']),
                    `${how}: the next drag sends its value once, got ${JSON.stringify(next)}`);
                // A second finger down before the first lifted is still the one drag: its page redrawn
                // under it (which ends a drag) leaves nothing listening at the window.
                const left = leftAtTheWindow(() => { down(95); down(45); m.app.renderCurrentPage(); });
                assert(left === 0, `${how}: two fingers down and the page redrawn leave ${left} listener(s) at the window`);
            });
        }
    },

    a_crosspoint_drag_ends_on_a_cancel_and_a_lost_focus() {
        const endings = {
            'the window losing focus': () => atTheWindow('blur'),
            'a touch the browser cancelled': (cell) => touchAt(cell, 'touchcancel'),
            'a pointer the browser cancelled': (cell) => mouseAt(cell, 'pointercancel', 5, 5),
        };
        const lines = () => document.querySelectorAll('.matrix-drag-line').length;
        for (const [how, end] of Object.entries(endings)) {
            for (const dragged of [false, true]) {
                const what = `${how}${dragged ? ' mid-drag' : ' during a tap'}`;
                const app = mkApp();
                app.ws = { readyState: 1, sent: [], send(msg) { this.sent.push(JSON.parse(msg)); } };
                renderProject(app, project({
                    elements: [{
                        id: 'mx', type: 'matrix',
                        matrix_config: {
                            sources: [{ value: 1, label: 'Laptop' }],
                            destinations: [{ value: 1, label: 'Left', route_key: 'device.sw.route_1' }],
                        },
                    }],
                    placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
                }));
                const routes = () => app.ws.sent.filter((msg) => msg.type === 'ui.route').length;
                const cell = app.root.querySelector('.matrix-cell');
                const before = lines();
                mouseAt(cell, 'pointerdown', 5, 5);
                if (dragged) mouseAt(document, 'pointermove', 40, 40);
                assert(lines() === before + (dragged ? 1 : 0), `${what}: a drag draws its line and a tap none, got ${lines() - before}`);
                end(cell);
                assert(lines() === before, `${what}: the end takes the line away, ${lines() - before} left`);
                mouseAt(document, 'pointerup', 5, 5);
                assert(routes() === 0, `${what}: a release after the end routes nothing, got ${routes()} route(s)`);
                // The matrix still takes the next tap, once.
                mouseAt(cell, 'pointerdown', 5, 5); mouseAt(document, 'pointerup', 5, 5); atTheWindow('blur');
                assert(routes() === 1, `${what}: the next tap routes once, got ${routes()}`);
            }
        }
    },
    // A drag let go by a touch lifted, with no pointerup before it, routes to
    // the crosspoint under where the finger lifted: a lifted touch carries its
    // point in changedTouches, not on the event.
    a_crosspoint_drag_let_go_by_a_lifted_touch_routes_where_it_lifted() {
        const app = mkApp();
        app.ws = { readyState: 1, sent: [], send(msg) { this.sent.push(JSON.parse(msg)); } };
        renderProject(app, project({
            elements: [{
                id: 'mx', type: 'matrix',
                matrix_config: {
                    sources: [{ value: 1, label: 'Laptop' }],
                    destinations: [
                        { value: 11, label: 'Left', route_key: 'device.sw.route_1' },
                        { value: 12, label: 'Right', route_key: 'device.sw.route_2' },
                    ],
                },
            }],
            placements: { mx: { x: 2, y: 2, w: 90, h: 60 } },
        }));
        const dot = (dst) => app.root.querySelector(`.matrix-crosspoint[data-output="${dst}"]`);
        // jsdom has no layout: the point (40, 40) is over the Right row's crosspoint.
        document.elementFromPoint = (x, y) => (x === 40 && y === 40 ? dot(12) : null);
        try {
            mouseAt(dot(11).parentElement, 'pointerdown', 5, 5);
            mouseAt(document, 'pointermove', 40, 40);
            const lifted = new window.Event('touchend', { bubbles: true });
            lifted.changedTouches = [{ clientX: 40, clientY: 40 }];
            dot(12).dispatchEvent(lifted);
        } finally {
            // The stub was the document's own property; the prototype's (if any) shows again.
            delete document.elementFromPoint;
        }
        const routes = app.ws.sent.filter((msg) => msg.type === 'ui.route');
        assert(JSON.stringify(routes) === JSON.stringify([{ type: 'ui.route', element_id: 'mx', input: 1, output: 12 }]),
            `a drag let go by a lifted touch routed ${JSON.stringify(routes)}`);
    },

    // A crosspoint drag follows only the finger that started it. A palm or a
    // second finger moving draws no line, and its lift lets nothing go, on the
    // matrix or off it; the first finger then routes where it lets go, and
    // nothing is left listening at the window.
    a_crosspoint_drag_follows_only_its_own_finger() {
        const routeTo = (input, output) => JSON.stringify([{ type: 'ui.route', element_id: 'mx', input, output }]);
        for (const palmOn of ['the matrix', 'the page']) {
            const { cell, dot, routes, lines } = twoByTwoMatrix();
            const before = lines();
            const finger = pointer({ pointerId: 2 }), palm = pointer({ pointerId: 3, primary: false });
            withCrosspointsUnder(dot, () => {
                const left = leftAtTheWindow(() => {
                    finger(cell(1, 11), 'pointerdown', 5, 5);
                    palm(palmOn === 'the matrix' ? cell(2, 11) : document.body, 'pointerdown', 70, 70);
                    palm(document, 'pointermove', 140, 140);
                    assert(lines() === before, `a palm on ${palmOn} moving drew ${lines() - before} line(s)`);
                    finger(document, 'pointermove', 40, 40);
                    assert(lines() === before + 1, `the finger's own drag drew ${lines() - before} line(s)`);
                    palm(document, 'pointerup', 70, 70);
                    assert(routes().length === 0, `a palm on ${palmOn} lifted sent ${JSON.stringify(routes())}`);
                    assert(lines() === before + 1, `a palm on ${palmOn} lifted took the finger's line away`);
                    finger(document, 'pointerup', 40, 40);
                });
                assert(JSON.stringify(routes()) === routeTo(1, 12),
                    `with a palm on ${palmOn}, the finger's drag routed ${JSON.stringify(routes())}`);
                assert(lines() === before, `with a palm on ${palmOn}, ${lines() - before} line(s) left after the lift`);
                assert(left === 0, `with a palm on ${palmOn}, ${left} listener(s) left at the window`);
            });
        }
    },

    // A crosspoint drag let go by touches alone, with no pointer event
    // after them: the lift of another finger lets nothing go, and the drag
    // routes where its own touch lifted, alone or lifted with another. A
    // touch's own number is learnt from the touchstart that follows its
    // press. A mouse event is the primary finger's, never a second finger's.
    // A touch lifted with no event of its own ends the gesture at the next
    // lift that shows it gone from the glass, routing nothing, a tap or a
    // drag: whether and where it let go is not known.
    a_crosspoint_drag_is_let_go_by_its_own_touch() {
        const routeTo = (input, output) => JSON.stringify([{ type: 'ui.route', element_id: 'mx', input, output }]);
        const rounds = {
            'the other finger lifted first': [(finger, other, lift) => {
                other.touch(document, 'touchend', 70, 70, [finger.point(null, 40, 40)]);
                lift();
            }, routeTo(1, 12)],
            'both lifted together': [(finger, other) => {
                const e = new window.Event('touchend', { bubbles: true, cancelable: true });
                e.changedTouches = [other.point(null, 70, 70), finger.point(null, 40, 40)];
                e.touches = [];
                document.dispatchEvent(e);
            }, routeTo(1, 12)],
            'a mouse event from the other, primary finger': [(finger, other, lift) => {
                mouseAt(document, 'mouseup', 70, 70);
                lift();
            }, routeTo(1, 12)],
            'its own lift never delivered, the other lifted after it': [(finger, other) => {
                other.touch(document, 'touchend', 70, 70, []);
            }, '[]'],
            'its own lift never delivered on a tap, the other lifted after it': [(finger, other) => {
                other.touch(document, 'touchend', 70, 70, []);
            }, '[]', 'a tap'],
        };
        for (const [how, [round, routed, tapped]] of Object.entries(rounds)) {
            const { cell, dot, routes, lines } = twoByTwoMatrix();
            const before = lines();
            const otherFirst = how.includes('primary');
            const finger = pointer({ pointerId: 2, touchId: 0, primary: !otherFirst });
            const other = pointer({ pointerId: 3, touchId: 1, primary: otherFirst });
            withCrosspointsUnder(dot, () => {
                const down = [];
                const press = (who, target, x, y) => {
                    who(target, 'pointerdown', x, y);
                    down.push(who.point(target, x, y));
                    who.touch(target, 'touchstart', x, y, [...down]);
                };
                if (otherFirst) press(other, document.body, 70, 70);
                press(finger, cell(1, 11), 5, 5);
                if (!otherFirst) press(other, cell(2, 12), 70, 70);
                if (!tapped) finger(document, 'pointermove', 40, 40);
                round(finger, other, () => {
                    assert(routes().length === 0, `${how}: the other finger's lift sent ${JSON.stringify(routes())}`);
                    assert(lines() === before + 1, `${how}: the other finger's lift took the line away`);
                    finger.touch(document, 'touchend', 40, 40, []);
                });
            });
            assert(JSON.stringify(routes()) === routed, `${how}: the drag routed ${JSON.stringify(routes())}`);
            assert(lines() === before, `${how}: ${lines() - before} line(s) left after the lift`);
        }
    },

    // A press by the same pointer as a crosspoint gesture still open is that
    // pointer back down after an end the browser never delivered: the open
    // gesture is over, routing nothing, and the new press routes its own cell.
    a_crosspoint_pressed_again_by_its_own_pointer_starts_again() {
        const { cell, routes, lines } = twoByTwoMatrix();
        const before = lines();
        const mouse = pointer({ pointerId: 1, type: 'mouse' });
        mouse(cell(1, 11), 'pointerdown', 5, 5);
        mouse(document, 'pointermove', 60, 60);
        mouse(cell(2, 12), 'pointerdown', 5, 5);
        assert(lines() === before, `the press again left ${lines() - before} line(s) of the gesture it ended`);
        mouse(document, 'pointerup', 5, 5);
        assert(JSON.stringify(routes()) === JSON.stringify([{ type: 'ui.route', element_id: 'mx', input: 2, output: 12 }]),
            `a press again by the same pointer routed ${JSON.stringify(routes())}`);
    },
});

// --- A button or a fader follows its own finger ------------------------------
//
// A touch panel is pressed by several fingers at once: a hold-to-move camera
// button held while another finger lifts, two faders dragged together. Each
// press and each drag follows the finger that started it, so lifting one
// finger lets go only what that finger held.

/** What each step of a driven press case sent, as `<frame> <control>` words. */
const sentWords = (steps) => steps.slice(1).map((step) => (step.s || []).map((f) => `${f.type.slice(3)} ${f.element_id}`));
/** The listeners a press case left at the window after each step (`wl` is noted only when it changes). */
const windowListenersAfterEachStep = (steps) => {
    let now = '';
    return steps.slice(1).map((step) => { if (step.wl !== undefined) now = step.wl; return now; });
};
const HOLD = [{ ...MACRO, mode: 'hold_repeat' }];
const ONE_SET_OF_ENDS = 'mouseup touchend touchcancel blur';

/**
 * Two faders on one page, `fa` and `fb`, live with a reading of 40, with
 * jsdom's missing layout stood in for: along the track, a point at y 95 is a
 * quarter of the way up, 70 half way, 45 three quarters, 20 the top.
 */
function twoFaders(a, b) {
    const app = mkApp();
    const sent = [];
    app.send = (frame) => sent.push(frame);
    renderProject(app, project({
        elements: [levelDef('fader')('fa', a), levelDef('fader')('fb', b)],
        placements: { fa: { x: 5, y: 5, w: 30, h: 30 }, fb: { x: 50, y: 5, w: 30, h: 30 } },
    }));
    app.state = { ...LIVE_WITH_READING.state };
    app.evaluateAllBindings(Object.keys(app.state));
    const fader = (id) => {
        const node = app.root.querySelector(`[data-element-id="${id}"]`);
        const wrap = node.querySelector('.fader-track-wrap');
        wrap.getBoundingClientRect = () => ({ left: 10, top: 20, width: 200, height: 100, right: 210, bottom: 120 });
        const handle = node.querySelector('.fader-handle');
        return { wrap, shown: () => handle.getAttribute('aria-valuenow') };
    };
    return {
        fa: fader('fa'),
        fb: fader('fb'),
        frames: () => sent.splice(0).map(frameLine),
        reading: (value) => { app.state[LEVEL_KEY] = value; app.evaluateAllBindings([LEVEL_KEY]); },
    };
}

/**
 * Fingers on the glass as a browser reports them: `press(who, target, y)`
 * sends a finger's pointerdown and then its touchstart, `move(who, y)` its
 * pointermove and touchmove, `lift(who)` its pointerup and touchend, each
 * touch event carrying every finger still down.
 */
function glass() {
    const down = new Map();
    const touches = () => [...down.entries()].map(([who, at]) => who.point(at.target, 60, at.y));
    return {
        press(who, target, y) {
            who(target, 'pointerdown', 60, y);
            down.set(who, { target, y });
            who.touch(target, 'touchstart', 60, y, touches());
        },
        move(who, y) {
            down.get(who).y = y;
            who(document, 'pointermove', 60, y);
            who.touch(document, 'touchmove', 60, y, touches());
        },
        lift(who) {
            const { y } = down.get(who);
            down.delete(who);
            who(document, 'pointerup', 60, y);
            who.touch(document, 'touchend', 60, y, touches());
        },
    };
}

Object.assign(tests, {
    // Two hold-to-repeat buttons held at once, each by its own finger:
    // lifting one lets go only the button it pressed, and the other keeps
    // repeating while a third finger taps somewhere else and a mouse is let
    // go on a screen that has both.
    async held_buttons_are_let_go_each_by_its_own_finger() {
        const ui = onePage('fingers', [pinButton('h1', HOLD), pinButton('h2', HOLD)]);
        const steps = await driveCase({ ...PRESSING, ui, steps: [
            ['touch', atEl('h1'), 'touchstart', [0], [0]],
            ['touch', atEl('h2'), 'touchstart', [1], [0, 1]],
            ['wait', 200],
            ['touch', atEl('h2'), 'touchend', [1], [0]],
            ['wait', 200],
            ['touch', null, 'touchend', [2], [0]],
            ['wait', 200],
            ['winfire', 'mouseup'],
            ['wait', 200],
            ['touch', atEl('h1'), 'touchend', [0], []],
            ['wait', 400],
        ] });
        const threw = steps.find((s) => s.threw);
        assert(!threw, `a step threw: ${threw && threw.threw}`);
        const got = sentWords(steps);
        const want = [
            ['press h1'], ['press h2'], ['press h1', 'press h2'],
            ['release h2'], ['press h1'],
            [], ['press h1'],
            [], ['press h1'],
            ['release h1'], [],
        ];
        assert(JSON.stringify(got) === JSON.stringify(want), `two held buttons sent ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);
        const left = windowListenersAfterEachStep(steps).pop();
        assert(left === '', `both let go, ${JSON.stringify(left)} is left listening at the window`);
    },

    // A finger whose lift the browser never delivered is let go at the next
    // touch that shows it gone from the glass, and only that finger's
    // button; the window losing focus lets every held button go.
    async a_held_button_whose_lift_went_unheard_is_let_go_by_the_next_touch() {
        const ui = onePage('fingers', [pinButton('h1', HOLD), pinButton('h2', HOLD), pinButton('h3', HOLD)]);
        const steps = await driveCase({ ...PRESSING, ui, steps: [
            ['touch', atEl('h1'), 'touchstart', [0], [0]],
            ['touch', atEl('h2'), 'touchstart', [1], [0, 1]],
            ['touch', atEl('h3'), 'touchstart', [2], [0, 1, 2]],
            // The first finger lifted unheard; the second's lift shows it gone.
            ['touch', atEl('h2'), 'touchend', [1], [2]],
            ['wait', 200],
            ['winfire', 'blur'],
            ['wait', 400],
        ] });
        const got = sentWords(steps);
        const want = [['press h1'], ['press h2'], ['press h3'], ['release h2', 'release h1'], ['press h3'], ['release h3'], []];
        assert(JSON.stringify(got) === JSON.stringify(want), `an unheard lift sent ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);
    },

    // A second finger on a button already held is not its press: it sends
    // nothing and its lift lets nothing go. The finger that holds it, back
    // down after a lift the browser never delivered, presses it again, with
    // one set of ends at the window.
    async a_second_finger_on_a_held_button_is_not_its_press() {
        const ui = onePage('fingers', [pinButton('b1', [MACRO])]);
        const steps = await driveCase({ ...PRESSING, ui, steps: [
            ['touch', atEl('b1'), 'touchstart', [0], [0]],
            ['touch', atEl('b1'), 'touchstart', [1], [0, 1]],
            ['touch', atEl('b1'), 'touchend', [1], [0]],
            ['touch', atEl('b1'), 'touchend', [0], []],
            ['touch', atEl('b1'), 'touchstart', [2], [2]],
            ['touch', atEl('b1'), 'touchstart', [3], [3]],
            ['touch', atEl('b1'), 'touchend', [3], []],
        ] });
        const got = sentWords(steps);
        const want = [['press b1'], [], [], ['release b1'], ['press b1'], ['press b1'], ['release b1']];
        assert(JSON.stringify(got) === JSON.stringify(want), `two fingers on one button sent ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);
        const listening = windowListenersAfterEachStep(steps);
        const want_wl = [ONE_SET_OF_ENDS, ONE_SET_OF_ENDS, ONE_SET_OF_ENDS, '', ONE_SET_OF_ENDS, ONE_SET_OF_ENDS, ''];
        assert(JSON.stringify(listening) === JSON.stringify(want_wl),
            `the window was listening for ${JSON.stringify(listening)}, wanted ${JSON.stringify(want_wl)}`);
    },

    // Two faders dragged at once each follow their own finger: one finger's
    // move moves only its own fader (a live fader the other finger is not on
    // sends nothing), and one finger's lift lets go only its own fader, which
    // lands its value; the other stays held until its own finger lifts.
    two_faders_dragged_at_once_each_follow_their_own_finger() {
        withFakeClock(() => {
            const { fa, fb, frames, reading } = twoFaders({ send_throttle_ms: 0 }, { send_on_release: true });
            const a = pointer({ pointerId: 2, touchId: 0 });
            const b = pointer({ pointerId: 3, touchId: 1, primary: false });
            const g = glass();
            const left = leftAtTheWindow(() => {
                g.press(a, fa.wrap, 95);
                assert(JSON.stringify(frames()) === JSON.stringify(['ui.change fa 25']), 'the first finger grabs its fader where it pressed');
                g.press(b, fb.wrap, 95);
                g.move(a, 45);
                const moved = frames();
                assert(JSON.stringify(moved) === JSON.stringify(['ui.change fa 75']), `the first finger's move sent ${JSON.stringify(moved)}`);
                assert(fb.shown() === '25', `the second fader followed the first finger to ${fb.shown()}`);
                g.move(b, 70);
                const other = frames();
                assert(other.length === 0, `the second finger's move sent ${JSON.stringify(other)}`);
                assert(fb.shown() === '50' && fa.shown() === '75', `after the second finger's move: fa ${fa.shown()}, fb ${fb.shown()}`);
                g.lift(b);
                const landed = frames();
                assert(JSON.stringify(landed) === JSON.stringify(['ui.change fb 50']), `the second finger's lift sent ${JSON.stringify(landed)}`);
                reading(12);
                assert(fb.shown() === '12', `the fader let go draws a reading, got ${fb.shown()}`);
                assert(fa.shown() === '75', `the fader still held drew a reading under its finger: ${fa.shown()}`);
                g.move(a, 20);
                const still = frames();
                assert(JSON.stringify(still) === JSON.stringify(['ui.change fa 100']), `the first finger, still down, moved its fader with ${JSON.stringify(still)}`);
                g.lift(a);
                reading(30);
                assert(fa.shown() === '30', `the first finger lifted, its fader draws a reading, got ${fa.shown()}`);
            });
            assert(left === 0, `both fingers lifted, ${left} listener(s) left at the window`);
        });
    },

    // A second finger on a fader already held is not its drag: the handle
    // stays with the finger that grabbed it, the second finger's move sends
    // nothing, and its lift lets nothing go.
    a_second_finger_on_a_held_fader_is_not_its_drag() {
        withFakeClock(() => {
            const { fa, frames, reading } = twoFaders({ send_throttle_ms: 0 }, {});
            const a = pointer({ pointerId: 2, touchId: 0 });
            const b = pointer({ pointerId: 3, touchId: 1, primary: false });
            const g = glass();
            const left = leftAtTheWindow(() => {
                g.press(a, fa.wrap, 95);
                frames();
                g.press(b, fa.wrap, 45);
                const second = frames();
                assert(second.length === 0 && fa.shown() === '25', `a second finger on the held fader sent ${JSON.stringify(second)}, the handle at ${fa.shown()}`);
                g.move(b, 20);
                const moved = frames();
                assert(moved.length === 0 && fa.shown() === '25', `the second finger's move sent ${JSON.stringify(moved)}, the handle at ${fa.shown()}`);
                g.move(a, 70);
                const own = frames();
                assert(JSON.stringify(own) === JSON.stringify(['ui.change fa 50']), `the holding finger's move sent ${JSON.stringify(own)}`);
                g.lift(b);
                reading(12);
                assert(fa.shown() === '50', `the second finger's lift let the fader go: it drew ${fa.shown()}`);
                g.lift(a);
                reading(30);
                assert(fa.shown() === '30', `the holding finger lifted, the fader draws a reading, got ${fa.shown()}`);
            });
            assert(left === 0, `${left} listener(s) left at the window`);
        });
    },
});

// --- A control's words and icon ----------------------------------------------

const captioned = (type, extra) => ({ id: `c_${type}`, type, label: `${type} caption`, ...extra });
const WORDS = { raf: 'queued', fetch: {} };
/** An icon from the sprite, beside the words on each side. */
const ICON_SIDES = ['left', 'right', 'top', 'bottom', 'center', 'middle'];

const WORDS_CASES = {
    // Every control that carries a caption, with one and without, and a
    // `ui.<id>.label` override written into the caption and taken away.
    captions: {
        ...WORDS,
        ui: onePage('captions', [
            captioned('status_led'), captioned('slider'), captioned('select', { options: [{ label: 'A', value: 'a' }] }),
            captioned('text_input'), captioned('list'), captioned('gauge'), captioned('level_meter'),
            captioned('fader'), captioned('keypad'), captioned('matrix'),
            ...['top-left', 'top-center', 'top-right', 'bottom-left', 'bottom-center', 'bottom-right', 'inside']
                .map((pos) => captioned('group', { id: `g_${pos}`, label_position: pos, children: [] })),
            captioned('group', { id: 'g_default', children: [] }),
            { id: 'nocap_slider', type: 'slider' }, { id: 'nocap_gauge', type: 'gauge', label: '' },
        ]),
        steps: [
            ['state', Object.fromEntries(['c_status_led', 'c_slider', 'c_gauge', 'c_fader', 'g_top-left', 'nocap_slider']
                .map((id) => [`ui.${id}.label`, `${id} over`]))], ['raf'],
            ['msg', { type: 'state.delete', keys: ['ui.c_slider.label', 'ui.g_top-left.label', 'ui.nocap_slider.label'] }], ['raf'],
        ],
    },
    // The same captions on the design canvas, where each says which field it came from.
    captions_on_the_canvas: {
        ...WORDS, edit: true, embedded: true,
        ui: onePage('captions', [captioned('slider'), captioned('gauge'), captioned('group', { children: [] }), captioned('status_led')]),
    },
    // An icon beside a button's words on every side, from its own fields or
    // its style's, at its own size or the default, coloured or not, from the
    // sprite or an uploaded file.
    icons_on_buttons: {
        ...WORDS,
        ui: onePage('icons', [
            ...ICON_SIDES.map((side) => pinButton(`b_${side}`, [MACRO], { icon: 'power', icon_position: side })),
            pinButton('b_style', [MACRO], { style: { icon: 'mic', icon_position: 'top', icon_size: 2, icon_color: '#ff0000' } }),
            pinButton('b_both', [MACRO], { icon: 'mic', icon_size: 1.5, icon_color: '#00ff00', icon_position: 'bottom', style: { icon: 'power', icon_position: 'right', icon_size: 2.5 } }),
            pinButton('b_asset', [MACRO], { icon: 'assets://my icon.svg', icon_color: '#0000ff' }),
            pinButton('b_asset_plain', [MACRO], { icon: 'assets://plain.png', label: '' }),
            pinButton('b_noicon', [MACRO]),
            pinButton('b_empty', [MACRO], { icon: '' }),
            pinButton('b_img_text', [MACRO], { icon: 'power', display_mode: 'image_text', button_image: 'assets://bg.png' }),
            pinButton('b_img', [MACRO], { icon: 'power', display_mode: 'image', button_image: 'assets://bg.png', icon_position: 'left' }),
            pinButton('b_icon_only', [MACRO], { icon: 'power', display_mode: 'icon_only' }),
        ]),
    },
    // The other controls an icon draws on: a label, a page nav, a camera preset, a keypad.
    icons_on_other_controls: {
        ...WORDS,
        ui: onePage('icons', [
            pinLabel('l1', { icon: 'info', icon_position: 'right' }),
            pinLabel('l2', { icon: 'info', style: { white_space: 'pre-wrap' }, text: '**Bold** words' }),
            pinNav('n1', 'home', { icon: 'house', icon_position: 'top' }),
            pinNav('n2', '', { icon: 'house' }),
            { id: 'p1', type: 'camera_preset', label: 'Wide', preset_number: 3, icon: 'video', icon_position: 'bottom' },
            { id: 'k1', type: 'keypad', label: 'Code' },
        ]),
    },
    // The words a state's look draws beside an icon, changing and changing
    // back, so the old words never stay beside the new ones; a toggle's
    // words; and an override of a button's words beside its icon.
    words_change_beside_an_icon: {
        ...WORDS,
        ui: onePage('change', [
            pinButton('f1', [MACRO], { icon: 'power', bindings: { do: { press: [MACRO] }, show: { look: { key: 'var.s', states: { a: { label: 'Alpha', icon: 'mic' }, b: { label: 'Beta' }, c: { bg_color: '#123456' } } } } } }),
            pinButton('f2', [MACRO], { icon: 'power', icon_position: 'top', bindings: { do: { press: [MACRO] }, show: { look: { key: 'var.s', condition: { equals: 'a' }, label_active: 'Is A', label_inactive: 'Not A' } } } }),
            pinButton('t1', toggle({ on_label: 'On', off_label: 'Off' }), { icon: 'power', icon_position: 'right' }),
            pinNav('n1', 'home', { icon: 'house', bindings: { show: { look: { key: 'var.s', states: { a: { label: 'Nav A', icon: 'star' } } } } } }),
            pinLabel('l1', { icon: 'info', bindings: { show: { look: { key: 'var.s', states: { a: { label: 'Label A' } } } } } }),
            pinButton('o1', [MACRO], { icon: 'power', icon_position: 'bottom' }),
            pinButton('o2', [MACRO], { icon: 'power', icon_position: 'center' }),
        ]),
        steps: [
            snapshot({ 'var.s': 'a', 'var.t': 'on' }), ['raf'],
            ['state', { 'var.s': 'b', 'var.t': 'off' }], ['raf'],
            ['state', { 'var.s': 'c' }], ['raf'],
            ['state', { 'var.s': 'a', 'ui.o1.label': 'Over', 'ui.o2.label': 'Mid', 'ui.f1.label': 'F over' }], ['raf'],
            ['msg', { type: 'state.delete', keys: ['ui.o1.label', 'ui.o2.label', 'ui.f1.label'] }], ['raf'],
        ],
    },
    // A button's words and its accessible name: its own label, its id when
    // it has none, and a state's words, empty words falling back to the name.
    accessible_names: {
        ...WORDS,
        ui: onePage('names', [
            pinButton('a1', [MACRO], { bindings: { do: { press: [MACRO] }, show: { look: { key: 'var.s', states: { a: { label: 'Alpha' }, e: { label: '' } } } } } }),
            pinButton('a2', [MACRO], { label: '', bindings: { do: { press: [MACRO] }, show: { look: { key: 'var.s', states: { a: { label: 'Alpha' } } } } } }),
            pinButton('a3', [MACRO], { label: undefined }),
        ]),
        steps: [snapshot({ 'var.s': 'a' }), ['state', { 'var.s': 'e' }], ['raf'], ['state', { 'var.s': 'zzz' }], ['raf']],
    },
    // A button with no id and no words of its own, a state's empty words on
    // it, and an override emptying the words beside a page nav's icon.
    nameless: {
        ...WORDS,
        ui: onePage('nameless', [
            { type: 'button', label: '', icon: 'power', bindings: { show: { look: { key: 'var.s', states: { a: { label: '' }, b: { label: 'Bee' } } } } } },
            pinNav('n1', 'home', { icon: 'house' }),
        ]),
        steps: [snapshot({ 'var.s': 'b' }), ['state', { 'var.s': 'a', 'ui.n1.label': '' }], ['raf'], ['state', { 'ui.n1.label': 'Back' }], ['raf']],
    },
    // Words that are null: a label's text condition against the word "null"
    // with a null reading (no match), and a button whose own style names a
    // null label under a two-state look (no words; named after itself).
    null_words: {
        ...WORDS,
        ui: onePage('nulls', [
            pinLabel('t1', { bindings: { show: { value: { key: 'var.n', condition: { equals: 'null' }, text_true: 'Matched', text_false: 'Not matched' } } } }),
            pinButton('b1', [MACRO], { style: { label: null }, bindings: { do: { press: [MACRO] }, show: { look: { key: 'var.n', condition: { equals: 'on' } } } } }),
        ]),
        steps: [snapshot({ 'var.n': null }), snapshot({ 'var.n': 'null' }), snapshot({ 'var.n': 'on' })],
    },
    // The canvas: each control's words record where they were authored, and
    // the in-place editor finds the words beside an icon.
    words_on_the_canvas: {
        ...WORDS, edit: true, embedded: true,
        ui: onePage('canvas', [
            pinButton('b1', [MACRO], { icon: 'power' }), pinButton('b2', [MACRO], { icon: 'power', display_mode: 'icon_only' }),
            pinLabel('l1', { icon: 'info' }), pinNav('n1', 'home', { icon: 'house' }),
        ]),
        state: { 'var.s': 'a' },
    },
};

Object.assign(tests, {
    async control_words_and_icons_draw_as_today() {
        const got = await driveCases({}, WORDS_CASES);
        comparePins('words', got, WORDS_PINS.words);
    },
});

// --- Visibility ----------------------------------------------------------------

/** One label per condition, shown while its `visible_when` holds. */
const shownWhen = (id, when) => pinLabel(id, { bindings: { show: { visible_when: when } } });
const OPERATOR_SPELLINGS = ['eq', 'equals', '==', 'ne', 'not_equals', '!=', 'gt', '>', 'lt', '<', 'gte', '>=', 'lte', '<=',
    'truthy', 'falsy', 'EQ', 'between', ''];
/** The readings each operator is tried against, spelled for JSON where it cannot hold them. */
const READINGS = ['=undefined', null, 0, 1, 5, 10, -1, '5', '10', '-1', 'a', 'b', '', true, false, 'true', '=NaN'];
const VISIBLE = { raf: 'queued', fetch: {} };

const VISIBILITY_CASES = {
    // Every operator spelling against a number, a numeric word and a word,
    // over every kind of reading.
    operators: {
        ...VISIBLE,
        ui: onePage('ops', OPERATOR_SPELLINGS.flatMap((op) => [5, '5', 'a', null, true].map((target, i) =>
            shownWhen(`op_${op || 'none'}_${i}`, { key: 'var.v', operator: op || undefined, value: target })))),
        steps: READINGS.map((v) => snapshot({ 'var.v': v })),
    },
    // `all` holds when every condition does, `any` when one does; a block with
    // both holds when both do; an empty group asks nothing, so the block is a
    // condition with no key; conditions with no key, or no operator.
    blocks: {
        ...VISIBLE,
        ui: onePage('blocks', [
            shownWhen('all', { all: [{ key: 'var.a', operator: 'eq', value: 1 }, { key: 'var.b', operator: 'truthy' }] }),
            shownWhen('any', { any: [{ key: 'var.a', operator: 'eq', value: 1 }, { key: 'var.b', operator: 'truthy' }] }),
            shownWhen('both', { all: [{ key: 'var.a', operator: 'eq', value: 1 }, { key: 'var.b', operator: 'truthy' }], any: [{ key: 'var.c', operator: 'truthy' }] }),
            shownWhen('all_empty', { all: [] }), shownWhen('any_empty', { any: [] }),
            shownWhen('nokey', { operator: 'falsy' }), shownWhen('noop', { key: 'var.a', value: 1 }),
            shownWhen('mixed', { all: [{ operator: 'falsy' }, { key: 'var.a', operator: 'gte', value: 1 }] }),
            pinLabel('none'), pinLabel('empty_show', { bindings: { show: {} } }),
            pinLabel('vw_null', { bindings: { show: { visible_when: null } } }),
        ]),
        steps: [
            snapshot({}), snapshot({ 'var.a': 1 }), snapshot({ 'var.a': 1, 'var.b': 'x' }), snapshot({ 'var.b': 0, 'var.c': 1 }),
            ['state', { 'var.a': 2 }], ['raf'], ['state', { 'var.b': 1 }], ['raf'], ['state', { 'var.c': 0, 'var.z': 1 }], ['raf'],
        ],
    },
    // Only a change to a key a condition reads draws it again; a condition
    // with no key is drawn only when everything is.
    redrawn_by_its_keys: {
        ...VISIBLE,
        ui: onePage('keys', [
            shownWhen('k1', { key: 'var.a', operator: 'truthy' }),
            shownWhen('k2', { all: [{ operator: 'falsy' }, { key: 'var.b', operator: 'falsy' }] }),
        ]),
        steps: [snapshot({ 'var.a': 1 }), ['state', { 'var.x': 1 }], ['raf'], ['state', { 'var.a': 0 }], ['raf'],
            ['state', { 'var.b': 1 }], ['raf'], ['set', 'state', { 'var.a': 1 }], ['state', { 'var.q': 1 }], ['raf']],
    },
    // Master elements and an overlay's controls follow their conditions too.
    masters_and_overlays: {
        ...VISIBLE,
        ui: pinUi('mo', [
            pinPage('home', { elements: [shownWhen('h1', { key: 'var.a', operator: 'eq', value: 'x' })] }),
            pinPage('dlg', { page_type: 'overlay', elements: [shownWhen('d1', { key: 'var.a', operator: 'ne', value: 'x' })] }),
        ], { master_elements: [anyMaster('m1', '*', { bindings: { show: { visible_when: { key: 'var.a', operator: 'truthy' } } } })] }),
        steps: [snapshot({ 'var.a': 'x' }), ['nav', 'dlg'], ['state', { 'var.a': '' }], ['raf'], ['dismiss'], ['transitionend']],
    },
};

Object.assign(tests, {
    async visibility_follows_conditions_as_today() {
        const got = await driveCases({}, VISIBILITY_CASES);
        comparePins('visibility', got, VISIBILITY_PINS.visibility);
    },
});

// --- The server's frames ---------------------------------------------------------

const FRAMES = { realSend: true, audio: true, raf: 'queued', fetch: {} };
const PLAY_KEY = 'plugin.audio_player.play_request';
const framesUi = () => pinUi('frames', [
    pinPage('home', {
        elements: [
            pinLabel('l1', { bindings: { show: { value: { key: 'var.a' } } } }),
            { id: 's1', type: 'slider', bindings: { show: { value: { key: 'var.level' } } } },
            pinButton('b1', [MACRO]),
            { id: 'cc', type: 'custom', custom_file: 'card.html', grant: { variables: ['a', 'level'] } },
        ],
    }),
    pinPage('other', { elements: [pinLabel('o1')] }),
    pinPage('dlg', { page_type: 'overlay', elements: [pinLabel('d1')] }),
]);

const MESSAGE_CASES = {
    // A ping is answered; a frame of a kind the panel does not know, or with
    // no kind at all, changes nothing.
    ping_and_unknown: {
        ...FRAMES, ui: framesUi(),
        steps: [['msg', { type: 'ping' }], ['msg', { type: 'nothing.here' }], ['msg', {}], ['msg', { type: 'ping', extra: 1 }]],
    },
    // The whole state arriving: drawn at once, the loading note hidden, the
    // Simulated tag, the last sound remembered rather than played; and
    // arriving again, or with no state in it.
    snapshot: {
        ...FRAMES, ui: framesUi(), snapshot: false,
        steps: [
            ['tapFrames'],
            snapshot({ 'var.a': 'one', 'var.level': 40, 'system.simulation_active': true, [PLAY_KEY]: JSON.stringify({ id: 'r1', url: '/x.mp3' }) }),
            snapshot({ 'var.a': 'two', 'system.simulation_active': false }),
            ['msg', { type: 'state.snapshot' }],
            ['msg', { type: 'state.snapshot', state: null }],
        ],
    },
    // State changing: drawn on the next frame, the Simulated tag following its
    // key, every change told to the frames, a sound request played.
    update: {
        ...FRAMES, ui: framesUi(),
        steps: [
            snapshot({ 'var.a': 'one' }), ['raf'], ['tapFrames'],
            ['state', { 'var.a': 'two', 'other.key': 1 }], ['raf'],
            ['state', { 'system.simulation_active': true }], ['raf'],
            ['state', { 'system.simulation_active': 'yes' }], ['raf'],
            ['msg', { type: 'state.update' }], ['raf'],
            ['msg', { type: 'state.update', changes: null }], ['raf'],
            // Changes that are not an object: a list's items are keys, a string throws.
            ['msg', { type: 'state.update', changes: ['x'] }], ['raf'],
            ['msg', { type: 'state.update', changes: 'ab' }], ['raf'],
            ['fire', atEl('b1'), 'mousedown'], ['fire', atEl('b1'), 'mouseup'],
            ['state', { [PLAY_KEY]: JSON.stringify({ id: 'r2', url: '/chime.mp3' }) }], ['raf'],
            ['state', { 'var.a': 'three' }], ['state', { 'var.level': 70 }], ['raf'],
        ],
    },
    // Keys going away: drawn again, the frames told the value is gone, the
    // Simulated tag following; an empty list, no list, or not a list, nothing.
    delete: {
        ...FRAMES, ui: framesUi(),
        steps: [
            snapshot({ 'var.a': 'one', 'var.level': 20, 'system.simulation_active': true }), ['raf'], ['tapFrames'],
            ['msg', { type: 'state.delete', keys: ['var.a', 'nobody'] }], ['raf'],
            ['msg', { type: 'state.delete', keys: ['system.simulation_active'] }], ['raf'],
            ['msg', { type: 'state.delete', keys: [] }], ['raf'],
            ['msg', { type: 'state.delete' }], ['raf'],
            ['msg', { type: 'state.delete', keys: 'var.level' }], ['raf'],
        ],
    },
    // A project arriving from the server: drawn once the state has, its
    // settings taken; before the state, held.
    definition: {
        ...FRAMES, ui: framesUi(), snapshot: false, draw: false,
        steps: [
            ['msg', { type: 'ui.definition', ui: framesUi() }],
            snapshot({ 'var.a': 'one' }),
            ['msg', { type: 'ui.definition', ui: { ...framesUi(), tag: 'second', settings: { idle_timeout_seconds: 0 } } }],
            ['msg', { type: 'ui.definition', ui: { tag: 'third', pages: [pinPage('home', { elements: [pinLabel('x1')] })] } }],
            // A project with no settings: a refusal's band still reads them.
            ['render'], ['msg', { type: 'error', source_type: 'ui', message: 'After the third' }], ['wait', 6000],
        ],
    },
    // In the Programmer's Preview a served project only says which devices
    // each press reaches; on the canvas it is ignored.
    definition_embedded: {
        ...FRAMES, ui: framesUi(), embedded: true,
        steps: [['msg', { type: 'ui.definition', ui: { ...framesUi(), tag: 'served', action_devices: { b1: ['amp'] } } }]],
    },
    definition_on_the_canvas: {
        ...FRAMES, ui: framesUi(), embedded: true, edit: true,
        steps: [['msg', { type: 'ui.definition', ui: { ...framesUi(), tag: 'served' } }]],
    },
    // A file in the project's ui/ folder changed: a page running the
    // author's own markup is drawn again; any other page, a panel before its
    // state, and the Programmer's frames, are not.
    files: {
        ...FRAMES, ui: framesUi(),
        steps: [['msg', { type: 'ui.files', version: 2 }], ['nav', 'other'], ['msg', { type: 'ui.files', version: 3 }]],
    },
    files_before_the_state: { ...FRAMES, ui: framesUi(), snapshot: false, steps: [['msg', { type: 'ui.files', version: 2 }]] },
    files_embedded: { ...FRAMES, ui: framesUi(), embedded: true, steps: [['msg', { type: 'ui.files', version: 2 }]] },
    // A page change the server asks for, and one that names no page.
    navigate: {
        ...FRAMES, ui: framesUi(),
        steps: [['msg', { type: 'ui.navigate', page_id: 'dlg' }], ['msg', { type: 'ui.navigate' }], ['msg', { type: 'ui.navigate', page_id: '' }], ['msg', { type: 'ui.navigate', page_id: 'other' }]],
    },
    // A macro run, start to end, each way it can end.
    macros: {
        ...FRAMES,
        ui: onePage('macros', [pinButton('mb', [MACRO]), pinLabel('mp', { bindings: { show: { value: { source: 'macro_progress', macro: 'm1', idle_text: 'Ready' } } } })]),
        steps: [
            ...pressAndLetGo('mb'),
            ['msg', { type: 'macro.started', macro_id: 'm1', total_steps: 2 }], ['msg', { type: 'macro.progress', macro_id: 'm1', description: 'Step one', step_index: 0 }],
            ['msg', { type: 'macro.step_error', macro_id: 'm1', message: 'Amp did not answer' }], ['msg', { type: 'macro.completed', macro_id: 'm1' }],
            ['msg', { type: 'macro.started', macro_id: 'm1' }], ['msg', { type: 'macro.error', macro_id: 'm1', error: 'Failed' }],
            ['msg', { type: 'macro.started', macro_id: 'm1' }], ['msg', { type: 'macro.cancelled', macro_id: 'm1' }],
            ['wait', 6000],
        ],
    },
    // A refusal: said in the band (unless the connection refused the frame
    // before reading it) and the control put back, the one named or the one
    // last touched; and an ack that failed, or did not.
    refusals: {
        ...FRAMES, ui: framesUi(),
        steps: [
            snapshot({ 'var.level': 30 }), ['raf'],
            ['set', '_lastTouchedElementId', 's1'],
            ['msg', { type: 'error', source_type: 'ui', message: 'Amp refused', element_id: 's1' }], ['wait', 6000],
            ['msg', { type: 'error', message: 'Rate limit exceeded' }], ['wait', 6000],
            ['msg', { type: 'error', source_type: 'command', message: 'No such device' }], ['wait', 6000],
            ['msg', { type: 'command.ack', success: false, error: 'Busy' }], ['wait', 6000],
            ['msg', { type: 'state.set.ack', success: false, error: 'Read only' }], ['wait', 6000],
            ['msg', { type: 'command.ack', success: true }], ['msg', { type: 'state.set.ack' }],
            ['set', '_lastTouchedElementId', null], ['msg', { type: 'error', source_type: 'ui', message: 'Nobody' }], ['wait', 6000],
        ],
    },
    // The connection going and coming back: the status word, the offline
    // cover, touches off on the page and on an open dialog, and back on; in
    // the Programmer's Preview the word is never flashed.
    connection: {
        ...FRAMES, ui: framesUi(),
        steps: [['nav', 'dlg'], ['connection', false], ['connection', false], ['wait', 3000], ['connection', true], ['wait', 2999], ['wait', 1],
            ['connection', true], ['connection', false], ['connection', true], ['wait', 3000],
            // Lost before the word is put away: the word stays up while it is lost.
            ['connection', true], ['wait', 1000], ['connection', false], ['wait', 3000], ['connection', true], ['wait', 3000]],
    },
    connection_in_the_preview: {
        ...FRAMES, ui: framesUi(), embedded: true,
        steps: [['connection', true], ['wait', 3000], ['connection', false], ['connection', true]],
    },
};

Object.assign(tests, {
    async server_frames_handled_as_today() {
        const got = await driveCases({}, MESSAGE_CASES);
        comparePins('messages', got, MESSAGE_PINS.messages);
    },
});

// --- A button's face, its looks and the lit look -------------------------------
//
// One more group driven the same way (driveCase): every display mode with and
// without its picture, icon and chrome; the button's look in both of its forms
// through every kind of reading, with its device away and back, on the panel
// and on the design canvas; the camera preset, which borrows that look; a
// toggle's light and its words; and the lit look's accent with the text colour
// picked to read on it, on a toggle and on a page nav. Compared with
// panel_button_pins.json, recorded from the code before it moved.

const BUTTON_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_button_pins.json'), 'utf8'));
const FACE = { raf: 'queued', fetch: {}, recordDefs: true };
const PIC = 'assets://bg.png';
const DEV_KEY = 'device.d1.mode';
const AWAY = { 'device.d1.connected': false, 'device.d1.presence': 'offline' };
const BACK = { 'device.d1.connected': true, 'device.d1.presence': 'online' };

Object.assign(PANEL_STEPS, {
    // The element defaults a theme gives each control type.
    themeDefaults: (m, defaults) => { m.app.theme.elementDefaults = defaults; },
    // The accent the theme writes on the document, or none.
    accent: (m, colour) => {
        if (colour == null) document.documentElement.style.removeProperty('--panel-accent');
        else document.documentElement.style.setProperty('--panel-accent', colour);
    },
});

/** A state change drawn at the next frame. */
const drawn = (changes) => [['state', changes], ['raf']];
/** Each reading of `key` in turn, drawn. */
const readingsOf = (key, values) => values.flatMap((v) => (v === '=gone'
    ? [['msg', { type: 'state.delete', keys: [key] }], ['raf']]
    : drawn({ [key]: v })));

const DISPLAY_MODES = ['text', 'image', 'image_text', 'icon_only', undefined, 'bogus'];
/** One button per display mode for each way its own parts can be set. */
const modeButtons = () => DISPLAY_MODES.flatMap((mode, i) => [
    pinButton(`m${i}`, [MACRO], { display_mode: mode }),
    pinButton(`m${i}_pic`, [MACRO], { display_mode: mode, button_image: PIC }),
    pinButton(`m${i}_icon`, [MACRO], { display_mode: mode, icon: 'power' }),
    pinButton(`m${i}_iconpos`, [MACRO], { display_mode: mode, icon: 'power', icon_position: 'top' }),
    pinButton(`m${i}_bare`, [MACRO], { display_mode: mode, label: '', button_image: PIC, icon: 'mic' }),
    pinButton(`m${i}_frameless`, [MACRO], { display_mode: mode, frameless: true, button_image: PIC, style: { bg_color: '#123456' } }),
]);

/** A look with states: words, colours, an icon and a picture of its own, an empty and a numeric word, a blank state. */
const STATES_LOOK = (extra) => ({
    key: DEV_KEY,
    states: {
        on: { label: 'ON', bg_color: '#00ff00', icon: 'mic', icon_color: '#ff0000', button_image: 'assets://on.png' },
        off: { bg_color: '#ff0000', text_color: '#ffffff', opacity: 0.5 },
        blank: { label: '', button_image: '' },
        num: { label: 7, icon: 'power' },
        '': { label: 'NOTHING', bg_color: '#0000ff' },
    },
    default_state: 'off',
    ...extra,
});
/** The two-state form, with whichever words are given. */
const TWO_LOOK = (extra) => ({
    key: DEV_KEY, condition: { equals: 'On' },
    style_active: { bg_color: '#00ff00', label: 'Styled on', icon: 'mic', button_image: 'assets://on.png' },
    style_inactive: { bg_color: '#ff0000' },
    ...extra,
});
const looked = (id, look, extra) => pinButton(id, [MACRO], { bindings: { do: { press: [MACRO] }, show: { look } }, ...extra });
/** A button and a camera preset with each kind of look and own parts. */
const lookedControls = () => [
    looked('st', STATES_LOOK()),
    looked('st_nolabel', STATES_LOOK(), { label: '' }),
    looked('st_nodefault', STATES_LOOK({ default_state: undefined })),
    looked('st_img', STATES_LOOK(), { display_mode: 'image', button_image: PIC }),
    looked('st_imgtext', STATES_LOOK(), { display_mode: 'image_text', button_image: PIC, image_blend_mode: 'mask', image_fit: 'contain' }),
    looked('st_icononly', STATES_LOOK(), { display_mode: 'icon_only', icon: 'power' }),
    looked('st_frameless', STATES_LOOK(), { frameless: true, button_image: PIC, style: { bg_color: '#222222', text_color: '#eeeeee' } }),
    looked('st_icon', STATES_LOOK(), { icon: 'power', icon_color: '#00ffff', icon_position: 'right' }),
    // Words in its own style, which a look with states never draws.
    looked('st_style_label', STATES_LOOK(), { style: { label: 'Style words' } }),
    looked('two', TWO_LOOK()),
    looked('two_words', TWO_LOOK({ label_active: 'Live', label_inactive: 'Idle' })),
    looked('two_empty_words', TWO_LOOK({ label_active: '', label_inactive: '' })),
    looked('two_nostyle', TWO_LOOK({ style_active: { bg_color: '#00ff00' } })),
    looked('two_nostyle_nolabel', TWO_LOOK({ style_active: { bg_color: '#00ff00' } }), { label: '' }),
    looked('two_inactive_label', TWO_LOOK({ style_inactive: { label: 'Rest' } }), { label: '' }),
    looked('two_style_label', TWO_LOOK(), { style: { label: 'Own style words' } }),
    looked('two_frameless', TWO_LOOK(), { frameless: true, display_mode: 'image', button_image: PIC, image_opacity: 0.4 }),
    { id: 'cp', type: 'camera_preset', label: 'Cam', preset_number: 3, icon: 'power', bindings: { show: { look: STATES_LOOK() } } },
    { id: 'cp_two', type: 'camera_preset', bindings: { show: { look: TWO_LOOK({ label_active: 'Cam on' }) } } },
];
const LOOK_READINGS = ['on', 'off', 'blank', 'num', 'zzz', null, 'on', '=gone', 'On', 'ON', 'on'];

/** A toggle pressing a device command, with whatever words and value it names. */
const toggled = (id, extra, own) => pinButton(id, [{
    action: 'device.command', device: 'd1', command: 'power', mode: 'toggle', toggle_key: DEV_KEY, toggle_value: 'on', ...extra,
}], own);
const toggles = () => [
    toggled('t'),
    toggled('t_words', { on_label: 'Muted', off_label: 'Live' }),
    toggled('t_on_only', { on_label: 'Muted' }),
    toggled('t_off_only', { off_label: 'Live' }, { label: '' }),
    toggled('t_empty', { on_label: '', off_label: '' }),
    toggled('t_nullwords', { on_label: null, off_label: 'Live' }),
    toggled('t_novalue', { toggle_value: undefined, on_label: 'Muted' }),
    toggled('t_true', { toggle_value: true, on_label: 'T' }),
    toggled('t_num', { toggle_value: 1, on_label: 'One' }),
    toggled('t_img', { on_label: 'Muted' }, { display_mode: 'image', button_image: PIC }),
    toggled('t_imgtext', { on_label: 'Muted' }, { display_mode: 'image_text', button_image: PIC, image_blend_mode: 'multiply' }),
    toggled('t_frameless', {}, { frameless: true, button_image: PIC }),
    toggled('t_icon', { on_label: 'Muted' }, { icon: 'mic', icon_position: 'left' }),
    toggled('t_styled', {}, { style: { bg_color: '#333333', text_color: '#cccccc', opacity: 0.9 } }),
    // A border of its own, which the lit look leaves as it is.
    toggled('t_bordered', {}, { style: { border_width: 0.2, border_color: '#00ff00' } }),
    pinButton('t_list', { action: 'device.command', mode: 'toggle', toggle_key: DEV_KEY, toggle_value: 'on', on_label: 'Single' }),
    pinButton('t_looked', [{ action: 'macro', macro: 'm1', mode: 'toggle', toggle_key: DEV_KEY, toggle_value: 'on' }],
        { bindings: { do: { press: [{ action: 'macro', macro: 'm1', mode: 'toggle', toggle_key: DEV_KEY, toggle_value: 'on' }] }, show: { look: TWO_LOOK() } } }),
];
const TOGGLE_READINGS = ['on', 'off', 'ON', true, 1, '1', 1.0, null, 'on', '=gone', 'on', 'true'];

/** Accents a lit control may wear: every way a colour is written, and some that cannot be read. */
const ACCENTS = ['#fff', '#000', '#1976D2', '#00E676', '#ffff00', '#80808080', '#abcd', ' #FF0000 ', 'rgb(255, 255, 255)',
    'rgba(0, 0, 0, 0.5)', 'rgb(100% 0% 0% / 50%)', 'rgb(10,20)', 'rgb(a, b, c)', 'red', 'hsl(0, 100%, 50%)', '#12', '',
    // Near where white and near-black read equally well, a slash with no
    // space, channels out of range, a dark channel, and a number.
    '#787878', '#07e', 'rgb(100%/1 0 0)', 'rgb(0, 0, 999)', '#018690', 255];
const litToggles = () => ACCENTS.map((accent, i) => toggled(`lit${i}`, {}, { style: { accent_color: accent } }));

const BUTTON_CASES = {
    // Every display mode, with its picture, its icon (where it was put and
    // where it was not), no words and its picture and icon, and frameless.
    display_modes: { ...FACE, ui: onePage('modes', modeButtons()) },
    // The same on the design canvas, where each says which field its words came from.
    display_modes_on_the_canvas: { ...FACE, edit: true, embedded: true, ui: onePage('modes', modeButtons()) },
    // How the picture is drawn: its fit, blend and opacity, tinted by the
    // button's own colour or the theme's.
    picture_options: {
        ...FACE,
        ui: onePage('pics', [
            ['cover', 'none', undefined], ['contain', 'mask', 0.4], ['fill', 'multiply', 1], [undefined, 'screen', 0.5],
            ['contain', 'normal', 0.75], [undefined, undefined, '0.3'],
        ].map(([fit, blend, opacity], i) => pinButton(`p${i}`, [MACRO], {
            display_mode: i % 2 ? 'image' : 'image_text', button_image: PIC, image_fit: fit, image_blend_mode: blend,
            image_opacity: opacity, ...(i > 2 ? { style: { bg_color: '#336699' } } : {}),
        }))),
    },
    // Each kind of look through every kind of reading, the device away and back.
    looks_through_readings: {
        ...FACE,
        ui: onePage('looks', lookedControls()),
        steps: [...readingsOf(DEV_KEY, LOOK_READINGS), ...drawn(AWAY), ...drawn({ [DEV_KEY]: 'off' }), ...drawn(BACK),
            ...drawn({ [DEV_KEY]: 'num' }), ...drawn(AWAY), ...drawn(BACK)],
    },
    // The same on the design canvas: where an edit of each word goes.
    looks_on_the_canvas: {
        ...FACE, edit: true, embedded: true,
        ui: onePage('looks', lookedControls()),
        steps: [...readingsOf(DEV_KEY, ['on', 'blank', 'num', 'zzz', 'On', null]), ...drawn(AWAY), ...drawn(BACK)],
    },
    // A look that starts with its device away, and one that starts with a reading.
    looks_start_away: { ...FACE, state: { ...AWAY, [DEV_KEY]: 'on' }, ui: onePage('looks', lookedControls()) },
    looks_start_on: { ...FACE, state: { [DEV_KEY]: 'On' }, ui: onePage('looks', lookedControls()), steps: [...drawn({ [DEV_KEY]: 'blank' })] },
    // A toggle's light and words through every kind of reading, away and back.
    toggles_through_readings: {
        ...FACE,
        ui: onePage('toggles', toggles()),
        steps: [...readingsOf(DEV_KEY, TOGGLE_READINGS), ...drawn(AWAY), ...drawn({ [DEV_KEY]: 'off' }), ...drawn(BACK),
            ...drawn(AWAY), ...drawn({ [DEV_KEY]: 'on' }), ...drawn(BACK)],
    },
    toggles_on_the_canvas: {
        ...FACE, edit: true, embedded: true,
        ui: onePage('toggles', toggles()),
        steps: [...readingsOf(DEV_KEY, ['on', 'off', null]), ...drawn(AWAY), ...drawn(BACK)],
    },
    // The lit look: the toggle's own accent written every way, then the
    // theme's accent, then none.
    lit_accents: {
        ...FACE, state: { [DEV_KEY]: 'off' },
        ui: onePage('lit', [...litToggles(), toggled('lit_theme'), toggled('lit_theme_styled', {}, { style: { text_color: '#00ff00' } })]),
        steps: [...drawn({ [DEV_KEY]: 'on' }), ['accent', '#00E676'], ...drawn({ [DEV_KEY]: 'off' }), ...drawn({ [DEV_KEY]: 'on' }),
            ['accent', 'rgb(25, 118, 210)'], ...drawn({ [DEV_KEY]: 'ON' }), ['accent', 'nonsense'], ...drawn({ [DEV_KEY]: 'on' }),
            ['accent', null], ...drawn({ [DEV_KEY]: 'On' }), ...drawn(AWAY)],
    },
    // The looks and toggles over a theme that gives each type its own
    // colours, opacity and accent, which a state or the lit look replaces
    // and its device going away puts back.
    looks_over_a_theme: {
        ...FACE, draw: false,
        ui: onePage('themed', [...lookedControls(), ...toggles()]),
        steps: [
            ['themeDefaults', {
                button: { bg_color: '#101010', text_color: '#f0f0f0', opacity: 0.8, accent_color: '#ff00ff', image_fit: 'contain' },
                camera_preset: { bg_color: '#202020', text_color: '#e0e0e0' },
            }],
            ['render'], ...readingsOf(DEV_KEY, ['on', 'off', 'On', null, 'blank']), ...drawn(AWAY), ...drawn(BACK),
            ...drawn({ [DEV_KEY]: 'on' }), ...drawn(AWAY),
        ],
    },
    // A page nav lit while its page shows, in its own accent or the theme's.
    lit_navs: {
        ...FACE,
        ui: pinUi('navs', [
            pinPage('home', {
                elements: [
                    ...['#fff', '#1976D2', 'rgb(0 0 0)', 'teal', undefined].map((accent, i) =>
                        pinNav(`n${i}`, 'home', { highlight_current: true, style: accent === undefined ? undefined : { accent_color: accent } })),
                    pinNav('n_look', 'home', { highlight_current: true, style: { accent_color: '#ffff00' }, bindings: { show: { look: STATES_LOOK() } } }),
                    pinNav('n_other', 'other', { highlight_current: true }),
                ],
            }),
            pinPage('other', { elements: [pinNav('o1', 'home', { highlight_current: true })] }),
        ]),
        steps: [['accent', '#00E676'], ['render'], ...drawn({ [DEV_KEY]: 'on' }), ['nav', 'other'], ['accent', null], ['nav', 'home'],
            // A theme that gives a page nav its own accent and colours, which its lit look does not take.
            ['themeDefaults', { page_nav: { accent_color: '#ff8800', bg_color: '#222222' } }], ['render']],
    },
};

Object.assign(tests, {
    async button_faces_and_looks_draw_as_today() {
        const got = await driveCases({}, BUTTON_CASES);
        comparePins('button', got, BUTTON_PINS.button);
    },
});

// --- What a label's words say ---------------------------------------------------
//
// A label's own text, plain and rich; a bound value through every kind of
// reading with and without a format, rounded or not; a text condition; the
// device away and back; on the panel and on the design canvas, where each
// word says which field it came from; and a script's override of a rich
// label. Compared with panel_label_pins.json, recorded from the code before
// it moved.

const LABEL_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_label_pins.json'), 'utf8'));
const VALUE_KEY = 'device.d1.level';
const valued = (id, value, extra) => pinLabel(id, { bindings: { show: { value: { key: VALUE_KEY, ...value } } }, ...extra });
const RICH = { white_space: 'pre-wrap' };
const labelControls = () => [
    pinLabel('own_plain', { text: 'Plain <b>not bold</b> & **stars**' }),
    pinLabel('own_rich', { text: 'Rich **bold** and *it* <script>x</script> a<b & c>d **un*closed', style: RICH }),
    pinLabel('own_rich_nl', { text: 'line one\n**two**', style: { white_space: 'pre-line' } }),
    pinLabel('own_empty', { text: '' }), pinLabel('own_none', { text: undefined }),
    valued('bare', {}), valued('bare_rich', {}, { style: RICH }),
    valued('fmt', { format: 'Amp draw: {value} A' }), valued('fmt_twice', { format: '{value}/{value} $& $1' }),
    valued('fmt_none', { format: 'No placeholder' }), valued('fmt_rich', { format: '**{value}** dB' }, { style: RICH }),
    valued('fmt_num', { format: 5 }),
    valued('dec2', { format: '{value} A' }, { display_decimals: 2 }), valued('dec0', {}, { display_decimals: 0 }),
    valued('dec_neg', {}, { display_decimals: -3 }), valued('dec_huge', {}, { display_decimals: 999 }),
    valued('dec_word', {}, { display_decimals: 'lots' }), valued('dec_str', {}, { display_decimals: '1' }),
    valued('dec_frac', {}, { display_decimals: 1.6 }),
    valued('cond', { condition: { equals: '1' }, text_true: 'ON', text_false: 'OFF' }),
    valued('cond_word', { condition: { equals: 'True' }, text_true: 'Yes' }),
    valued('cond_null', { condition: { equals: 'null' }, text_true: 'is null', text_false: 'not null' }),
    valued('cond_fmt', { condition: { equals: 'on' }, text_true: 'On', text_false: 'Off', format: 'ignored {value}' }),
    valued('cond_rich', { condition: { equals: 1 }, text_true: '**hot**', text_false: '*cold*' }, { style: RICH }),
    valued('cond_empty', { condition: {}, text_true: 'T', text_false: 'F' }),
    valued('cond_false', { condition: false, format: '{value}!' }),
    // A rich label whose condition names no words, and decimals set to null.
    valued('cond_rich_none', { condition: { equals: 1 } }, { style: RICH }),
    valued('dec_null', {}, { display_decimals: null }),
];
const LABEL_READINGS = [0.06000000238418579, 1, '1', 0, -2.5, 'text 2.10', true, false, null, '=gone', 1e21, -0, 'True', 'on',
    'null', '', '$&', 3, 3, NaN, Infinity, 'on'];

const LABEL_CASES = {
    // Every label through every kind of reading, the device away and back.
    labels_through_readings: {
        ...FACE,
        ui: onePage('labels', labelControls()),
        steps: [...readingsOf(VALUE_KEY, LABEL_READINGS), ...drawn(AWAY), ...drawn({ [VALUE_KEY]: 7 }), ...drawn(BACK),
            ...drawn(AWAY), ...drawn(BACK)],
    },
    // The same on the design canvas: where an edit of each word goes.
    labels_on_the_canvas: {
        ...FACE, edit: true, embedded: true,
        ui: onePage('labels', labelControls()),
        steps: [...readingsOf(VALUE_KEY, [1, null, 'on', 0.5]), ...drawn(AWAY), ...drawn(BACK)],
    },
    // A label that starts with its device away, and one that starts with a reading.
    labels_start_away: { ...FACE, state: { ...AWAY, [VALUE_KEY]: 1 }, ui: onePage('labels', labelControls()) },
    labels_start_read: { ...FACE, state: { [VALUE_KEY]: 2.345 }, ui: onePage('labels', labelControls()) },
    // A script writes a rich label's words and takes them away again.
    rich_label_overridden: {
        ...FACE,
        ui: onePage('labels', [pinLabel('r1', { text: '**own**', style: RICH }), pinLabel('r2', { text: 'plain' })]),
        steps: [...drawn({ 'ui.r1.label': 'A **b** <i>c</i>', 'ui.r2.label': '**not** rich' }),
            ['msg', { type: 'state.delete', keys: ['ui.r1.label', 'ui.r2.label'] }], ['raf']],
    },
};

Object.assign(tests, {
    async label_words_draw_as_today() {
        const got = await driveCases({}, LABEL_CASES);
        comparePins('label', got, LABEL_PINS.label);
    },
});

// --- The picture looks: an Image's picture and a Container's ----------------------
//
// An Image's own picture, the one note it shows when a picture cannot be
// loaded and takes away when one can, through a look's pictures in both of
// its forms, every reading, its device away and back; every picture a look
// names, fetched once when the control is drawn; and a Container's state
// picture drawn as its background, faded or not, over its own background
// picture or none, taken away by a state with none. Compared with
// panel_picture_pins.json, recorded from the code before it moved.

const PICTURE_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_picture_pins.json'), 'utf8'));
const PICTURES = { ...FACE, images: true };
const pinImage = (id, extra) => ({ id, type: 'image', ...extra });
const pinGroup = (id, extra) => ({ id, type: 'group', ...extra });
/** A look with states naming pictures every way: an asset, a URL, the same one twice, a number, none, and an entry that is not one. */
const PICTURE_LOOK = (extra) => ({
    key: DEV_KEY,
    states: {
        on: { button_image: 'assets://on.png', bg_color: '#00ff00' },
        off: { bg_color: '#ff0000', opacity: 0.5 },
        alt: { button_image: 'https://example.com/alt.png', text_color: '#ffffff' },
        dup: { button_image: 'assets://on.png' },
        num: { button_image: 7 },
        empty: { button_image: '' },
        junk: 'not an appearance',
        '': { text_color: '#0000ff' },
    },
    default_state: 'off',
    ...extra,
});
/** The two-state form, a picture on each half. */
const PICTURE_TWO = (extra) => ({
    key: DEV_KEY, condition: { equals: 'On' },
    style_active: { button_image: 'assets://active.png', bg_color: '#00ff00' },
    style_inactive: { button_image: 'assets://inactive.png' },
    ...extra,
});
const pictured = (id, look, extra) => pinImage(id, { bindings: { show: { look } }, ...extra });
const imageControls = () => [
    pinImage('own', { src: 'assets://own.png' }),
    pinImage('own_label', { src: 'assets://own.png', label: 'Room photo', object_fit: 'contain' }),
    pinImage('own_url', { src: 'https://example.com/x.png', style: { bg_color: '#123456' } }),
    pinImage('none'),
    pinImage('empty_src', { src: '' }),
    pictured('st', PICTURE_LOOK(), { src: 'assets://own.png' }),
    pictured('st_nosrc', PICTURE_LOOK()),
    pictured('st_nodefault', PICTURE_LOOK({ default_state: undefined }), { src: 'assets://own.png', object_fit: 'fill' }),
    pictured('two', PICTURE_TWO(), { src: 'assets://own.png' }),
    pictured('two_half', PICTURE_TWO({ style_inactive: { bg_color: '#111111' } })),
    pictured('two_none', { key: DEV_KEY, condition: { equals: 'On' } }),
    // States written as a list, and a look whose states are not an object.
    pictured('states_list', { key: DEV_KEY, states: [{ button_image: 'assets://zero.png' }, null] }),
    pictured('states_word', { key: DEV_KEY, states: 'on', style_active: { button_image: 'assets://never.png' } }),
    // A faded background picture of its own, on a layer the picture is drawn in front of.
    pictured('st_faded', PICTURE_LOOK(), { style: { background_image: 'assets://bg.png', background_opacity: 0.5 } }),
    // Both forms written on one look, a picture named in each, one of them twice.
    pictured('both_forms', { ...PICTURE_LOOK(), style_active: { button_image: 'assets://first_half.png' },
        style_inactive: { button_image: 'assets://on.png' } }),
    // An empty label of its own, and one picture named as a number and as a word.
    pinImage('own_blank_label', { src: 'assets://own.png', label: '' }),
    pictured('num_and_word', { key: DEV_KEY, states: { a: { button_image: 7 }, b: { button_image: '7' } } }),
];
const PICTURE_READINGS = ['on', 'off', 'alt', 'dup', 'on', 'num', 'empty', 'junk', 'zzz', null, '=gone', 'On', 0, 'on'];
const IMG = (id) => `[data-element-id="${id}"] > img`;
/** A Container's look: a picture over a colour, a colour alone, a faded picture, nothing. */
const ZONE_LOOK = (extra) => ({
    key: DEV_KEY,
    states: {
        on: { button_image: 'assets://zone.png', bg_color: '#330000' },
        off: { bg_color: '#003300' },
        faded: { button_image: 'assets://faded.png', background_opacity: 0.4, background_size: 'contain' },
        '': {},
    },
    default_state: 'off',
    ...extra,
});
const zoned = (id, extra, look) => pinGroup(id, { label: id, bindings: { show: { look: look || ZONE_LOOK() } }, ...extra });
const containerControls = () => [
    zoned('g'),
    zoned('g_own', { style: { background_image: 'assets://own_bg.png', background_opacity: 0.5, bg_color: '#222222' } }),
    zoned('g_own_full', { style: { background_image: 'assets://own_bg.png', background_position: 'top' } }),
    zoned('g_fading', { style: { background_opacity: 0.3, background_size: 'stretch' } }),
    zoned('g_two', {}, PICTURE_TWO()),
    pinLabel('g_child', { parent: 'g_own' }),
    pinButton('g_child2', [MACRO], { parent: 'g_fading' }),
];
const ZONE_READINGS = ['on', 'faded', 'off', 'faded', 'on', '', 'zzz', null, '=gone', 'faded', 'On', 'on'];

const PICTURE_CASES = {
    // Each Image's own picture: drawn, not found, not found again, found, lost again.
    own_pictures: {
        ...PICTURES,
        ui: onePage('images', imageControls()),
        steps: [['event', IMG('own'), 'error'], ['event', IMG('own'), 'error'], ['event', IMG('own'), 'load'],
            ['event', IMG('own'), 'error'], ['event', IMG('own_label'), 'load'], ['event', IMG('own_url'), 'error']],
    },
    // Each Image's look through every kind of reading, the device away and back.
    image_looks_through_readings: {
        ...PICTURES,
        ui: onePage('images', imageControls()),
        steps: [...readingsOf(DEV_KEY, PICTURE_READINGS), ...drawn(AWAY), ...drawn({ [DEV_KEY]: 'alt' }), ...drawn(BACK),
            ...drawn(AWAY), ...drawn(BACK)],
    },
    // A state's picture not found, then another state's, then found; a
    // state with no picture where the Image has none of its own.
    image_looks_and_their_notes: {
        ...PICTURES,
        state: { [DEV_KEY]: 'on' },
        ui: onePage('images', imageControls()),
        steps: [['event', IMG('st'), 'error'], ['event', IMG('st_nosrc'), 'error'], ...drawn({ [DEV_KEY]: 'alt' }),
            ['event', IMG('st'), 'error'], ['event', IMG('st_nosrc'), 'load'], ...drawn({ [DEV_KEY]: 'off' }),
            ['event', IMG('st'), 'load'], ...drawn({ [DEV_KEY]: 'on' }), ['event', IMG('st_nosrc'), 'error'],
            ...drawn({ [DEV_KEY]: 'off' }), ...drawn({ [DEV_KEY]: 'alt' }),
            // A picture that answers after the Image has stopped showing it.
            ['keep', IMG('st_nosrc')], ...drawn({ [DEV_KEY]: 'off' }), ['keptEvent', 'error'], ['keptEvent', 'error'],
            ['keptEvent', 'load'], ...drawn({ [DEV_KEY]: 'on' }), ['keptEvent', 'error'],
            // ...and a new picture made while that note is up.
            ['keep', IMG('st_nosrc')], ...drawn({ [DEV_KEY]: 'off' }), ['keptEvent', 'error'], ...drawn({ [DEV_KEY]: 'alt' })],
    },
    // A look that starts with its device away, and one that starts with a reading.
    image_looks_start_away: { ...PICTURES, state: { ...AWAY, [DEV_KEY]: 'on' }, ui: onePage('images', imageControls()) },
    image_looks_start_on: { ...PICTURES, state: { [DEV_KEY]: 'On' }, ui: onePage('images', imageControls()) },
    // The looks over a theme that gives an Image and a Container their own colours.
    picture_looks_over_a_theme: {
        ...PICTURES, draw: false,
        ui: onePage('themed', [...imageControls(), ...containerControls()]),
        steps: [
            ['themeDefaults', { image: { bg_color: '#101010', opacity: 0.8 }, group: { bg_color: '#202020', text_color: '#e0e0e0' } }],
            ['render'], ...readingsOf(DEV_KEY, ['on', 'off', 'faded', null]), ...drawn(AWAY), ...drawn(BACK),
        ],
    },
    // Each Container's look through every kind of reading, the device away and back.
    container_looks_through_readings: {
        ...PICTURES,
        ui: onePage('zones', containerControls()),
        steps: [...readingsOf(DEV_KEY, ZONE_READINGS), ...drawn(AWAY), ...drawn({ [DEV_KEY]: 'on' }), ...drawn(BACK),
            ...drawn(AWAY), ...drawn(BACK)],
    },
    container_looks_start_away: { ...PICTURES, state: { ...AWAY, [DEV_KEY]: 'faded' }, ui: onePage('zones', containerControls()) },
    container_looks_on_the_canvas: {
        ...PICTURES, edit: true, embedded: true,
        ui: onePage('zones', containerControls()),
        steps: [...readingsOf(DEV_KEY, ['on', 'faded', 'off'])],
    },
};

Object.assign(tests, {
    async picture_looks_draw_as_today() {
        const got = await driveCases({}, PICTURE_CASES);
        comparePins('picture', got, PICTURE_PINS.picture);
    },
});

// --- A Page Nav -------------------------------------------------------------------
//
// What a Page Nav is called and says, with and without a page to go to; its
// press; its look's words and icon in both forms through every reading, its
// device away and back, on the panel and the canvas; lit while its page, or
// the overlay it opens, is on this panel's screen, and drawn again when an
// overlay closes; and a nav whose look fails in that redraw, in a full draw
// and in a refusal's redraw, logged while every other control still draws.
// Compared with panel_nav_pins.json, recorded from the code before it moved.

const NAV_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_nav_pins.json'), 'utf8'));
const navControls = () => [
    pinNav('n_label', 'other'),
    pinNav('n_nolabel', 'other', { label: '' }),
    pinNav('n_undef', 'other', { label: undefined }),
    pinNav('n_none', undefined),
    pinNav('n_none_nolabel', undefined, { label: '' }),
    pinNav('n_back', '$back', { highlight_current: true }),
    pinNav('n_dismiss', '$dismiss', { highlight_current: true }),
    pinNav('n_icon', 'other', { icon: 'power', icon_position: 'right', highlight_current: true }),
    pinNav('n_lit', 'home', { highlight_current: true }),
    pinNav('n_dlg', 'dlg', { highlight_current: true, label: '' }),
    pinNav('n_look', 'other', { label: '', highlight_current: true, bindings: { show: { look: STATES_LOOK() } } }),
    pinNav('n_look_home', 'home', { icon: 'mic', highlight_current: true, bindings: { show: { look: STATES_LOOK() } } }),
    pinNav('n_two', 'other', { bindings: { show: { look: TWO_LOOK({ label_active: 'Live', label_inactive: '' }) } } }),
    pinNav('n_two_bare', 'dlg', { bindings: { show: { look: TWO_LOOK({ style_active: { bg_color: '#00ff00' } }) } } }),
    pinNav('n_keyless', 'home', { highlight_current: true, bindings: { show: { look: { states: { '': { bg_color: '#ff00ff', label: 'never' } } } } } }),
    pinNav('n_look_none', undefined, { bindings: { show: { look: STATES_LOOK() } }, highlight_current: true }),
    pinNav('n_lit_blank', '', { highlight_current: true }),
    pinNav('n_styled', 'home', { highlight_current: true, style: { bg_color: '#333333', text_color: '#cccccc', accent_color: '#00ff00' } }),
    // A state whose words are written as null.
    pinNav('n_null', 'other', { bindings: { show: { look: { key: DEV_KEY, states: { nul: { label: null, bg_color: '#010101' } } } } } }),
];
const navUi = () => pinUi('navs', [
    pinPage('home', { elements: [...navControls(), pictured('n_pic', PICTURE_LOOK())] }),
    pinPage('other', { elements: [pinNav('o_home', 'home', { highlight_current: true }), pinNav('o_dlg', 'dlg', { highlight_current: true })] }),
    { ...pinPage('dlg', { elements: [pinNav('d_close', '$dismiss'), pinNav('d_dlg', 'dlg', { highlight_current: true })] }), page_type: 'overlay' },
]);
const NAV = (id) => `[data-element-id="${id}"]`;

const NAV_CASES = {
    // Every nav through every kind of reading, the device away and back.
    navs_through_readings: {
        ...FACE,
        ui: navUi(),
        steps: [...readingsOf(DEV_KEY, ['on', 'off', 'num', 'blank', 'zzz', null, '=gone', 'On', 'nul', 'on']), ...drawn(AWAY),
            ...drawn({ [DEV_KEY]: 'off' }), ...drawn(BACK), ...drawn(AWAY), ...drawn(BACK)],
    },
    // The same on the design canvas: where an edit of each word goes.
    navs_on_the_canvas: {
        ...FACE, edit: true, embedded: true,
        ui: navUi(),
        steps: [...readingsOf(DEV_KEY, ['on', 'blank', 'On', null]), ...drawn(AWAY), ...drawn(BACK)],
    },
    // A press on each kind of nav, and the moves the server answers with:
    // to an overlay, closed, opened again, back, to another page and back.
    navs_pressed_and_moved: {
        ...FACE,
        state: { [DEV_KEY]: 'on' },
        ui: navUi(),
        steps: [['click', NAV('n_label')], ['click', NAV('n_none')], ['click', NAV('n_back')], ['click', NAV('n_dismiss')],
            ['click', NAV('n_look')], ['nav', 'dlg'], ['click', NAV('d_close')], ['dismiss'], ['transitionend'],
            ['nav', 'dlg'], ['nav', 'dlg'], ['nav', '$back'], ['transitionend'], ['nav', 'other'], ['nav', 'dlg'],
            ['dismiss'], ['nav', '$back'], ['nav', 'dlg'], ['nav', '$dismiss'], ['dismissAll']],
    },
    // Lit in each control's own accent, the theme's, and none.
    navs_lit_over_a_theme: {
        ...FACE, draw: false,
        ui: navUi(),
        steps: [['themeDefaults', { page_nav: { bg_color: '#222222', text_color: '#eeeeee', accent_color: '#ff8800', opacity: 0.9 } }],
            ['accent', '#00E676'], ['render'], ...drawn({ [DEV_KEY]: 'on' }), ['nav', 'dlg'], ['dismiss'], ['accent', null],
            ['nav', 'other'], ...drawn(AWAY)],
    },
    // A nav whose look fails (its page id is not a word): in the redraw after
    // an overlay closes, in a full draw, and in a refusal's redraw of it.
    nav_looks_that_fail: {
        ...FACE,
        ui: navUi(),
        steps: [['nav', 'dlg'], ['edit', 'pages.0.elements.8.target_page', 5], ['dismiss'], ['render'],
            ...drawn({ [DEV_KEY]: 'on' }), ['msg', { type: 'error', source_type: 'macro', message: 'No luck', element_id: 'n_lit' }],
            // A nav with no words of its own left, whose page is taken away under it.
            ['edit', 'pages.0.elements.10.target_page', 0], ...drawn({ [DEV_KEY]: 'zzz' }),
            ['edit', 'pages.0.elements.10.target_page', ''], ...drawn({ [DEV_KEY]: 'blank' }),
            ['edit', 'pages.0.elements.10.bindings.show.look.states', null], ...drawn({ [DEV_KEY]: 'off' }),
            ['msg', { type: 'command.ack', success: false, error: 'Refused' }],
            ['edit', 'pages.0.elements.9.target_page', null], ['nav', 'dlg'], ['dismiss'],
            // An Image beside the navs whose look fails: drawn with the page, not with the navs.
            ...drawn({ [DEV_KEY]: 'num' }), ['nav', 'dlg'], ['dismiss'], ['render'],
            // A reading that arrives while an overlay is open, drawn on the navs
            // when it closes and on everything else at the next frame.
            ['nav', 'dlg'], ['state', { [DEV_KEY]: 'alt' }], ['dismiss'], ['raf']],
    },
};

Object.assign(tests, {
    async page_navs_draw_as_today() {
        const got = await driveCases({}, NAV_CASES);
        comparePins('nav', got, NAV_PINS.nav);
    },
});

// --- Which method draws each control type and each binding ------------------
//
// The panel asks one lookup for every control it draws (by the control's
// type) and another for every binding it draws again (by the binding's type).
// Each is driven here with every renderer, or every evaluator, replaced on a
// panel after it was made, the way a test replaces one, by a recorder that
// notes its name, whether it was handed the definition or binding asked about,
// whether it was called on the panel, and how many arguments it got. Recorded
// for each type, the panel's own and ones that only look like one (another
// case, a space, a name every object has, not a string at all): the calls,
// what came back, what went into the element map, what was logged and what
// was thrown; and every binding drawn together through the binding pass,
// which logs a failure and goes on to the next. Compared with
// panel_dispatch_pins.json, recorded from the code before the two lookups
// moved.

const DISPATCH_PINS = JSON.parse(fs.readFileSync(path.join(__dirname, 'panel_dispatch_pins.json'), 'utf8'));

/** Types that only look like one of the panel's: another case, a space, a name every object has, not a string. */
const NEAR_TYPES = ['', 'constructor', '__proto__', 'toString', 'hasOwnProperty', 'valueOf', undefined, null, 0, 1, true, false, ['x'], { x: 1 }];
const DISPATCH_CONTROL_TYPES = [
    'button', 'label', 'status_led', 'slider', 'page_nav', 'select', 'text_input', 'image', 'camera_preset',
    'list', 'matrix', 'gauge', 'level_meter', 'fader', 'group', 'clock', 'keypad', 'plugin', 'custom',
    'Button', 'BUTTON', ' button', 'button ', 'feedback', 'macro_progress', ...NEAR_TYPES, ['button'],
];
const DISPATCH_BINDING_TYPES = [
    'visible_when', 'feedback', 'toggle_look', 'label_look', 'image_look', 'nav_look', 'group_look', 'text',
    'color', 'slider_value', 'select_value', 'select_look', 'text_input_value', 'gauge_value',
    'level_meter_value', 'fader_value', 'matrix_routes', 'list_items', 'list_selected', 'macro_progress',
    'Feedback', 'FEEDBACK', ' text', 'text ', 'button', 'custom', ...NEAR_TYPES, ['text'],
];

/** A value as the pins spell it: JSON, or `undefined`. */
const spelled = (v) => String(JSON.stringify(v));

/**
 * A panel whose methods named by `pattern` (less `keep`) are recorders, with
 * what it logs collected. A recorder hands back `answer(name)`.
 */
function recordingPanel(pattern, keep, answer) {
    const app = mkApp();
    const calls = [];
    const subject = { current: null };
    for (const name of Object.getOwnPropertyNames(PanelApp.prototype)) {
        if (!pattern.test(name) || keep.includes(name)) continue;
        app[name] = function (...args) {
            calls.push([name, args[0] === subject.current, this === app, args.length]);
            return answer(name);
        };
    }
    return { app, calls, subject };
}

/** Run `fn` with the panel's console collected into `logged`; what it returned or threw. */
function loggingTo(logged, fn) {
    const own = { log: window.console.log, warn: window.console.warn, error: window.console.error };
    for (const level of Object.keys(own)) {
        window.console[level] = (...args) => logged.push(`${level} ${args.map(loggedText).join(' ')}`);
    }
    try {
        const value = fn();
        return { returned: value === null || value === undefined ? spelled(value) : (value.dataset?.marker || typeof value) };
    } catch (e) {
        return { threw: `${e && e.name}: ${e && e.message}` };
    } finally {
        Object.assign(window.console, own);
    }
}

function dispatchControls() {
    const got = {};
    const drawOne = (key, def) => {
        const { app, calls, subject } = recordingPanel(/^render[A-Z]/, ['renderElement'], (name) => {
            const node = document.createElement('div');
            node.dataset.marker = name;
            return node;
        });
        subject.current = def;
        const logged = [];
        const outcome = loggingTo(logged, () => app.renderElement(def));
        got[key] = { calls, ...outcome, mapped: Object.keys(app.elementMap), logged };
    };
    for (const type of DISPATCH_CONTROL_TYPES) drawOne(spelled(type), { id: 'c1', type });
    drawOne('no id', { type: 'button' });
    drawOne('no definition', null);
    drawOne('nothing', undefined);
    return got;
}

function dispatchBindings() {
    const got = {};
    const binding = (type) => ({ type, element: document.createElement('div'), elementDef: { id: 'e1' }, binding: {} });
    const keep = ['evaluateAllBindings'];
    for (const type of DISPATCH_BINDING_TYPES) {
        const { app, calls, subject } = recordingPanel(/^evaluate[A-Z]/, keep, () => 'drawn');
        const b = binding(type);
        subject.current = b;
        const logged = [];
        const outcome = loggingTo(logged, () => app._evaluateBinding(b));
        got[spelled(type)] = { calls, ...outcome, logged };
    }
    for (const [key, b] of [['no binding', null], ['nothing', undefined]]) {
        const { app, calls } = recordingPanel(/^evaluate[A-Z]/, keep, () => 'drawn');
        const logged = [];
        got[key] = { calls, ...loggingTo(logged, () => app._evaluateBinding(b)), logged };
    }
    // Every binding at once through the pass, the colour's evaluator failing:
    // logged, and the bindings after it still drawn.
    const { app, calls } = recordingPanel(/^evaluate[A-Z]/, keep, (name) => {
        if (name === 'evaluateColor') throw new Error('colour failed');
        return 'drawn';
    });
    app.bindings = DISPATCH_BINDING_TYPES.map(binding);
    const logged = [];
    got['the pass'] = { ...loggingTo(logged, () => app.evaluateAllBindings()), calls: calls.map(([name]) => name), logged };
    return got;
}

// --- Every binding a control registers has its evaluator --------------------
//
// A binding registered with no evaluator is drawn once, from the definition,
// and never again: the binding pass looks each binding's type up in EVALUATORS
// (modules/dispatch.js) and passes over one it does not find. Two nets, each
// covering what the other cannot see, and both compared with the table:
//
// * what the panel registers when it draws. Every control type on a page,
//   every show slot the page review says any control reads bound on it (from
//   the generated table CI holds to page_review.py, so a new slot is bound
//   without editing this), its visibility bound, and the forms that register
//   something else (a toggle with no look of its own, a label following a
//   macro's progress, a Page Nav lit by its own page, a routed matrix). It
//   sees a registration however and wherever it is written, but only on the
//   paths these controls take.
// * every type written into a registration anywhere in the panel's code, a
//   statement naming `elementDef` and a `type:`, panel.js and its modules
//   alike. It sees a path nothing here draws, but only registrations written
//   that way.
//
// A macro's progress line is the one type the pass leaves alone on purpose:
// modules/macro_runs.js draws it. A row nothing drawn here registered fails
// too: it is an evaluator nothing reaches, or a control needs one more form.

/** Types a control registers that the binding pass leaves to someone else. */
const DRAWN_ELSEWHERE = ['macro_progress'];

/** Each control type's show slots, as the page review says the panel reads them (uiBindingReach.gen.ts). */
function honoredShowSlots() {
    const gen = fs.readFileSync(path.join(__dirname, '..', '..', 'openavc', 'web', 'programmer', 'src', 'api', 'uiBindingReach.gen.ts'), 'utf8');
    const start = gen.indexOf('{', gen.indexOf('export const HONORED_SHOW_SLOTS'));
    return JSON.parse(gen.slice(start, gen.indexOf('\n}', start) + 2));
}

/** Every binding type written into a registration in the panel's code: a statement naming `elementDef` and a `type:`. */
function typesWrittenIntoRegistrations() {
    const modules = path.join(panelDir, 'modules');
    const files = [panelPath, ...fs.readdirSync(modules).filter((f) => f.endsWith('.js')).map((f) => path.join(modules, f))];
    const found = new Set();
    for (const file of files) {
        for (const statement of fs.readFileSync(file, 'utf8').split(';')) {
            if (!/\belementDef\b/.test(statement)) continue;
            for (const m of statement.matchAll(/\btype:\s*'([\w_]+)'/g)) found.add(m[1]);
        }
    }
    return found;
}

/** Every control type, every slot any control reads bound on it, and the forms that register something else. */
function everyRegistration(types) {
    const BOUND = {
        value: { key: 'var.v' },
        look: { key: 'var.l', states: { on: { bg_color: '#123456' } }, style_map: { on: { bg_color: '#123456' } } },
        items: { key_pattern: 'var.item_*' },
    };
    const show = { visible_when: { key: 'var.shown', operator: 'eq', value: true } };
    for (const slot of new Set(Object.values(honoredShowSlots()).flat())) show[slot] = BOUND[slot] || { key: `var.${slot}` };
    const elements = types.map((type) => ({ id: `all_${type}`, type, label: type, target_page: 'main', bindings: { show } }));
    elements.push(
        { id: 'toggle', type: 'button', label: 't', bindings: { do: { press: [{ action: 'state.set', key: 'var.t', mode: 'toggle', toggle_key: 'var.t', toggle_value: 'on' }] } } },
        { id: 'progress', type: 'label', text: 'p', bindings: { show: { value: { source: 'macro_progress', macro: 'm1' } } } },
        { id: 'dimmed', type: 'color_picker', label: 'd', show_brightness: true, bindings: { show: { brightness: { key: 'var.b' } } } },
        { id: 'lit_nav', type: 'page_nav', label: 'n', target_page: 'main', highlight_current: true },
        { id: 'named_rows', type: 'select', label: 'r', options: [{ label: 'One', value: '1', label_key: 'var.one' }] },
        { id: 'routed', type: 'matrix', matrix_style: 'list', matrix_config: {
            sources: [{ value: 1, label: 'A' }],
            destinations: [{ value: 1, label: 'B', route_key: 'device.sw.route_1' }],
        } },
    );
    return elements;
}

// --- A live name: the device's own name in place of a control's words --------

const NAME_KEY = 'device.d.input.001.name';
const OTHER_KEY = 'device.d.input.002.name';
const NAMER_BACK = { 'device.d.connected': true, 'device.d.presence': 'online' };
const NAMER_GONE = { 'device.d.connected': false, 'device.d.presence': 'offline' };
/** What the server sends beside the key (openavc/ui/live_names.py). */
const LIVE_NAME = { source: 'state', key: NAME_KEY, not_names: ['input 1', 'source 1'] };

/** A control with a live name, `show` beside it. Its own words are in the field its type draws. */
const namedDef = (type, { name = LIVE_NAME, words = 'Source 1', show = {}, ...extra } = {}) => ({
    id: 'n', type, [type === 'label' ? 'text' : 'label']: words, target_page: 'main',
    options: [{ label: 'A', value: '1' }], ...extra, bindings: { ...extra.bindings, show: { label: name, ...show } },
});

/** What a control says: the words on it, or for a caption beside other things, the caption. */
const said = (m) => (m.node().querySelector('.live-caption') || m.node()).textContent.trim();

/** Each name state a control goes through, and what it is to say in it. */
function namesSaid(def) {
    const m = levelMount(def, { state: { ...NAMER_BACK } });
    const steps = [[{}, 'Source 1'], [{ [NAME_KEY]: 'Input 001' }, 'Source 1'], [{ [NAME_KEY]: 'Laptop' }, 'Laptop'],
        [{ [NAME_KEY]: ' Camera ' }, 'Camera'], [NAMER_GONE, 'Camera'], [NAMER_BACK, 'Camera'], [{ [NAME_KEY]: '' }, 'Source 1'],
        [{ [NAME_KEY]: true }, 'Source 1'], [{ [NAME_KEY]: 7 }, '7'], [{ [NAME_KEY]: undefined }, 'Source 1']];
    for (const [change, want] of steps) {
        if (Object.keys(change).length) m.set(change);
        assert(said(m).includes(want) && (want === 'Source 1' || !said(m).includes('Source 1')),
            `${def.type} after ${JSON.stringify(change)}: says "${said(m)}", want "${want}"`);
    }
    return m;
}

Object.assign(tests, {
    a_live_name_is_followed_on_every_control_that_takes_one() {
        const { LIVE_NAME_TYPES } = panelModule('live_name.js');
        assert(LIVE_NAME_TYPES.length === 16, `types: ${LIVE_NAME_TYPES}`);
        for (const type of LIVE_NAME_TYPES) namesSaid(namedDef(type));
    },
    a_name_there_already_is_drawn_at_once_and_a_typed_one_comes_first() {
        for (const type of panelModule('live_name.js').LIVE_NAME_TYPES) {
            const there = levelMount(namedDef(type), { before: (app) => { app.state = { [NAME_KEY]: 'Laptop' }; } });
            assert(said(there).includes('Laptop'), `${type}: says "${said(there)}" with the name there`);
            const typed = levelMount(namedDef(type, { name: { ...LIVE_NAME, typed: 'Lectern' } }), { state: { [NAME_KEY]: 'Laptop' } });
            typed.set(NAME_KEY, 'Camera');
            assert(said(typed).includes('Lectern'), `${type}: says "${said(typed)}" with one typed`);
        }
    },
    an_empty_label_has_its_caption_appear_with_the_name() {
        for (const type of ['slider', 'fader', 'select', 'gauge', 'status_led', 'list', 'text_input']) {
            const m = levelMount(namedDef(type, { words: '' }), { state: { ...NAMER_BACK } });
            const caption = m.node().querySelector('.live-caption');
            assert(caption && caption.textContent === '', `${type}: caption "${caption && caption.textContent}" with no name`);
            m.set(NAME_KEY, 'Laptop');
            assert(caption.isConnected && caption.textContent === 'Laptop', `${type}: caption "${caption.textContent}" with one`);
        }
    },
    a_script_and_a_state_s_own_words_come_before_a_live_name() {
        const m = levelMount(namedDef('button', {
            show: { look: { key: 'var.on', states: { on: { label: 'On air' }, off: { bg_color: '#123456' } } } },
        }), { state: { [NAME_KEY]: 'Laptop', 'var.on': 'off' } });
        const says = (want, when) => assert(said(m) === want, `${when}: says "${said(m)}", want "${want}"`);
        says('Laptop', 'a state with no words');
        m.set('var.on', 'on'); says('On air', 'a state with words');
        m.set(NAME_KEY, 'Camera'); says('On air', 'renamed meanwhile');
        m.set('var.on', 'off'); says('Camera', 'back to the state with none');
        m.set('ui.n.label', 'Closed'); says('Closed', 'set by a script');
        m.set(NAME_KEY, 'Laptop'); says('Closed', 'renamed meanwhile');
        m.set('ui.n.label', undefined); says('Laptop', 'cleared by the script');
    },
    a_label_that_shows_a_value_has_no_live_name() {
        const m = levelMount(namedDef('label', { show: { value: { key: 'var.v' } } }), { state: { [NAME_KEY]: 'Laptop', 'var.v': 'Ready' } });
        assert(said(m) === 'Ready', `says "${said(m)}"`);
    },
    a_button_keeps_its_icon_when_it_is_renamed() {
        const m = levelMount(namedDef('button', { display_mode: 'icon_text', icon: 'laptop' }), { state: { ...NAMER_BACK } });
        m.set(NAME_KEY, 'Laptop');
        assert(m.node().querySelector('svg') && said(m) === 'Laptop', m.node().innerHTML);
    },
    a_dropdowns_choices_are_renamed_in_place() {
        const options = [{ label: 'One', value: '1', label_key: NAME_KEY, not_names: ['input 1'] },
            { label: 'Two', value: '2', label_key: OTHER_KEY, typed: 'Lectern' }, { label: 'Off', value: '0' }];
        const m = levelMount({ id: 'n', type: 'select', label: 'Pick', options }, { state: { ...NAMER_BACK } });
        const select = m.node().querySelector('select');
        const words = () => [...select.options].map((option) => option.textContent);
        sameWords(words(), ['One', 'Lectern', 'Off'], 'before a name');
        select.value = '1';
        m.set(NAME_KEY, 'Laptop');
        sameWords(words(), ['Laptop', 'Lectern', 'Off'], 'named');
        assert(select.isConnected && select.value === '1', `the choice moved to ${select.value}`);
        m.set(NAME_KEY, 'Input 001');
        sameWords(words(), ['One', 'Lectern', 'Off'], 'its factory name');
    },
    a_lists_own_rows_are_renamed_and_the_rows_it_finds_are_not() {
        const items = [{ label: 'One', value: '1', label_key: NAME_KEY }, { label: 'Two', value: '2' }];
        const m = levelMount({ id: 'n', type: 'list', label: 'Pick', items, bindings: { show: {
            value: { key: 'var.picked' }, items: { key_pattern: 'var.row_*' },
        } } }, { state: { 'var.picked': '1' } });
        const rows = () => [...m.node().querySelectorAll('.list-item')].map((row) => row.textContent + (row.classList.contains('active') ? '*' : ''));
        sameWords(rows(), ['One*', 'Two'], 'before a name');
        m.set(NAME_KEY, 'Laptop');
        sameWords(rows(), ['Laptop*', 'Two'], 'named, still lit');
        m.set('var.row_9', 'Found');
        sameWords(rows(), ['Found'], 'rows from its pattern');
        m.set(NAME_KEY, 'Camera');
        sameWords(rows(), ['Found'], 'a rename while it shows those');
        m.set('var.row_9', undefined);
        sameWords(rows(), ['Camera*', 'Two'], 'its own rows again');
    },
});

Object.assign(tests, {
    every_binding_a_control_registers_has_its_evaluator() {
        const { RENDERERS, EVALUATORS } = panelModule('dispatch.js');
        const app = mkApp();
        app.send = () => {};
        const logged = [];
        const drawn = loggingTo(logged, () => renderProject(app, project({ elements: everyRegistration([...RENDERERS.keys()]) })));
        assert(!drawn.threw && logged.length === 0, `drawing every control threw or logged: ${drawn.threw} ${logged.join(' | ')}`);
        const registered = new Set(app.bindings.map((b) => b.type));
        assert(registered.size > 10, `drew almost nothing: ${[...registered]}`);
        const written = typesWrittenIntoRegistrations();
        assert(written.size > 10, `the registration scan found almost nothing: ${[...written]}`);
        const missing = [...new Set([...registered, ...written])].filter((t) => !EVALUATORS.has(t) && !DRAWN_ELSEWHERE.includes(t));
        assert(missing.length === 0, `registered with no evaluator: ${missing.join(', ')}`);
        const unreached = [...EVALUATORS.keys()].filter((t) => !registered.has(t));
        assert(unreached.length === 0, `an evaluator no control drawn here registered: ${unreached.join(', ')}`);
        for (const t of DRAWN_ELSEWHERE) {
            assert(registered.has(t) && !EVALUATORS.has(t), `${t} is drawn by the pass now, or no longer registered`);
        }
    },
});

Object.assign(tests, {
    dispatch_draws_each_type_with_its_method_as_today() {
        comparePins('dispatch', { controls: dispatchControls(), bindings: dispatchBindings() }, DISPATCH_PINS.dispatch);
    },
});

// --- What a reading that is not a value draws --------------------------------
//
// One rule for every control (modules/readings.js): a value nobody reported,
// a device that is away, and, on a control that shows a number, a reading
// that does not spell one, all draw the control's placeholder. A number is
// what the platform's monitors read as one: a finite number, or text that
// spells one with spaces around it allowed; never a boolean, a blank, a word
// or a hexadecimal spelling.

const NOT_NUMBERS = ['abc', '', ' ', true, false, '0x10', 'Infinity', 'NaN', '1,000'];
const SPELLED_NUMBERS = [['55', 55], [' 7 ', 7], ['.5', 0.5], ['5.', 5], ['1e3', 1000], ['-20', -20], ['+3', 3]];

/** What a value control shows, read off its nodes, for comparing two draws. */
const SHOWN = {
    gauge: (n) => `${n.querySelector('[data-role="gauge-value"]').textContent} | arc=${n.querySelector('[data-role="gauge-fg"]').getAttribute('d')}`
        + ` | ${n.querySelector('[data-role="gauge-fg"]').getAttribute('stroke')}`,
    slider: (n) => `${n.querySelector('.slider-value').textContent} | ${n.querySelector('input').value}`
        + ` | ${n.querySelector('input').className} | ${n.querySelector('.slider-fill').getAttribute('style')}`,
    fader: (n) => `${n.querySelector('.fader-value').textContent} | ${n.querySelector('.fader-handle').className}`
        + ` | ${n.querySelector('.fader-handle').getAttribute('style')}`,
    level_meter: (n) => [...n.querySelectorAll('.meter-segment')].map((s) => s.className).join(','),
};

Object.assign(tests, {
    // A gauge, slider, fader and meter given a reading that is not a number
    // after a real one draw exactly what a reading of nothing draws; one
    // that spells a number draws that number.
    a_reading_that_is_not_a_number_draws_no_reading() {
        const KEY = 'device.d.v';
        const bound = { bindings: { show: { value: { key: KEY } } } };
        const defs = [
            { id: 'g', type: 'gauge', unit: '%', min: -100, max: 2000, ...bound },
            { id: 's', type: 'slider', unit: 'dB', min: -100, max: 2000, style: { show_value: true }, ...bound },
            { id: 'f', type: 'fader', unit: 'dB', min: -100, max: 2000, ...bound },
            { id: 'm', type: 'level_meter', min: -100, max: 2000, ...bound },
        ];
        const after40 = (def, value) => {
            const m = levelMount(def, { state: { 'device.d.connected': true, 'device.d.presence': 'online', [KEY]: 40 } });
            m.set(KEY, value);
            return SHOWN[def.type](m.node());
        };
        const wrong = [];
        for (const def of defs) {
            const nothing = after40(def, null);
            for (const value of NOT_NUMBERS) {
                const got = after40(def, value);
                if (got !== nothing) wrong.push(`${def.type} ${JSON.stringify(value)}: ${got} (no reading: ${nothing})`);
            }
            for (const [text, number] of SPELLED_NUMBERS) {
                const got = after40(def, text);
                const want = after40(def, number);
                if (got !== want) wrong.push(`${def.type} ${JSON.stringify(text)}: ${got} (${number}: ${want})`);
            }
        }
        assert(wrong.length === 0, wrong.join(' ;; '));
    },

    // On the design canvas a slider and a fader with no reading show a
    // sample in the middle of their range; a reading that is not a number
    // is no reading there too.
    a_reading_that_is_not_a_number_shows_the_design_sample() {
        const KEY = 'device.d.v';
        const bound = { bindings: { show: { value: { key: KEY } } } };
        const wrong = [];
        for (const def of [
            { id: 's', type: 'slider', min: 0, max: 10, style: { show_value: true }, ...bound },
            { id: 'f', type: 'fader', min: 0, max: 10, ...bound },
        ]) {
            const drawn = (value) => {
                const m = levelMount(def, { state: { 'device.d.connected': true, 'device.d.presence': 'online', [KEY]: 3 }, edit: true });
                m.set(KEY, value);
                return SHOWN[def.type](m.node());
            };
            const sample = drawn(undefined);
            if (drawn('abc') !== sample) wrong.push(`${def.type}: ${drawn('abc')} (sample: ${sample})`);
        }
        assert(wrong.length === 0, wrong.join(' ;; '));
    },

    // An LED lights nothing for a reading that is not there, even where its
    // colour map names the word "null".
    a_status_led_lights_nothing_without_a_reading() {
        const KEY = 'device.d.v';
        const led = { id: 'led', type: 'status_led', bindings: { show: { look: {
            key: KEY, map: { null: '#ff0000', undefined: '#00ff00', on: '#0000ff' }, default: '#9e9e9e' } } } };
        const m = levelMount(led, { state: { 'device.d.connected': true, 'device.d.presence': 'online', [KEY]: 'on' } });
        const dot = () => m.node().querySelector('.led-dot');
        const lit = () => `${dot().style.backgroundColor} ${dot().classList.contains('active')}`;
        assert(lit() === 'rgb(0, 0, 255) true', `a reported "on" lights blue, got ${lit()}`);
        m.set(KEY, null);
        assert(lit() === 'rgb(158, 158, 158) false', `a null reading lights nothing, got ${lit()}`);
        m.set(KEY, undefined);
        assert(lit() === 'rgb(158, 158, 158) false', `a missing reading lights nothing, got ${lit()}`);
    },
});

// --- A meeting at its end ---------------------------------------------------

Object.assign(tests, {
    // A meeting reads 00:00 at its end, then counts the overrun from the
    // first whole second past it: never -00:00. The countdown and the
    // overrun both count whole seconds, so on a tick that lands off the
    // second the clock reads 00:00 for two ticks.
    a_meeting_reads_00_00_at_its_end_never_minus_zero() {
        const read = (offset) => {
            const seen = [];
            withFakeTime((advance) => {
                const m = levelMount({ id: 'mt', type: 'clock', clock_mode: 'meeting', duration_minutes: 1 },
                    { state: { 'device.d.connected': true, 'device.d.presence': 'online' } });
                if (offset) { advance(offset); m.app.renderCurrentPage(); }
                advance(58000);
                for (let i = 0; i < 4; i++) { advance(1000); seen.push(m.node().textContent); }
            });
            return seen.join(' ');
        };
        const onTheSecond = read(0);
        assert(onTheSecond === '00:01 00:00 -00:01 -00:02', `ticks on the second, got ${onTheSecond}`);
        const late = read(250);
        assert(late === '00:00 00:00 -00:01 -00:02', `ticks 250 ms after it, got ${late}`);
    },
});

// --- A picture that is not text ----------------------------------------------
//
// A picture is named by text (`assets://<name>`, a URL or a path); anything
// else (a number only a hand-edited or generated file carries) names no
// picture. Every place a picture is drawn draws none for it, without
// throwing, after a picture it did draw as well as on the first draw.

Object.assign(tests, {
    a_picture_that_is_not_text_draws_no_picture() {
        const KEY = 'device.d.mode';
        const live = { 'device.d.connected': true, 'device.d.presence': 'online', [KEY]: 'pic' };
        const states = (extra) => ({ key: KEY, states: {
            pic: { button_image: 'assets://on.png', ...extra }, num: { button_image: 7 } } });
        const logged = [];
        const wrong = [];
        const check = (ok, what) => { if (!ok) wrong.push(what); };
        const own = { Image: window.Image };
        const probes = [];
        window.Image = function (...args) { const img = new own.Image(...args); probes.push(img); return img; };
        const run = loggingTo(logged, () => {
            // An Image: its own picture a number; a look's picture a number after a real one.
            const ownNum = levelMount({ id: 'own', type: 'image', src: 7 }, { state: live });
            check(!ownNum.node().querySelector('img'), 'an Image whose own picture is a number drew an <img>');
            const im = levelMount({ id: 'im', type: 'image', bindings: { show: { look: states() } } }, { state: live });
            check(/\/on\.png$/.test(im.node().querySelector('img')?.getAttribute('src') || ''), 'the real picture is drawn first');
            im.set(KEY, 'num');
            check(!im.node().querySelector('img'), 'a state picture that is a number left an <img>');
            const preloaded = probes.map((p) => p.getAttribute('src'));
            check(preloaded.length === 1 && /\/on\.png$/.test(preloaded[0]),
                `the preload fetches only the real picture, got ${JSON.stringify(preloaded)}`);

            // A button: on its own face, and on an effect layer after a real one.
            const btn = levelMount({ id: 'b', type: 'button', label: 'B', display_mode: 'image', button_image: 7 }, { state: live });
            check(!/url\(/.test(btn.node().getAttribute('style')), 'a button whose own picture is a number drew one');
            const masked = levelMount({ id: 'bm', type: 'button', label: 'B', image_blend_mode: 'mask',
                bindings: { show: { look: states() } } }, { state: live });
            check(masked.node().querySelector(':scope > .panel-button-image-layer'), 'the real picture is drawn on its layer first');
            masked.set(KEY, 'num');
            check(!masked.node().querySelector(':scope > .panel-button-image-layer'), 'a state picture that is a number kept the last layer');
            const plain = levelMount({ id: 'bp', type: 'button', label: 'B', bindings: { show: { look: states() } } }, { state: live });
            check(/on\.png/.test(plain.node().getAttribute('style')), 'the real picture is drawn on the button first');
            plain.set(KEY, 'num');
            check(!/url\(/.test(plain.node().getAttribute('style')), 'a state picture that is a number kept the last picture');

            // A Container: a faded state picture, then a number.
            const zone = levelMount({ id: 'z', type: 'group', label: 'Z',
                bindings: { show: { look: states({ background_opacity: 0.4 }) } } }, { state: live });
            check(zone.node().querySelector(':scope > .panel-bg-image-layer'), 'the faded picture is drawn first');
            zone.set(KEY, 'num');
            check(!zone.node().querySelector(':scope > .panel-bg-image-layer'), 'a state picture that is a number kept the faded layer');
            check(!/url\(/.test(zone.node().getAttribute('style')), 'a state picture that is a number drew a background');
            const zoneOwn = levelMount({ id: 'zo', type: 'group', label: 'Z', style: { background_image: 7 } }, { state: live });
            check(!/url\(/.test(zoneOwn.node().getAttribute('style')), 'a background picture that is a number drew one');
        });
        window.Image = own.Image;
        check(!run.threw, `drawing threw: ${run.threw}`);
        check(!logged.some((l) => /error/i.test(l)), `logged: ${logged.join(' | ')}`);
        assert(wrong.length === 0, wrong.join(' ;; '));
    },

    // A page whose picture is a number, its own or its theme's, is drawn
    // without one.
    a_page_picture_that_is_not_text_draws_the_page_without_it() {
        const wrong = [];
        const pageDrawn = (app) => {
            const surface = document.querySelector('#panel-root .panel-page');
            if (!surface || !app.root.querySelector('[data-element-id="b1"]')) return 'the page was not drawn';
            return surface.querySelector('.panel-page-bg-image') ? 'drew a picture layer' : null;
        };
        const logged = [];
        const own = loggingTo(logged, () => {
            const app = mkApp();
            renderProject(app, Object.assign(project({
                elements: [el('b1', 'button')], placements: { b1: { x: 0, y: 0, w: 10, h: 10 } },
                background: { image: 7, color: '#101010' },
            })));
            const problem = pageDrawn(app);
            if (problem) wrong.push(`its own picture a number: ${problem}`);
        });
        if (own.threw) wrong.push(`its own picture a number threw: ${own.threw}`);
        const themed = loggingTo(logged, () => {
            const app = mkApp();
            app.theme.inline = {
                id: 'slate', variables: { panel_bg: '#1e2a3a', pic: 7 }, element_defaults: {},
                page_defaults: { background_color: 'var(panel_bg)', background_image: 'var(pic)' },
            };
            try {
                renderProject(app, themedProject());
                const problem = pageDrawn(app);
                if (problem) wrong.push(`its theme's picture a number: ${problem}`);
            } finally {
                document.documentElement.style.removeProperty('--panel-bg');
            }
        });
        if (themed.threw) wrong.push(`its theme's picture a number threw: ${themed.threw}`);
        if (logged.some((l) => /error/i.test(l))) wrong.push(`logged: ${logged.join(' | ')}`);
        assert(wrong.length === 0, wrong.join(' ;; '));
    },
});

// --- A state label of null ---------------------------------------------------
//
// A look state whose label is null names no words: the button and the nav
// draw their own, and a label keeps the text it shows. Never the word "null".

Object.assign(tests, {
    a_null_state_label_draws_no_words() {
        const KEY = 'device.d.mode';
        const live = { 'device.d.connected': true, 'device.d.presence': 'online', [KEY]: 'a' };
        const look = { key: KEY, states: { a: { label: 'A' }, nul: { label: null, bg_color: '#010101' } } };
        const wrong = [];
        const words = (node) => node.querySelector('.panel-label-span')?.textContent ?? node.textContent;
        const cases = [
            [{ id: 'b', type: 'button', label: 'Own', bindings: { show: { look } } }, 'Own'],
            [{ id: 'n', type: 'page_nav', label: 'Go', target_page: 'elsewhere', bindings: { show: { look } } }, 'Go'],
            [{ id: 'l', type: 'label', text: 'Hello', bindings: { show: { look } } }, 'A'],
        ];
        for (const [def, want] of cases) {
            const m = levelMount(def, { state: live });
            m.set(KEY, 'nul');
            const got = words(m.node());
            if (got !== want) wrong.push(`${def.type}: drew "${got}", wanted "${want}"`);
        }
        // A label never showed a state's words: its own text stays.
        const fresh = levelMount({ id: 'l2', type: 'label', text: 'Hello', bindings: { show: { look } } },
            { state: { ...live, [KEY]: 'nul' } });
        if (words(fresh.node()) !== 'Hello') wrong.push(`label first drawn at null: drew "${words(fresh.node())}"`);
        // The two-state form with a null label in its style.
        const two = levelMount({ id: 't', type: 'button', label: 'Own', bindings: { show: { look: {
            key: KEY, condition: { equals: 'a' }, style_active: { label: null }, style_inactive: {} } } } }, { state: live });
        if (/null/.test(two.node().textContent)) wrong.push(`two-state: drew "${two.node().textContent}"`);
        assert(wrong.length === 0, wrong.join(' ;; '));
    },
});

// --- An icon that is not text -----------------------------------------------
//
// An icon is named by text (an icon's name, or `assets://<name>`); anything
// else names no icon, the same as none, and the control and its page are
// drawn without one.

Object.assign(tests, {
    an_icon_that_is_not_text_draws_no_icon() {
        const logged = [];
        const out = {};
        const run = loggingTo(logged, () => {
            const own = levelMount({ id: 'b', type: 'button', label: 'Own', icon: 7 }, { state: { 'device.d.connected': true, 'device.d.presence': 'online' } });
            out.own = own.node()?.textContent;
            out.ownIcons = own.node()?.querySelectorAll('svg, img').length;
            const look = { key: 'device.d.m', states: { a: { icon: 7, label: 'A' }, b: { label: 'B' } } };
            const st = levelMount({ id: 'c', type: 'button', label: 'Own', bindings: { show: { look } } },
                { state: { 'device.d.connected': true, 'device.d.presence': 'online', 'device.d.m': 'b' } });
            st.set('device.d.m', 'a');
            out.look = st.node()?.textContent;
            out.lookIcons = st.node()?.querySelectorAll('svg, img').length;
        });
        assert(!run.threw, `drawing threw: ${run.threw}`);
        assert(out.own === 'Own' && out.ownIcons === 0, `its own icon a number: drew "${out.own}" with ${out.ownIcons} icons`);
        assert(out.look === 'A' && out.lookIcons === 0, `a state's icon a number: drew "${out.look}" with ${out.lookIcons} icons`);
        assert(!logged.some((l) => /error/i.test(l)), `logged: ${logged.join(' | ')}`);
    },
});

// --- A state with no icon, after one with an icon --------------------------
//
// The mute button the Builder invites: Muted names an icon and Unmuted names
// none, on a control with no icon of its own. Once unmuted it shows its words
// alone, wherever the icon stood, and so does a control whose device went away.

Object.assign(tests, {
    a_state_with_no_icon_takes_the_last_states_icon_away() {
        const look = { key: 'device.d.m', states: {
            muted: { label: 'Muted', icon: 'volume-x', bg_color: '#ff0000' },
            unmuted: { label: 'Unmuted' },
        } };
        const up = { 'device.d.connected': true, 'device.d.presence': 'online', 'device.d.m': 'muted' };
        const face = (node) => ({
            icons: node.querySelectorAll(':scope > svg, :scope > img').length,
            span: !!node.querySelector(':scope > .panel-label-span'),
            text: node.textContent,
            layout: `${node.style.flexDirection}|${node.style.gap}`,
            layer: !!node.querySelector(':scope > .panel-button-image-layer'),
        });
        const rows = [
            ['left', { type: 'button', label: 'Own' }],
            ['top', { type: 'button', label: 'Own', icon_position: 'top' }],
            ['center', { type: 'button', label: 'Own', icon_position: 'center' }],
            ['picture', { type: 'button', label: 'Own', display_mode: 'image_text', button_image: '/p.png', image_blend_mode: 'mask' }],
            ['nav', { type: 'page_nav', label: 'Own', target_page: 'elsewhere' }],
        ];
        const wrong = [];
        for (const [name, def] of rows) {
            const m = levelMount({ id: name, ...def, bindings: { show: { look } } }, { state: up });
            const muted = face(m.node());
            if (muted.icons !== 1) wrong.push(`${name}: muted drew ${muted.icons} icons, not 1`);
            m.set('device.d.m', 'unmuted');
            const after = face(m.node());
            const want = { icons: 0, span: false, text: 'Unmuted', layout: '|', layer: muted.layer };
            if (JSON.stringify(after) !== JSON.stringify(want)) wrong.push(`${name}: unmuted ${JSON.stringify(after)}`);
            if (name === 'nav') continue;
            m.set('device.d.m', 'muted');
            m.set({ 'device.d.connected': false, 'device.d.presence': 'offline' });
            const away = face(m.node());
            if (away.icons !== 0 || away.span || away.text !== 'Own') wrong.push(`${name}: away ${JSON.stringify(away)}`);
        }
        assert(wrong.length === 0, wrong.join(' ;; '));
    },
});

// --- A button's own words, picture and chrome, after a state ---------------
//
// A state that names no words shows the control's own: none on a button with
// no label, never the last state's; a camera preset's number over its label,
// or over "Preset". A button whose device is away draws its own picture only
// in a display mode that draws one, and no state's picture. A frameless
// button's picture stands alone, with no gradient behind it.

Object.assign(tests, {
    a_state_naming_no_words_shows_the_controls_own() {
        const KEY = 'device.d.m';
        const up = { 'device.d.connected': true, 'device.d.presence': 'online', [KEY]: 'on' };
        const away = { 'device.d.connected': false, 'device.d.presence': 'offline' };
        const look = { key: KEY, states: { on: { label: 'ON' }, off: { bg_color: '#010101' } } };
        const two = { key: KEY, condition: { equals: 'on' }, label_active: 'Live', style_active: {}, style_inactive: {} };
        const words = (node) => node.querySelector('.panel-label-span')?.textContent ?? node.textContent;
        const rows = [
            ['button', { type: 'button', label: '', bindings: { show: { look } } }, ''],
            ['button_two_state', { type: 'button', label: '', bindings: { show: { look: two } } }, ''],
            ['preset', { type: 'camera_preset', label: 'Wide', preset_number: 3, bindings: { show: { look } } }, '3\nWide'],
            ['preset_unnamed', { type: 'camera_preset', preset_number: 4, bindings: { show: { look } } }, '4\nPreset'],
            ['preset_bare', { type: 'camera_preset', bindings: { show: { look: two } } }, 'Preset'],
        ];
        const wrong = [];
        for (const [name, def, own] of rows) {
            const m = levelMount({ id: name, ...def }, { state: up });
            const named = words(m.node());
            if (named === own) wrong.push(`${name}: the named state drew its own words "${named}"`);
            m.set(KEY, 'off');
            if (words(m.node()) !== own) wrong.push(`${name}: a state naming none drew "${words(m.node())}", wanted "${own}"`);
            m.set(KEY, 'on');
            m.set(away);
            if (words(m.node()) !== own) wrong.push(`${name}: away drew "${words(m.node())}", wanted "${own}"`);
        }
        assert(wrong.length === 0, wrong.join(' ;; '));
    },

    an_away_button_draws_its_own_picture_only_where_its_mode_does() {
        const KEY = 'device.d.m';
        const up = { 'device.d.connected': true, 'device.d.presence': 'online', [KEY]: 'a' };
        const away = { 'device.d.connected': false, 'device.d.presence': 'offline' };
        const look = { key: KEY, states: { a: { label: 'A', button_image: '/state.png' } } };
        const pictures = (node) => [node.style.backgroundImage,
            node.querySelector(':scope > .panel-button-image-layer')?.getAttribute('style') || ''].join(' | ');
        const rows = [
            ['text', { display_mode: 'text', button_image: '/own.png' }, false],
            ['icon_only', { display_mode: 'icon_only', icon: 'power', button_image: '/own.png' }, false],
            ['text_masked', { button_image: '/own.png', image_blend_mode: 'mask' }, false],
            ['image', { display_mode: 'image', button_image: '/own.png' }, true],
            ['image_text_masked', { display_mode: 'image_text', button_image: '/own.png', image_blend_mode: 'mask' }, true],
            ['none_masked', { image_blend_mode: 'mask' }, false],
        ];
        const wrong = [];
        for (const [name, own, drawsOwn] of rows) {
            const m = levelMount({ id: name, type: 'button', label: 'Own', ...own, bindings: { show: { look } } }, { state: up });
            if (!pictures(m.node()).includes('/state.png')) wrong.push(`${name}: the state drew no picture`);
            m.set(away);
            const seen = pictures(m.node());
            if (seen.includes('/state.png')) wrong.push(`${name}: away kept the state's picture: ${seen}`);
            if (seen.includes('/own.png') !== drawsOwn) {
                wrong.push(`${name}: away ${drawsOwn ? 'drew no' : 'drew its'} own picture: ${seen}`);
            }
        }
        assert(wrong.length === 0, wrong.join(' ;; '));
    },

    a_frameless_buttons_picture_draws_no_gradient() {
        const KEY = 'device.d.m';
        const up = { 'device.d.connected': true, 'device.d.presence': 'online', [KEY]: 'a' };
        const gradient = { from: '#ff0000', to: '#0000ff' };
        const look = { key: KEY, states: { a: { label: 'A', background_gradient: gradient }, b: { label: 'B' } } };
        const rows = [
            ['own', { display_mode: 'image', button_image: '/own.png', style: { background_gradient: gradient } }],
            ['faded', { display_mode: 'image', button_image: '/own.png', image_opacity: 0.5, style: { background_gradient: gradient } }],
            ['state', { display_mode: 'image', button_image: '/own.png', bindings: { show: { look } } }],
        ];
        const wrong = [];
        for (const [name, def] of rows) {
            const m = levelMount({ id: name, type: 'button', label: 'Own', frameless: true, ...def }, { state: up });
            const seen = m.node().style.backgroundImage;
            if (/gradient/.test(seen)) wrong.push(`${name}: drew ${seen}`);
            if (name !== 'faded' && !seen.includes('/own.png')) wrong.push(`${name}: drew no picture: ${seen}`);
        }
        assert(wrong.length === 0, wrong.join(' ;; '));
    },
});

const results = {};
// Awaited, so a scenario that returns a promise reports its failure instead of
// passing vacuously the moment it is called.
(async () => {
    await loadPanel(panelPath);
    patchedFetch = window.fetch;
    PanelApp = window.__openavcPanel.constructor;
    for (const [name, fn] of Object.entries(tests)) {
        // Named as it starts, so a run stopped for taking too long says which
        // scenario it was in (tests/test_panel_js.py reads the last one).
        process.stderr.write(`[scenario] ${name}\n`);
        try { await fn(); results[name] = { pass: true }; }
        catch (e) { results[name] = { pass: false, error: String(e && e.message), stack: (e && e.stack || '').split('\n').slice(0, 4).join(' | ') }; }
    }
    // Exit explicitly once stdout is flushed so jsdom/lingering timers from the
    // scenarios don't keep the process alive.
    if (process.env.PAINT_PINS_RECORD) {
        fs.writeFileSync(process.env.PAINT_PINS_RECORD, JSON.stringify(recordedPins, null, 2) + '\n');
    }
    process.stdout.write(JSON.stringify(results, null, 2), () => process.exit(0));
})();

// --- A picture that answers after the Image moved on ------------------------
//
// An Image with no picture of its own takes its <img> away for a state with
// none and makes a new one for the next picture. The old one may still be
// loading: its late answer is about a picture nobody sees any more.

Object.assign(tests, {
    a_picture_the_image_no_longer_shows_changes_nothing_when_it_answers() {
        const look = { key: 'device.d.p', states: {
            first: { button_image: 'assets://first.png' },
            none: { bg_color: '#222222' },
            second: { button_image: 'assets://second.png' },
        } };
        const m = levelMount({ id: 'pic', type: 'image', bindings: { show: { look } } },
            { state: { 'device.d.connected': true, 'device.d.presence': 'online', 'device.d.p': 'first' } });
        const old = m.node().querySelector('img');
        m.set('device.d.p', 'none');
        m.set('device.d.p', 'second');
        const now = m.node().querySelector('img');
        const notes = () => [...m.node().children].filter((c) => c.textContent === 'Image not found' && c.style.display !== 'none').length;
        assert(old && now && old !== now, 'the Image did not make a new <img> for its next picture');
        now.dispatchEvent(new window.Event('load'));
        old.dispatchEvent(new window.Event('error'));
        assert(notes() === 0, `a late failure of the old picture put ${notes()} notes over the new one`);
        assert(now.style.display !== 'none', 'the new picture was hidden by the old one failing');
        now.dispatchEvent(new window.Event('error'));
        old.dispatchEvent(new window.Event('load'));
        assert(notes() === 1, `a late load of the old picture took away the note the new one needs (${notes()} notes)`);
    },
});

// --- A linked system's state ---------------------------------------------------
//
// A peer's key (`isc.<peer>.<key>`) is drawn as any other: a control bound to
// one shows its value and follows it, and shows nothing once the peer is gone
// (the server deletes a disconnected peer's keys).

Object.assign(tests, {
    a_control_bound_to_a_linked_systems_key_draws_and_follows_it() {
        const KEY = 'isc.core.var.room_mode';
        const m = levelMount({ id: 'peer', type: 'label', text: '', bindings: { show: { value: { key: KEY } } } },
            { state: { [KEY]: 'divided' } });
        const shown = () => m.node().textContent.trim();
        assert(shown() === 'divided', `the peer's value drew, got ${JSON.stringify(shown())}`);
        m.set(KEY, 'combined');
        assert(shown() === 'combined', `the peer's change drew, got ${JSON.stringify(shown())}`);
        m.set(KEY, undefined);
        assert(shown() !== 'combined', `a peer gone leaves no stale value, got ${JSON.stringify(shown())}`);
    },
});

// --- A page with a theme of its own ----------------------------------------------
//
// The project's theme is on the document; a page's own goes on the page.

/** The project's theme and a page's: each has what the other lacks. */
const HOUSE = themeFixture('house', {
    variables: { panel_bg: '#101820', panel_text: '#e0e0e0', accent: '#2196f3', surface: '#123123', font_family: 'House Sans' },
    element_defaults: { button: { bg_color: '#123456' }, gauge: { gauge_color: 'var(accent)' } },
});
const BRAND = themeFixture('brand', {
    variables: { panel_bg: '#ffffff', panel_text: '#4d4d4d', accent: '#00bfb3', border_radius: 1 },
    element_defaults: { button: { bg_color: 'var(accent)' }, gauge: { gauge_color: 'var(accent)' } },
    page_defaults: {},
});

/** A definition whose page names `own`, with the pages and controls `more` adds. */
function ownThemeUi(own, { settings = { theme_id: 'house', accent_color: '#ff0000' }, elements, pages = [] } = {}) {
    const ui = themeUi(settings, { elements });
    if (own) ui.pages[0].theme_id = own;
    ui.pages.push(...pages);
    return ui;
}

/** One more page of `type` in a definition, with one button `id` and whatever `more` sets. */
function pageOf(type, id, more = {}) {
    const page = themeUi({}, { elements: [{ id, type: 'button', label: id }] }).pages[0];
    return { ...page, id: `${type}_${id}`, name: id, page_type: type, overlay: { type: 'dialog' }, ...more };
}

const PAGE_SURFACE = '#panel-root > .panel-page';
const onPage = (id) => document.querySelector(`[data-element-id="${id}"]`);
const colourOf = (node) => node.style.backgroundColor;
const TEAL = 'rgb(0, 191, 179)';
const HOUSE_BLUE = 'rgb(18, 52, 86)';

/** `definition` for a whole UI of a case's own making. */
async function drawUi(m, ui) {
    m.app.handleMessage({ type: 'ui.definition', ui });
    await m.wait(10);
}

Object.assign(tests, {
    async a_page_with_a_theme_of_its_own_is_drawn_in_it_and_the_others_in_the_projects() {
        const plain = pageOf('page', 'b2');
        await themeCheck({ answers: { house: HOUSE, brand: BRAND } }, async (m) => {
            m.snapshot(); await drawUi(m, ownThemeUi('brand', { pages: [plain] }));
            const page = document.querySelector(PAGE_SURFACE);
            assert(m.n === 1, `both themes are waited for and the page is drawn once, got ${m.n}`);
            assert(page.style.getPropertyValue('--panel-accent') === '#00bfb3',
                `the project's accent is for the project's theme, got ${page.style.getPropertyValue('--panel-accent')}`);
            assert(page.style.getPropertyValue('--panel-surface') === '#2a2a4a',
                `a variable it leaves out is the stylesheet's, never the project's, got ${page.style.getPropertyValue('--panel-surface')}`);
            assert(!page.style.fontFamily.includes('House Sans'), `nor is the font, got ${page.style.fontFamily}`);
            assert(colourOf(onPage('b1')) === TEAL, `a control takes its theme's default, got ${colourOf(onPage('b1'))}`);
            assert(rootVar('--panel-accent') === '#ff0000', `the document keeps the project's, got ${rootVar('--panel-accent')}`);

            m.app.navigateToPage(plain.id); await m.wait(600);
            const next = [...document.querySelectorAll(PAGE_SURFACE)].at(-1);
            assert(next.style.getPropertyValue('--panel-accent') === '', 'a page with none has nothing on it');
            assert(colourOf(onPage('b2')) === HOUSE_BLUE, `and draws in the project's, got ${colourOf(onPage('b2'))}`);
        });
    },

    async a_page_naming_the_projects_own_theme_is_drawn_as_the_others_are() {
        await themeCheck({ answers: { house: HOUSE } }, async (m) => {
            m.snapshot(); await drawUi(m, ownThemeUi('house'));
            assert(!document.querySelector('[data-page-theme]'), 'with nothing of its own on it');
            assert(m.steps.flatMap((step) => step.fx || []).length === 1, 'and the theme is asked for once');
        });
    },

    async a_page_whose_theme_cannot_be_had_is_drawn_in_the_projects() {
        await themeCheck({ answers: { house: HOUSE } }, async (m) => {
            m.snapshot(); await drawUi(m, ownThemeUi('gone'));
            assert(colourOf(onPage('b1')) === HOUSE_BLUE, `got ${colourOf(onPage('b1'))}`);
            m.app.renderCurrentPage(); await m.wait(10);
            assert(m.steps.flatMap((step) => step.fx || []).length === 2, 'and it is not asked for again at every draw');
        });
    },

    // What a state draws is worked out after the page is up, and so is what a
    // toggle lights in: both in the theme of the page the control is on.
    async what_a_state_draws_is_in_the_pages_own_theme() {
        const elements = [
            { id: 'b1', type: 'button', label: 'Mute', bindings: { show: { look: { key: 'var.m', states: { on: { label: 'Muted' } } } } } },
            { id: 'nav', type: 'page_nav', label: 'Here', target_page: 'main', highlight_current: true },
        ];
        await themeCheck({ answers: { house: HOUSE, brand: BRAND } }, async (m) => {
            m.snapshot(); await drawUi(m, ownThemeUi('brand', { elements }));
            m.app.handleMessage({ type: 'state.update', changes: { 'var.m': 'on' } }); await m.wait(10);
            assert(colourOf(onPage('b1')) === TEAL, `a look goes back to its theme's default, got ${colourOf(onPage('b1'))}`);
            assert(colourOf(onPage('nav')) === TEAL, `lit in its theme's accent, got ${colourOf(onPage('nav'))}`);
        });
    },

    async a_dialog_is_drawn_in_its_own_theme_or_the_projects_and_never_the_page_behind_its() {
        const plain = pageOf('overlay', 'd1');
        const branded = pageOf('overlay', 'd2', { theme_id: 'brand' });
        await themeCheck({ answers: { house: HOUSE, brand: BRAND } }, async (m) => {
            m.snapshot(); await drawUi(m, ownThemeUi('brand', { pages: [plain, branded] }));
            m.app.navigateToPage(plain.id); await m.wait(10);
            assert(colourOf(onPage('d1')) === HOUSE_BLUE, `one with none is the project's, got ${colourOf(onPage('d1'))}`);
            m.app.navigateToPage(branded.id); await m.wait(10);
            assert(colourOf(onPage('d2')) === TEAL, `one with its own, got ${colourOf(onPage('d2'))}`);
            const box = onPage('d2').closest('.overlay-content');
            assert(box.style.getPropertyValue('--panel-bg') === '#ffffff', 'its box has the theme too, not only the page in it');
        });
    },

    async a_sub_page_takes_the_theme_of_the_page_it_is_on_unless_it_has_its_own() {
        const plain = pageOf('subpage', 's1');
        const branded = pageOf('subpage', 's2', { theme_id: 'brand' });
        const box = (page) => [{ id: 'box', type: 'subpage_container', default_page: page.id }];
        await themeCheck({ answers: { house: HOUSE, brand: BRAND } }, async (m) => {
            m.snapshot(); await drawUi(m, ownThemeUi('brand', { elements: box(plain), pages: [plain, branded] }));
            assert(colourOf(onPage('s1')) === TEAL, `one with none follows the page, got ${colourOf(onPage('s1'))}`);
            m.app.handleMessage({ type: 'ui.subpage', container_id: 'box', page_id: branded.id }); await m.wait(10);
            m.app.handleMessage({ type: 'ui.subpage', container_id: 'box', page_id: plain.id }); await m.wait(10);
            await drawUi(m, ownThemeUi('', { elements: box(branded), pages: [plain, branded] }));
            assert(colourOf(onPage('s2')) === TEAL, `one with its own keeps it on a page in the project's, got ${colourOf(onPage('s2'))}`);
            assert(onPage('s2').closest('.subpage-content').style.getPropertyValue('--panel-bg') === '#ffffff', 'background and all');
        });
    },

    async a_pages_own_theme_that_lands_late_or_changes_draws_the_page_again() {
        const saved = themeFixture('brand', { variables: { ...BRAND.variables, accent: '#abcdef' }, element_defaults: BRAND.element_defaults });
        const answers = { house: HOUSE, brand: { after: 5000, answer: BRAND } };
        await themeCheck({ answers }, async (m) => {
            m.snapshot(); await drawUi(m, ownThemeUi('brand')); await m.wait(1000);
            assert(colourOf(onPage('b1')) === HOUSE_BLUE, `a late theme leaves no blank panel, got ${onPage('b1') && colourOf(onPage('b1'))}`);
            await m.wait(5000);
            assert(colourOf(onPage('b1')) === TEAL, `and is drawn when it lands, got ${colourOf(onPage('b1'))}`);
            answers.brand = saved;
            m.app.handleMessage({ type: 'themes.changed', theme_id: 'brand' }); await m.wait(10);
            assert(colourOf(onPage('b1')) === 'rgb(171, 205, 239)', `saved again, it is drawn as saved, got ${colourOf(onPage('b1'))}`);
        });
    },

    // Outside the page or in a document of its own, a control still draws in
    // the theme of the page it is on.
    async what_a_control_opens_or_runs_is_in_its_pages_own_theme() {
        const elements = [customDef('cc'), {
            id: 'mx', type: 'matrix', matrix_style: 'tiles',
            matrix_config: { sources: [{ value: 1, label: 'Laptop' }], destinations: [{ value: 1, label: 'Left', route_key: 'var.r' }] },
        }];
        await themeCheck({ answers: { house: HOUSE, brand: BRAND } }, async (m) => {
            m.snapshot(); await drawUi(m, ownThemeUi('brand', { elements }));
            const told = openedFrame(m.app, 'cc'); await m.settle();
            assert(toldColours(told) === 'openavc:init #4d4d4d #00bfb3', `a custom control, got ${toldColours(told)}`);
            m.app.root.querySelector('.matrix-tile').dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true }));
            const chooser = document.querySelector('.matrix-chooser');
            assert(chooser.style.getPropertyValue('--panel-text') === '#4d4d4d', `a matrix's chooser, got ${chooser.getAttribute('style')}`);
            m.app.renderCurrentPage();
        });
    },

    async a_definition_that_brings_its_themes_asks_the_server_for_none_of_them() {
        await themeCheck({ answers: { house: HOUSE } }, async (m) => {
            m.app._takeEditorView({ themes: { brand: BRAND } });
            m.snapshot(); await drawUi(m, ownThemeUi('brand'));
            assert(colourOf(onPage('b1')) === TEAL, `it is drawn in the one it brought, got ${colourOf(onPage('b1'))}`);
            assert(m.steps.flatMap((step) => step.fx || []).every((url) => !url.includes('brand')), 'and asked for nobody\'s');
        });
    },
});

// --- The picture of something outside the project ------------------------------
//
// The Programmer draws a collection with a panel of its own, handing it the
// collection's images with the definition: they are not among the project's.

Object.assign(tests, {
    // An address in it is asked for by nobody, whoever's it is.
    a_definition_that_brings_its_images_is_drawn_with_them_alone() {
        const { assetUrl } = panelModule('base_path.js');
        const { listenToBuilder } = panelModule('builder_link.js');
        const png = 'data:image/png;base64,AAAA';
        const more = `${png}") , url("http://192.0.2.1/off`;
        const drawn = [];
        listenToBuilder({
            project: () => drawn.push(['a b.png', 'gone.png', 'page.html', 'more.png', 'toString'].map((name) => assetUrl(`assets://${name}`))
                .concat(['http://192.0.2.1/off', '/api/status', 'x.png', 'data:image/png;base64,AAAA'].map((address) => assetUrl(address)))),
        });
        const ui = { pages: [], settings: {} };
        withBuilderParent(() => {
            fromBuilder({ type: 'openavc:editor-init', ui, images: { 'a b.png': png, 'page.html': 'data:text/html;base64,AAAA', 'more.png': more } });
            fromBuilder({ type: 'openavc:editor-project', ui });
        });
        assert(JSON.stringify(drawn[0]) === JSON.stringify([png, '', '', '', '', '', '', '', '']),
            `its own images, and nothing for one it does not have or that is no image, got ${JSON.stringify(drawn[0])}`);
        assert(drawn[1][0] === '/api/projects/default/assets/a%20b.png',
            `the project's images again once a definition brings none, got ${JSON.stringify(drawn[1])}`);
    },

    // What the devices report moved, told to the canvas by the Programmer.
    the_canvas_draws_what_moved_and_plays_nothing() {
        const shown = (app) => app.root.querySelector('[data-element-id="name"]').textContent;
        const element = { id: 'name', type: 'label', text: 'Amp', bindings: { show: { label: { source: 'state', key: 'device.amp.name' } } } };
        const moved = { type: 'openavc:editor-state', changes: { 'device.amp.name': 'Stage left', [PLAY]: JSON.stringify({ id: 'canvas', url: '/a.mp3' }) }, gone: [] };
        const rec = soundRecorder();
        const saved = { Audio: window.Audio, raf: window.requestAnimationFrame };
        window.Audio = rec.Audio;
        window.requestAnimationFrame = global.requestAnimationFrame = (run) => { run(); return 1; };
        try {
            withBuilderParent((posted) => {
                const { app } = textEditMount(posted, [element], 'name', { state: { 'device.amp.name': 'N1' } });
                assert(shown(app) === 'N1', `drawn with the values the definition brought, got ${shown(app)}`);
                fromBuilder(moved);
                assert(shown(app) === 'Stage left', `a value that moved is drawn, got ${shown(app)}`);
                assert(rec.made.length === 0, 'a sound a panel was asked to play is not played on the canvas');
                fromBuilder({ type: 'openavc:editor-state', changes: {}, gone: ['device.amp.name'] });
                assert(!('device.amp.name' in app.state), 'a value that went away is gone');

                app.editMode = false;
                fromBuilder(moved);
                assert(!('device.amp.name' in app.state), 'Preview hears the devices on its own socket');
            });
        } finally {
            window.Audio = saved.Audio;
            window.requestAnimationFrame = global.requestAnimationFrame = saved.raf;
        }
    },
});
