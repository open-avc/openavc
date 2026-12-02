/**
 * THE record of what a drawn page or overlay owns, and the one way all of it
 * ends.
 *
 * Every draw of a page makes one surface, and so does every overlay or
 * sidebar opened over it, and every Sub-page Container showing a sub-page
 * (modules/subpage.js); each knows the page it draws (`pageId`), the overlay
 * stack holds the overlays' surfaces, and `Surfaces` holds the page's, the
 * stack and the containers'. A control drawn on a surface registers what it
 * starts while it is on screen, on that surface:
 * - its bindings and its element-map entry (the panel's `bindings` and
 *   `elementMap` are the surface being drawn's);
 * - a timer, with `keep`: a pending send, a hold-repeat, an entry animation;
 * - anything with its own way to stop, with `onEnd`: a fader's drag (which
 *   sends its last value), a matrix gesture (which sends nothing), a clock, a
 *   frame's listener and its status waiter, the Theme Studio's name tag.
 *
 * `end()` ends all of it at once: every kept timer cleared unsent, every
 * `onEnd` run once. Something registered on a surface that has already ended
 * is ended on the spot, so a timer a control starts after its page or its
 * overlay went never runs. `onEnd` hands back what unregisters it, for
 * something that ends on its own first (a hold let go).
 *
 * The nodes a surface put on screen (`show`) go with it. A page's go when
 * the next page is drawn (`takeAway`): at once with no page transition, else
 * each animated out and removed when its own transition ends, so pages
 * changed faster than the transition each go on their own time and only the
 * page asked for stays. An overlay's are its box, which the panel takes down
 * when it closes.
 *
 * Reads no element definition: what a control registers is handed in.
 */

/** Run one end, logging rather than stopping the others when it fails. */
function runEnd(fn) {
    try { fn(); } catch (e) { console.error('Surface end failed:', e); }
}

export class Surface {
    /** `pageId`: the page this surface draws (none before the first page draw, nor with no pages). */
    constructor(pageId = null) {
        this.pageId = pageId;
        this.bindings = [];
        this.elementMap = {};
        this.nodes = [];
        this.ended = false;
        this._timers = new Set();
        this._ends = new Set();
    }

    /** A node this surface put on screen, taken away with it; returns the node. */
    show(node) {
        this.nodes.push(node);
        return node;
    }

    /**
     * A timer (setTimeout's or setInterval's) cleared when the surface ends,
     * or at once if it has; returns it. clearTimeout clears either kind: the
     * two share one list of timers.
     */
    keep(timer) {
        if (this.ended) clearTimeout(timer);
        else this._timers.add(timer);
        return timer;
    }

    /** `fn` runs once when the surface ends, or now if it has; returns what unregisters it. */
    onEnd(fn) {
        if (this.ended) {
            runEnd(fn);
            return () => {};
        }
        this._ends.add(fn);
        return () => { this._ends.delete(fn); };
    }

    /** End everything registered, once: timers cleared, each end run, bindings and element map let go. */
    end() {
        if (this.ended) return;
        this.ended = true;
        for (const timer of this._timers) clearTimeout(timer);
        this._timers.clear();
        const ends = [...this._ends];
        this._ends.clear();
        for (const fn of ends) runEnd(fn);
        this.bindings = [];
        this.elementMap = {};
    }
}

/**
 * The surfaces on screen: the page's, the overlay stack, each overlay open
 * over it a surface of its own, oldest first, and the Sub-page Containers',
 * each container showing a sub-page a surface of its own (`inside`), in the
 * order opened. While a container draws its sub-page, the controls register
 * on its surface; while an overlay draws, on the overlay's; on the page
 * otherwise (`drawing`, the innermost wins).
 */
export class Surfaces {
    constructor() {
        this.page = new Surface();
        this.overlays = [];
        this.inside = [];
        this._drawingOverlay = null;
        this._drawingInside = null;
    }

    /** The surface a control being drawn registers on. */
    get drawing() { return this._drawingInside || this._drawingOverlay || this.page; }

    /** Run `draw` with `overlay` as the surface being drawn, and return what it returns. */
    drawOn(overlay, draw) {
        const was = this._drawingOverlay;
        this._drawingOverlay = overlay;
        try { return draw(); } finally { this._drawingOverlay = was; }
    }

    /**
     * Run `draw` with `surface`, a Sub-page Container's, as the surface being
     * drawn, and return what it returns. A container inside a sub-page draws
     * inside this one's draw, and this one is the surface again after it.
     */
    drawInside(surface, draw) {
        const was = this._drawingInside;
        this._drawingInside = surface;
        try { return draw(); } finally { this._drawingInside = was; }
    }

    /** A Sub-page Container's surface is on screen from here until `letGo`. */
    hold(surface) {
        this.inside.push(surface);
    }

    /** A Sub-page Container's surface went: its container's host ended, or it was switched. */
    letGo(surface) {
        this.inside = this.inside.filter((held) => held !== surface);
    }

    /** Every surface on screen: the page's, each overlay's, oldest first, then each container's. */
    _all() {
        return [this.page, ...this.overlays, ...this.inside];
    }

    /** Every binding on screen: the page's, then each overlay's, oldest first, then each container's. */
    everyBinding() {
        const all = this._all();
        return all.length === 1 ? this.page.bindings : all.flatMap((surface) => surface.bindings);
    }

    /**
     * Every control on screen as `[element id, control]`, each copy of it:
     * the page's, then each overlay's, oldest first, then each container's.
     * A sub-page showing in two containers at once is drawn twice under the
     * same ids, and both copies are here, so what is told to a control by
     * its id (a `ui.<id>.*` override, the unavailable mark, a running macro's
     * busy state, a frame's state) is told to each.
     */
    everyControl() {
        return this._all().flatMap((surface) => Object.entries(surface.elementMap));
    }

    /** The surfaces that hold a copy of control `id`, in the order of `_all`. */
    _holders(id) {
        return this._all().filter((surface) => Object.prototype.hasOwnProperty.call(surface.elementMap, id));
    }

    /** Every copy on screen of the control with this id; the one opened last is last. */
    controlsOf(id) {
        return this._holders(id).map((surface) => surface.elementMap[id]);
    }

    /**
     * The copy of its control a binding draws: the one registered on the
     * surface the binding is on. With one copy on screen that is the control;
     * a binding found on no surface that holds one is given the copy opened
     * last.
     */
    controlOf(binding) {
        const id = binding?.elementDef?.id;
        const holders = this._holders(id);
        const last = holders[holders.length - 1];
        const home = holders.length > 1
            ? holders.find((surface) => surface.bindings.includes(binding)) || last
            : last;
        return home?.elementMap[id];
    }

    /** The bindings of one copy of control `id`: those on the surface that holds that copy. */
    bindingsOf(id, control) {
        const home = this._holders(id).find((surface) => surface.elementMap[id] === control);
        return home ? home.bindings.filter((b) => b.elementDef?.id === id) : [];
    }
}

/** Page nodes on their way out, each removed when its own transition ends. */
const LEAVING = new WeakSet();

/** Is `node` a page drawn in `root`? */
function isPageIn(root, node) {
    return node.parentNode === root && node.classList.contains('panel-page');
}

/** Animate a page out, and remove it when its own transition ends. */
function leave(node, { transition, duration }) {
    LEAVING.add(node);
    node.classList.add(`page-exit-${transition}`);
    node.style.position = 'absolute';
    node.style.inset = '0';
    setTimeout(() => node.remove(), duration);
}

/**
 * Take what `surface` put in `root` off the screen. With no transition the
 * root is emptied at once, a page still leaving included. With one, each of
 * the surface's pages animates out and is removed when its own transition
 * ends, a page already leaving keeps its own time, and anything else in the
 * root (the notice a project with no pages shows) goes at once.
 */
export function takeAway(root, surface, motion) {
    if (motion.transition === 'none') {
        root.textContent = '';
        return;
    }
    const going = surface.nodes.filter((node) => isPageIn(root, node)).filter((node) => !LEAVING.has(node));
    for (const node of going) leave(node, motion);
    for (const node of [...root.children].filter((n) => !LEAVING.has(n))) node.remove();
}
