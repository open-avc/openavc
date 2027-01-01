/**
 * A page's own theme: a page (a dialog, a sidebar or a sub-page too) whose
 * definition names a `theme_id` is drawn in that theme, on a panel whose
 * other pages are in the project's.
 *
 * The project's theme is on the document (modules/theme.js). A page's own
 * goes on the node the page is drawn on (`dress`): every theme variable, so
 * none of the project's shows through one this theme leaves out, and the
 * font. Everything inside inherits them, a control added later and a
 * sub-page with no theme of its own too. What a renderer works out in
 * JavaScript asks for the theme around a node instead (`lookAround`,
 * `themedAround`), and something drawn outside the page for one of its
 * controls, such as a matrix's chooser, is given the page's (`dressLike`).
 *
 * `PageThemes` holds the themes the definition's pages name, each fetched
 * once and kept until it changes on the server. One that cannot be had is no
 * theme: the page draws in the project's.
 *
 * The settings a project puts over its theme (accent, font, overrides) are
 * for that theme, so a page with another has none of them. A page that names
 * the project's own theme is an ordinary page.
 */

import { THEME_VALUES } from './theme_values.gen.js';

/** What marks a node a page's own theme is on; panel.css paints it. */
const MARK = 'data-page-theme';

/** The look each marked node was dressed in. */
const worn = new WeakMap();

/** The node whose theme variables `node` draws with: the page it is on with a theme of its own, else the document. */
export function themedAround(node) {
    return node?.closest?.(`[${MARK}]`) || document.documentElement;
}

/** The look of the page `node` is on, when that page has a theme of its own; else null. */
export function lookAround(node) {
    return worn.get(themedAround(node)) || null;
}

/**
 * A variable's value as CSS: a number is a measurement, and every stored
 * measurement is rem -- the unit the stylesheets and the migration speak.
 * None is empty, which takes the value off.
 */
function cssValue(value) {
    if (value == null || value === '') return '';
    return typeof value === 'number' ? `${value}rem` : String(value);
}

/**
 * Put theme variables on a node: each one the theme rule's table names as its
 * custom property, and the font on `fontOn`. One the variables leave out is
 * taken off.
 */
export function putVariables(node, vars, fontOn = node) {
    for (const { name, css_property: property } of THEME_VALUES.variables) {
        const value = cssValue(vars[name]);
        if (!property) fontOn.style.fontFamily = value;
        else if (value) node.style.setProperty(property, value);
        else node.style.removeProperty(property);
    }
}

/** What the stylesheet draws for each variable a theme leaves out: its fallback in the theme rule's table. */
const STYLESHEET_OWN = Object.fromEntries(THEME_VALUES.variables.map(({ name, fallback }) => [name, fallback]));

/** Every variable as a page draws it: the stylesheet's own, with each one `variables` sets over them. */
export function drawnVariables(variables) {
    const drawn = { ...STYLESHEET_OWN };
    for (const [name, value] of Object.entries(variables || {})) {
        if (value != null && value !== '') drawn[name] = value;
    }
    return drawn;
}

/** Put a look on the node a page is drawn on. */
export function dress(node, look) {
    worn.set(node, look);
    node.setAttribute(MARK, look.id);
    putVariables(node, drawnVariables(look.variables));
}

/** Give `node`, drawn outside the page for a control on it, the theme around that control. */
export function dressLike(node, control) {
    const look = lookAround(control);
    if (look) dress(node, look);
}

export class PageThemes {
    /** `fetchTheme(id)` resolves to a theme or null; `lookOf(theme)` is what a page draws it as. */
    constructor(fetchTheme, lookOf) {
        this._fetchTheme = fetchTheme;
        this._lookOf = lookOf;
        // Theme id -> { look, answered }: asked for, and what came.
        this._held = new Map();
    }

    /** The look of a theme in hand; null for one not here yet, or not to be had. */
    look(themeId) {
        return this._held.get(themeId)?.look || null;
    }

    /**
     * Ask for each of these themes not asked for yet. Null when there is
     * nothing to wait for, else a promise that settles when every one has
     * answered; it never rejects.
     */
    take(themeIds) {
        for (const id of themeIds) if (!this._held.has(id)) this._ask(id);
        const waiting = themeIds.map((id) => this._held.get(id)).filter((held) => !held.isHere);
        return waiting.length ? Promise.all(waiting.map((held) => held.answered)) : null;
    }

    /** These come with the definition, under their ids, and are never asked for. */
    give(themes) {
        for (const [id, theme] of Object.entries(themes || {})) {
            this._held.set(id, { look: this._lookOf(theme), isHere: true, isGiven: true });
        }
    }

    /** A saved theme changed (any when null): it is asked for again. True when one of these did. */
    letGo(themeId) {
        const gone = [...this._held].filter(([id, held]) => !held.isGiven && (themeId === null || id === themeId));
        for (const [id] of gone) this._held.delete(id);
        return gone.length > 0;
    }

    /** An answer for a theme that changed since it was asked for is for nobody: what is held is the next one's. */
    _ask(id) {
        const held = { look: null, isHere: false };
        held.answered = this._fetchTheme(id).then((theme) => {
            held.look = theme ? this._lookOf(theme) : null;
            held.isHere = true;
        });
        this._held.set(id, held);
    }
}
