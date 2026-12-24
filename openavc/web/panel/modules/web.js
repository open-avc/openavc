/**
 * The Web Page element: a page from another address, shown in a sandboxed
 * frame inside one element's box.
 *
 * It is not a custom control and shares none of that machinery
 * (modules/frames.js). There is NO BRIDGE: nothing is said to the page (no
 * opening message, no state, no theme, no token) and nothing it posts is
 * listened for, so it reaches nothing in the room. The node carries none of
 * the fields a bridged frame's does (`_pluginIframe` and the rest), which is
 * what keeps the panel's state pushes and theme retelling off it.
 *
 * The rules worth knowing before changing anything here:
 *
 * - WHICH ADDRESS SHOWS. One function answers, from current state, for the
 *   first draw, the binding and the override alike (`WebPage.address`): the
 *   `ui.<id>.url` override while it holds text, else the key its show.value
 *   names while that holds text, else the element's own `url`. Whatever that
 *   is passes `addressRefusal` or the box says why not. An address already
 *   showing is never loaded again.
 *
 * - THIS SERVER'S OWN ADDRESS IS NEVER SHOWN (`addressRefusal`). With
 *   allow-same-origin ticked, a page at the panel's own address is not boxed
 *   at all: it can read and rewrite the panel, and inside the Programmer the
 *   sign-in kept for the tab. Own means the address this panel was opened at
 *   (same name and port, either scheme) and, for a panel open on the system
 *   itself, any of the names a computer has for itself on that port, and an
 *   address the panel reads as relative to its own (`readsAsPanels`). Another
 *   name or port of the same computer is another address to the browser, and
 *   a page there is boxed off like any other. The Builder's field refuses by
 *   the same rule (components/ui-builder/webAddress.ts); both run
 *   tests/fixtures/web_address_cases.json.
 *
 * - THE CHECK ABOVE SEES ONLY THE ADDRESS THE FRAME IS GIVEN. A page can send
 *   its frame on anywhere afterwards (a redirect, a link, a script), and
 *   nothing tells the panel before the new page has run. Two things answer
 *   that. The server sends every file of a project's ui/ folder boxed
 *   (api/static_files.py BOXED), so the one kind of page here that somebody
 *   outside OpenAVC wrote is from no address wherever it is opened. And each
 *   time the frame loads, the panel looks whether it can see inside it, which
 *   it can only when the page is at the panel's own address with the box
 *   gone; then the frame is taken down and the box says so (`_loaded`).
 *
 * - WHAT PART OF THE PAGE SHOWS (`viewOf`, `frameBox`). The page is drawn in a
 *   frame `web_page_width` wide, scaled so that width fills the box and then
 *   by `web_zoom`, and shifted so the box starts `web_left` across and
 *   `web_top` down the page. The frame is the page's window. It is as tall
 *   as it takes to reach the bottom of the box, so a page that fits itself
 *   to its window puts the foot of its layout there, inside the box;
 *   `web_page_height` makes the window taller than that. Nothing of the
 *   page is read to do it (the browser allows none), so it is a fixed
 *   rectangle: a page that rearranges shows something else there. With
 *   none of the five set the frame is the box, unscaled.
 *
 * - SOMEBODY USING THE PAGE IS USING THE PANEL (`WebFrameWatch`). No event
 *   inside another address's page reaches this document, so the idle timer
 *   would lock the panel under a person working one. The browser does say two
 *   things: the window loses focus to the frame at the first touch, and
 *   `navigator.userActivation.isActive` reads true for a few seconds after
 *   each tap, click or key inside any frame of the page, which a page cannot
 *   fake. A page can move the focus itself, so the focus counts only with the
 *   second (where the browser has it). Both are asked only while a frame is
 *   on screen. A custom control's and a plugin element's frames are watched
 *   the same way (modules/frames.js), by a watch of their own.
 *
 * - A REDRAW DOES NOT LOAD THE PAGE AGAIN, where the browser can help it
 *   (`KeptFrames`). The panel draws the page on screen again on a save, a
 *   reconnect, a theme, a turn of the glass, and on every edit in the Builder,
 *   and a frame taken out of the document and put back loads from nothing:
 *   whoever was signed in to a device's page, or part way down it, would be
 *   put back at its start. So a frame whose surface ends for a redraw is
 *   moved aside with `Element.moveBefore`, which keeps the page in it running,
 *   and the same element drawn again with the same address, permissions and
 *   scroll lock takes it back. What part of the page shows is not part of
 *   that, so changing it in the Builder moves the view and loads nothing. A
 *   browser without `moveBefore` loads the page again, as every browser once
 *   did.
 *
 * The page review reads the code here that a Web Page element hands its
 * definition to for what it reads off it (tests/test_ui_page_review_mirrors.py),
 * so a definition is read here only through a parameter named `element`.
 */

import { applyStyle } from './paint.js';
import { boundedNumber, chosenWords } from './project_values.js';

/** What a frame may do beyond the sandbox: play without a tap, and play
 *  protected video. Never full screen: the page stays in the box it was
 *  given, so it cannot cover the panel. */
const ALLOW_FEATURES = ['autoplay', 'encrypted-media'];

// --- Which address ------------------------------------------------------------

/** The text an address source holds, or '' for one holding none. */
function addressText(value) {
    return typeof value === 'string' ? value.trim() : '';
}

/** A name a computer has for itself. */
function isOwnComputer(hostname) {
    const name = hostname.replace(/^\[|\]$/g, '').toLowerCase();
    return name === 'localhost' || name.endsWith('.localhost')
        || /^127\./.test(name) || name === '0.0.0.0'
        || name === '::1' || name === '::' || /^::ffff:7f/.test(name);
}

/** The port an address is reached on, written or not. */
function portOf(parsed) {
    if (parsed.port) return parsed.port;
    return parsed.protocol === 'https:' ? '443' : '80';
}

/** `text` read as an address, or null for text that is not one. */
function parsedOrNull(text) {
    try {
        return new URL(text);
    } catch {
        return null;
    }
}

/** `text` as an http or https address with a host, or null for anything else. */
function webAddress(text) {
    const parsed = parsedOrNull(text);
    if (!parsed?.hostname) return null;
    return ['http:', 'https:'].includes(parsed.protocol) ? parsed : null;
}

/** Whether `parsed` is an address of the system a panel open at `page` is
 *  on: the same port, at the same name or at another of a computer's names
 *  for itself. */
/** Whether `text` lands on another address where the panel reads it, against
 *  `page`, than read alone: an address written relative to the panel's own
 *  (`http:/programmer` on an http panel), which is the panel's own address. */
function readsAsPanels(text, parsed, page) {
    try {
        return new URL(text, page).href !== parsed.href;
    } catch {
        return true;
    }
}

function isOwnAddress(parsed, page) {
    if (portOf(parsed) !== portOf(page)) return false;
    if (parsed.hostname === page.hostname) return true;
    return isOwnComputer(parsed.hostname) && isOwnComputer(page.hostname);
}

/**
 * Why `address` is not shown by a panel open at `pageAddress`, or null for
 * one that is: 'none' (nothing to show), 'not_web' (not an http or https
 * address with a host) or 'own' (this server's own address; the module
 * docstring says which those are).
 */
export function addressRefusal(address, pageAddress) {
    const text = addressText(address);
    if (!text) return 'none';
    const parsed = webAddress(text);
    if (!parsed) return 'not_web';
    const page = parsedOrNull(pageAddress);
    if (!page) return null;
    return isOwnAddress(parsed, page) || readsAsPanels(text, parsed, page) ? 'own' : null;
}

/** What the box says for each refusal. */
export const REFUSAL_WORDS = {
    none: 'Web Page (no URL set)',
    not_web: 'This URL cannot be shown. A Web Page URL starts with http:// or https://.',
    own: 'This is the OpenAVC system\'s own address, which a Web Page element does not show.',
};

/** What the box says for a page that sent its frame to this server's own address. */
const MOVED_HERE = 'This page moved to the OpenAVC system\'s own address, which a Web Page element does not show.';

/** What the box says when no page has arrived after NOT_SHOWN_AFTER_MS. A
 *  refused page fires no load on every panel (the panel app's WebView after
 *  an untrusted certificate, an iPad after a refused sign-in or an http://
 *  page on an https:// panel), and the panel cannot tell a slow page from a
 *  refused one, so the frame stays in case the page arrives late. */
const NOT_SHOWN = 'This page could not be shown here.';
const NOT_SHOWN_AFTER_MS = 20000;

// --- Which part of the page ---------------------------------------------------

/**
 * The part of the page a Web Page element shows, or null for one that shows
 * the page at the box's own size: `pageWidth` (null: the box's), `pageHeight`
 * (null: as far down as the box shows), `zoom` as a factor, and `left` and
 * `top` in the page's own pixels.
 */
export function viewOf(element) {
    const pageWidth = boundedNumber('UIElement', 'web_page_width', element.web_page_width);
    const pageHeight = boundedNumber('UIElement', 'web_page_height', element.web_page_height);
    const zoom = boundedNumber('UIElement', 'web_zoom', element.web_zoom) ?? 100;
    const left = boundedNumber('UIElement', 'web_left', element.web_left) ?? 0;
    const top = boundedNumber('UIElement', 'web_top', element.web_top) ?? 0;
    const sized = pageWidth !== null || pageHeight !== null || zoom !== 100;
    const placed = left > 0 || top > 0;
    if (!sized && !placed) return null;
    return { pageWidth, pageHeight, zoom: zoom / 100, left, top };
}

/**
 * The furthest across a page drawn `pageWidth` wide a view enlarged by the
 * factor `zoom` can start: where the page's right edge meets the box's. The
 * Builder says it under From Left by its own copy of this sum
 * (components/ui-builder/webView.ts); both run
 * tests/fixtures/web_view_cases.json.
 */
export function furthestLeft(pageWidth, zoom) {
    return pageWidth - pageWidth / zoom;
}

/** To a hundredth of a pixel; the `+ 0` keeps a shift of nothing from reading -0. */
const hundredth = (n) => Math.round(n * 100) / 100 + 0;

/**
 * The frame that shows `view` in a box `boxWidth` by `boxHeight`: its own
 * `width` and `height` (the size the page is drawn at), the `scale` it is
 * drawn by and how far it is shifted, in the box's pixels. The page's whole
 * width shows at a zoom of 1, so `left` moves the view only when zoomed in,
 * and never past the page's right edge. The frame reaches the bottom of the
 * box, and further when `pageHeight` is more than that.
 */
export function frameBox(view, boxWidth, boxHeight) {
    const width = view.pageWidth ?? boxWidth;
    const scale = (boxWidth / width) * view.zoom;
    const left = Math.max(0, Math.min(view.left, furthestLeft(width, view.zoom)));
    return {
        width: hundredth(width),
        height: hundredth(Math.max(view.pageHeight ?? 0, view.top + boxHeight / scale)),
        scale: Math.round(scale * 10000) / 10000,
        shiftX: hundredth(-left * scale),
        shiftY: hundredth(-view.top * scale),
    };
}

// --- Somebody using the page --------------------------------------------------

/** How often the browser is asked whether somebody touched a frame: under the
 *  few seconds its answer stays true for. */
const ASK_EVERY_MS = 2000;

/**
 * THE panel's word that somebody is using a frame on the page (the module
 * docstring says how it can tell). `onPerson` is called for each sign of one;
 * nothing is listened to or asked while no frame is watched. The frame that
 * has the focus at a sign is the one being used (`used`): a Web Page's is
 * loaded again at its own address by the idle return.
 */
export class WebFrameWatch {
    constructor(win, onPerson) {
        this._win = win;
        this._onPerson = onPerson;
        this._frames = new Set();
        this._used = new Set();
        this._timer = null;
        // A page can move the focus by itself, so the window losing it to a
        // frame counts only while the browser also says somebody touched
        // something; a browser that cannot say has the focus alone to go by.
        this._onBlur = () => {
            if (!this._frames.has(win.document.activeElement)) return;
            const activation = win.navigator.userActivation;
            if (!activation || activation.isActive) this._sawPerson();
        };
    }

    /** Watch `iframe` until what this returns is called. */
    watch(iframe) {
        this._frames.add(iframe);
        if (this._frames.size === 1) this._start();
        return () => {
            this._used.delete(iframe);
            if (this._frames.delete(iframe) && !this._frames.size) this._stop();
        };
    }

    /** Whether somebody used `iframe` since it was last forgotten (`forgetUse`). */
    used(iframe) {
        return this._used.has(iframe);
    }

    /** Whether somebody used any frame on screen. */
    anyUsed() {
        return this._used.size > 0;
    }

    /** Every frame counts as unused again: each was loaded afresh or kept untouched. */
    forgetUse() {
        this._used.clear();
    }

    _sawPerson() {
        const active = this._win.document.activeElement;
        if (this._frames.has(active)) this._used.add(active);
        this._onPerson();
    }

    _start() {
        this._win.addEventListener('blur', this._onBlur);
        this._timer = this._win.setInterval(() => {
            if (this._win.navigator.userActivation?.isActive) this._sawPerson();
        }, ASK_EVERY_MS);
    }

    _stop() {
        this._win.removeEventListener('blur', this._onBlur);
        this._win.clearInterval(this._timer);
        this._timer = null;
    }
}

// --- A frame kept through a redraw --------------------------------------------

/**
 * The frames set aside by the surfaces that just ended for a redraw, each
 * until the element it showed is drawn again or the redraw is over (the
 * module docstring says why). A frame is kept only while it stays in the
 * document, which is what `Element.moveBefore` is for; without it nothing is
 * kept.
 */
class KeptFrames {
    constructor() {
        this._kept = [];
        this._aside = null;
    }

    /** Whether this browser can move a frame without the page in it starting over. */
    can(iframe) {
        return typeof iframe.moveBefore === 'function' && iframe.isConnected;
    }

    /** Set `iframe` aside for the element `id`, showing what `made` describes;
     *  false when it could not be moved. It is dropped once the redraw is over. */
    keep(id, made, iframe) {
        if (!this.can(iframe)) return false;
        try {
            this._place().moveBefore(iframe, null);
        } catch {
            return false;
        }
        this._kept.push({ id, made, iframe });
        if (this._kept.length === 1) setTimeout(() => this._dropAll(), 0);
        return true;
    }

    /** Whether `iframe` is set aside now, waiting for an element to take it. */
    holds(iframe) {
        return this._kept.some((kept) => kept.iframe === iframe);
    }

    /** The frame set aside for the element `id` showing what `made` describes, or null. */
    take(id, made) {
        const at = this._kept.findIndex((kept) => kept.id === id && kept.made === made);
        return at < 0 ? null : this._kept.splice(at, 1)[0].iframe;
    }

    _place() {
        if (!this._aside?.isConnected) {
            this._aside = document.createElement('div');
            this._aside.style.cssText = 'position:fixed;left:-99999px;top:0;width:10px;height:10px;overflow:hidden;';
            document.body.appendChild(this._aside);
        }
        return this._aside;
    }

    _dropAll() {
        for (const kept of this._kept.splice(0)) kept.iframe.remove();
    }
}

const keptFrames = new KeptFrames();

/** Each frame's element: the one that held it last. */
const frameHolder = new WeakMap();

// --- The element --------------------------------------------------------------

/** One drawn Web Page element: its box, and the frame or the note in it. */
class WebPage {
    constructor(host, element) {
        this.host = host;
        this.element = element;
        this.iframe = null;
        this.shown = undefined;
        this._stops = [];
        this.node = this._drawBox();
        this.node._webPage = this;
        this._watchSize();
        host.onEnd(() => this._end());
        this.refresh();
    }

    _drawBox() {
        const el = document.createElement('div');
        el.className = 'panel-element panel-web';
        el.dataset.elementId = this.element.id;
        applyStyle(el, this.host.themedStyle('web', this.element.style));
        return el;
    }

    /** The address to show now (the module docstring's order). */
    address() {
        const state = this.host.state() || {};
        const bound = this.element.bindings?.show?.value?.key;
        return addressText(state[`ui.${this.element.id}.url`])
            || (bound ? addressText(state[bound]) : '')
            || addressText(this.element.url);
    }

    /** Show the address current state names, unless it is showing already. */
    refresh() {
        const address = this.address();
        if (address === this.shown) return;
        this.shown = address;
        this._empty();
        const refusal = addressRefusal(address, this.host.pageAddress());
        if (refusal) this._say(REFUSAL_WORDS[refusal]);
        else this._open(address);
    }

    _empty() {
        for (const stop of this._stops.splice(0)) stop();
        this.iframe = null;
        this.node.classList.remove('content-missing');
        this.node.textContent = '';
    }

    _say(words) {
        this.node.classList.add('content-missing');
        const note = document.createElement('div');
        note.className = 'web-note panel-note';
        note.textContent = words;
        this.node.appendChild(note);
    }

    _open(address) {
        const sandbox = ['allow-scripts', ...this._permissions()].join(' ');
        const locked = this.element.web_scroll_lock === true;
        this._made = [address, sandbox, locked].join('\n');
        const kept = keptFrames.take(this.element.id, this._made);
        if (kept) this._takeBack(kept, address, sandbox, locked);
        else this._load(address, sandbox, locked);
    }

    /** A new frame, loading `address`. */
    _load(address, sandbox, locked) {
        const iframe = document.createElement('iframe');
        // setAttribute rather than `iframe.sandbox = ...`: the sandbox is what
        // boxes the page off, and under jsdom only the attribute can be read back.
        iframe.setAttribute('sandbox', sandbox);
        iframe.setAttribute('allow', ALLOW_FEATURES.join('; '));
        // Set before the address: a frame takes its scroll lock when it loads.
        if (locked) iframe.setAttribute('scrolling', 'no');
        iframe.className = 'web-frame';
        const loading = document.createElement('div');
        loading.className = 'web-loading panel-note';
        loading.textContent = 'Loading page...';
        const notShown = setTimeout(() => {
            loading.textContent = NOT_SHOWN;
            this.node.classList.add('content-missing');
        }, NOT_SHOWN_AFTER_MS);
        const arrived = () => {
            clearTimeout(notShown);
            this.node.classList.remove('content-missing');
            loading.remove();
        };
        this._stops.push(arrived);
        this._hold(iframe, arrived);
        iframe.src = address;
        this.node.append(iframe, loading);
        this._fit();
    }

    /** The frame the last draw of this element left, with its page still
     *  running. It can only be moved into a box that is in the document, and
     *  the box is drawn before it is put there, so the move waits for the
     *  draw to finish; a box still not there gets a new frame. */
    _takeBack(iframe, address, sandbox, locked) {
        this._hold(iframe);
        queueMicrotask(() => {
            if (this.iframe !== iframe) {
                // Let go before it was put back. Set aside again by a redraw
                // that followed, or taken by its draw, it is not this one's.
                if (frameHolder.get(iframe) === this && !keptFrames.holds(iframe)) iframe.remove();
                return;
            }
            if (this.node.isConnected && iframe.isConnected) {
                this.node.moveBefore(iframe, null);
                this._fit();
                return;
            }
            this._empty();
            iframe.remove();
            this._load(address, sandbox, locked);
        });
    }

    /** `iframe` is this element's: watched for somebody using it, and looked
     *  at each time a page arrives in it, until the element shows something else. */
    _hold(iframe, onLoad = () => {}) {
        const loaded = () => {
            onLoad();
            this._loaded(iframe);
        };
        iframe.addEventListener('load', loaded);
        this._stops.push(() => iframe.removeEventListener('load', loaded), this.host.watch(iframe));
        this.iframe = iframe;
        frameHolder.set(iframe, this);
    }

    /** The permissions ticked on the element that a frame is given: the ones
     *  the project schema offers, and no other word a project may hold. */
    _permissions() {
        return chosenWords('UIElement', 'sandbox_permissions', this.element.sandbox_permissions);
    }

    /** A page arrived in the frame. One this document can see into is at the
     *  panel's own address with nothing boxing it off, wherever the frame was
     *  first sent: it comes down. */
    _loaded(iframe) {
        if (iframe !== this.iframe || !seesInside(iframe)) return;
        this._empty();
        this._say(MOVED_HERE);
    }

    /** Draw the frame over the part of the page the element shows, again
     *  whenever the box changes size. */
    _watchSize() {
        if (typeof ResizeObserver === 'undefined') return;
        const observer = new ResizeObserver(() => this._fit());
        observer.observe(this.node);
        this.host.onEnd(() => observer.disconnect());
    }

    _fit() {
        if (!this.iframe) return;
        const view = viewOf(this.element);
        if (!view) {
            // No part chosen: the frame is the box, as the stylesheet draws
            // it. A frame kept from a draw that chose one is put back to that.
            this.iframe.removeAttribute('style');
            return;
        }
        const { clientWidth: boxWidth, clientHeight: boxHeight } = this.node;
        // A box not laid out yet has no size to fit to.
        if (!boxWidth || !boxHeight) return;
        const box = frameBox(view, boxWidth, boxHeight);
        const style = this.iframe.style;
        style.position = 'absolute';
        style.left = '0';
        style.top = '0';
        style.width = `${box.width}px`;
        style.height = `${box.height}px`;
        style.transformOrigin = '0 0';
        style.transform = `translate(${box.shiftX}px, ${box.shiftY}px) scale(${box.scale})`;
    }

    /** The surface this element is drawn on ended. For a redraw, the frame is
     *  set aside for the element's next draw rather than thrown away, unless
     *  the panel is starting over and somebody used the page (`keeps`). */
    _end() {
        const iframe = this.iframe;
        const kept = iframe && this.host.keeps(iframe) && keptFrames.keep(this.element.id, this._made, iframe);
        for (const stop of this._stops.splice(0)) stop();
        this.iframe = null;
        if (!kept) this.node.textContent = '';
        this.shown = undefined;
    }
}

/** Whether this document can read the address of the page in `iframe`: true
 *  only for a page at this document's own address in a frame that kept it. */
function seesInside(iframe) {
    try {
        return /^https?:/.test(iframe.contentWindow.location.href);
    } catch {
        return false;
    }
}

/**
 * Whether a frame outlasts the surface it is on ending: when what ends is
 * drawn again at once (`redrawing`), unless the panel is starting over (its
 * idle return) and somebody used the page, which then loads afresh at its
 * own address.
 */
export function keepsFrame(redrawing, startingOver, used) {
    if (!redrawing) return false;
    return !(startingOver && used);
}

/**
 * A Web Page element drawn: its node. The `host` is the panel, asked when the
 * element needs it: `state()`, `pageAddress()`, `themedStyle(type, style)`,
 * `watch(iframe)` (a WebFrameWatch's), `keeps(iframe)` (whether the frame
 * outlasts the surface ending, `keepsFrame`) and `onEnd(fn)` for the surface
 * it is drawn on.
 */
export function drawWebPage(host, element) {
    return new WebPage(host, element).node;
}

/** Show the address current state names on the Web Page element drawn as
 *  `node`; false for a node that is no Web Page element. */
export function showCurrentAddress(node) {
    if (!node?._webPage) return false;
    node._webPage.refresh();
    return true;
}
