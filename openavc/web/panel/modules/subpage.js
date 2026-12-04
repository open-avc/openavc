/**
 * Sub-page Containers: the box on a page that shows one sub-page, and the
 * switch that shows it another.
 *
 * A sub-page is a page of type `subpage` (modules/pages.js `isSubpage`): no
 * page move lands on it, and it is drawn only here, inside a container's
 * box, by the code that draws any page. Each container showing one has a
 * surface of its own (modules/surface.js), so everything the sub-page's
 * controls start (bindings, timers, a drag) ends with it: when the surface
 * the container was drawn on ends (a page, an overlay, or the sub-page of a
 * container around it), and when the container is switched.
 *
 * Which sub-page a container shows: the one it was last switched to
 * (`show`, the `ui.subpage` frame), else its default, else nothing. The
 * switch is remembered per container id while this panel is open, whether or
 * not the container was on screen when it came, so a page drawn again, or
 * drawn for the first time after a macro switched it, shows what was asked
 * for. It is forgotten when the panel goes idle (`backToDefaults`), when a
 * new definition changes, moves or takes away the container
 * (`takeDefinition`), and when Preview moves to another page (`showOnly`). A
 * panel opened afresh starts on the defaults.
 *
 * A sub-page never draws inside itself. Each container knows the sub-pages
 * it is drawn under (`under`); one of those is not drawn in it again, as its
 * default or by a switch, and the box stays as it was or empty, with a
 * warning in the console. A switch every copy on screen refuses that way is
 * not remembered either, so the container keeps what it was switched to
 * before.
 *
 * The same sub-page may show in two containers at once, and a container on
 * a sub-page shown twice is itself on screen twice: `_open` holds a list per
 * container id, and a switch moves every one of them.
 *
 * The panel lends what this asks and reads (`host`), each at call time:
 * `pages()`, the definition's; `surfaces()`, the Surfaces; `drawPage(page,
 * node)`, which draws a sub-page's content into a node; and
 * `switched(boxes)`, told after a switch drew, for what a page draw does
 * once its page is on the document.
 */

import { isSubpage } from './pages.js';
import { PAGE_RULES } from './project_values.gen.js';
import { Surface } from './surface.js';

/** Each Sub-page Container of a definition by id, as the text of the element
 *  and the page holding it (none for a master element): what a new
 *  definition is compared by. */
function containersIn(ui) {
    const held = [
        ...(ui?.pages || []).flatMap((page) => (page?.elements || []).map((element) => [element, page.id])),
        ...(ui?.master_elements || []).map((element) => [element, null]),
    ];
    return new Map(held
        .filter(([element]) => element?.type === PAGE_RULES.subpage_container)
        .map(([element, pageId]) => [element.id, JSON.stringify([pageId, element])]));
}

/**
 * Keep `content` the shape of the screen inside its box, as large as fits
 * and centred by the box, for as long as `surface` lasts: a sub-page laid
 * out for the screen then keeps its proportions in a box of another shape.
 */
function keepScreenShape(content, surface) {
    const fit = () => {
        const box = content.parentNode.getBoundingClientRect();
        if (!box.width || !box.height) return;
        const shape = window.innerWidth / window.innerHeight;
        const width = Math.min(box.width, box.height * shape);
        content.style.width = `${width}px`;
        content.style.height = `${width / shape}px`;
    };
    if (typeof ResizeObserver === 'function') {
        const watch = new ResizeObserver(fit);
        watch.observe(content.parentNode);
        surface.onEnd(() => watch.disconnect());
    }
    fit();
}

export class SubpageContainers {
    constructor(host) {
        this._host = host;
        // Container id -> the sub-page it was last switched to.
        this._switchedTo = new Map();
        // Container id -> each copy of it on screen.
        this._open = new Map();
        // The sub-pages being drawn, outermost first.
        this._drawing = [];
        // Where Preview last showed, as previewAt compares it.
        this._previewed = null;
    }

    /**
     * A container being drawn opens in `box`, on the surface being drawn.
     * `container` is what its element says: `{ id, defaultPage, fit }`.
     */
    open(container, box) {
        this._start({ container, box, on: this._host.surfaces().drawing, under: [...this._drawing] });
    }

    /**
     * Show the sub-page `pageId` in every copy of the container on screen
     * that can show it, and remember it for the next time the container is
     * drawn. A page that is no sub-page is refused and changes nothing, and
     * so is one every copy on screen is drawn under.
     */
    show(containerId, pageId) {
        const page = this._subpage(pageId);
        if (!page) {
            console.warn('ui.subpage names a page that is not a sub-page:', pageId);
            return;
        }
        const copies = [...this._copies(containerId)];
        const able = copies.filter((copy) => !this._inside(copy, page));
        if (copies.length && !able.length) return;
        this._switchedTo.set(containerId, pageId);
        const boxes = able.filter((copy) => this._switch(copy, page)).map((copy) => copy.box);
        if (boxes.length) this._host.switched(boxes);
    }

    /**
     * Every container back on its Default Sub-page, as the panel's idle return
     * asks: the switches are forgotten. True when a container on screen shows
     * another sub-page than it now would, which the page drawn next puts right.
     */
    backToDefaults() {
        this._switchedTo.clear();
        const copies = [...this._open.values()].flat();
        return copies.some((copy) => (this._pageFor(copy)?.id ?? null) !== copy.surface.pageId);
    }

    /**
     * A new definition: a container it changes, moves to another page or
     * takes away starts again from its Default Sub-page. `before` and `after`
     * are the definitions.
     */
    takeDefinition(before, after) {
        const was = containersIn(before);
        const now = containersIn(after);
        for (const id of [...this._switchedTo.keys()]) {
            if (now.get(id) !== was.get(id)) this._switchedTo.delete(id);
        }
    }

    /**
     * Only these switches, each `[container id, sub-page id]`, and every
     * other container on its default: what Preview asks to show a sub-page
     * where it is used. Drawn by the page draw that follows.
     */
    showOnly(shows) {
        this._switchedTo.clear();
        for (const pair of Array.isArray(shows) ? shows : []) {
            const [containerId, pageId] = Array.isArray(pair) ? pair : [];
            if (typeof containerId === 'string' && this._subpage(pageId)) this._switchedTo.set(containerId, pageId);
        }
    }

    /**
     * Preview shows `pageId` with these switches (`showOnly`'s): true when
     * that is another place than it showed last, for which the switches are
     * set afresh before the page is drawn.
     */
    previewAt(pageId, shows) {
        const place = JSON.stringify([pageId, Array.isArray(shows) ? shows : []]);
        if (place === this._previewed) return false;
        this._previewed = place;
        this.showOnly(shows);
        return true;
    }

    /** The sub-page `pageId` names in the definition, if it names one. */
    _subpage(pageId) {
        return (this._host.pages() || []).find((page) => page.id === pageId && isSubpage(page));
    }

    /** The id of each sub-page a container on screen is showing. */
    shownPages() {
        return [...this._open.values()].flat().map((copy) => copy.surface.pageId).filter(Boolean);
    }

    /** The copies of a container on screen. */
    _copies(containerId) {
        return this._open.get(containerId) || [];
    }

    /**
     * One copy of a container comes on screen: `{ container, box, on, under }`,
     * its element's settings, the node it fills, the surface it was drawn on
     * and the sub-pages it is drawn under. It holds a surface from here until
     * `_end`, showing a sub-page or nothing, so a container with no default
     * can still be switched.
     */
    _start(copy) {
        const page = this._pageFor(copy);
        copy.surface = new Surface(page ? page.id : null);
        this._host.surfaces().hold(copy.surface);
        this._open.set(copy.container.id, [...this._copies(copy.container.id), copy]);
        copy.leaveHost = copy.on.onEnd(() => this._end(copy));
        if (page) this._draw(copy, page);
    }

    /** A copy goes: everything its sub-page's controls started ends, and it is no longer found. */
    _end(copy) {
        copy.surface.end();
        this._host.surfaces().letGo(copy.surface);
        const left = this._copies(copy.container.id).filter((open) => open !== copy);
        if (left.length) this._open.set(copy.container.id, left);
        else this._open.delete(copy.container.id);
    }

    /**
     * The sub-page a copy shows: the one its container was switched to, else
     * its default; never one it is drawn under, and never a page that is no
     * longer a sub-page in the definition.
     */
    _pageFor(copy) {
        const { id, defaultPage } = copy.container;
        for (const wanted of [this._switchedTo.get(id), defaultPage]) {
            const page = wanted ? this._subpage(wanted) : null;
            if (page && !this._inside(copy, page)) return page;
        }
        return null;
    }

    /** Is `copy` drawn under `page`? Said in the console when it is. */
    _inside(copy, page) {
        if (!copy.under.includes(page.id)) return false;
        console.warn(`Sub-page '${page.id}' is not drawn inside itself (container '${copy.container.id}').`);
        return true;
    }

    /** Draw `page` in a copy's box, on the copy's surface. */
    _draw(copy, page) {
        const content = document.createElement('div');
        content.className = `subpage-content subpage-content-${copy.container.fit}`;
        copy.box.appendChild(content);
        if (copy.container.fit === 'contain') keepScreenShape(content, copy.surface);
        const was = this._drawing;
        this._drawing = [...copy.under, page.id];
        try {
            this._host.surfaces().drawInside(copy.surface, () => this._host.drawPage(page, content));
        } finally {
            this._drawing = was;
        }
    }

    /**
     * Show `page` in one copy, which begins again in the same box on the
     * same surface; false when the copy already shows it. The copy switched
     * out stops waiting for its host to end, or a page left up for months
     * would keep every sub-page it ever showed.
     */
    _switch(copy, page) {
        if (copy.surface.pageId === page.id) return false;
        this._end(copy);
        copy.leaveHost();
        copy.box.textContent = '';
        this._start({ container: copy.container, box: copy.box, on: copy.on, under: copy.under });
        return true;
    }
}
