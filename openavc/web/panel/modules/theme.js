/**
 * The theme a panel draws with, and the Theme Studio's control picker.
 *
 * A definition names a theme (`theme_id`, or with none the theme the project
 * schema gives its light / dark setting: `themeIdOf`, modules/project_values.js);
 * `PanelTheme` fetches it -- or takes the working copy the Theme Studio hands
 * over, which applies within a frame -- and puts its variables on the
 * document as `--panel-*` custom properties, with the project settings the
 * theme rule's table names painted over them (`theme_overrides`, then
 * `accent_color` and `font_family`). A theme goes on whole: a variable it
 * leaves out is taken off, so the stylesheet's own draws, and a theme that
 * cannot be had goes on the same way as one with no variables (the light
 * built-in's for a project set to light), the settings still over it. A page
 * may have a theme of its own (modules/page_theme.js), which is asked for with
 * the project's and goes on the page rather than the document (`drawIn`). What it
 * keeps afterwards is what every renderer draws from: the element defaults
 * merged under a control's own style (`styleFor`), and the variables actually
 * applied, which a page with no background of its own resolves the theme's
 * `page_defaults` against (`paintBackground`). THE rule for an element default
 * that names a variable, `var(name)`, is `drawnDefaults`: the variable as the
 * page draws it, so the built-in themes' gauge fill, selected list row and
 * connected crosspoint follow the project's accent (the Builder's copy,
 * ui-builder/themeReferences.ts, is held to it by
 * tests/test_builder_paint_mirror.py).
 *
 * Themes asked for one after another may answer in any order: an answer goes
 * on only while its theme is still the one asked for last, and was asked for
 * since that theme last changed on the server (`takeChange`,
 * `takeSavedCount`).
 *
 * The rule worth knowing before changing anything here: element defaults are
 * merged into what each renderer draws, so a theme that moves them only shows
 * on a redraw, and `apply` asks the panel for one (`repaint`). Whether a page
 * is drawn again is the panel's to decide, at its one door into a page draw
 * (`renderCurrentPage`): a page already up is, a theme put on by the draw in
 * progress is that draw. A redraw is itself a draw that applies the theme, so
 * `apply` does nothing while its own redraw runs. And the first page waits for
 * the theme (`drawWhenReady`), for at most FIRST_THEME_WAIT_MS, rather than
 * drawing everything twice.
 *
 * Every theme put on is told to the custom controls and plugin panels
 * already open (`retellFrames`, modules/frames.js `retellTheme`), which read
 * it when they open and draw in documents of their own.
 *
 * The panel lends what this asks and reads (`draw`, `repaint`,
 * `retellFrames`, the definition's settings and pages, and the pages on
 * screen), each at call time, because tests replace its `renderCurrentPage`.
 */

import { assetUrl, basePath } from './base_path.js';
import { drawFadedPicture, gradientCss } from './paint.js';
import { PageThemes, drawnVariables, dress, lookAround, putVariables } from './page_theme.js';
import { chosenWord, themeIdOf } from './project_values.js';
import { THEME_VALUES } from './theme_values.gen.js';

// How long the first draw waits for the theme before going ahead without it.
// The fetch is same-origin and answers in milliseconds; this only exists so a
// server that accepts the request and never answers cannot leave a panel with
// nothing on it. Past this the page draws unthemed -- what it used to draw
// first anyway -- and repaints when the theme finally lands.
export const FIRST_THEME_WAIT_MS = 1000;

/** A map of named values (a theme, its variables, an override map), or null for anything else. */
function namedValues(value) {
    return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
}

/**
 * A theme from the server as written, its defaults that name a variable kept
 * as `var(name)` (`written=true`: without it the server writes their colours
 * in, for a panel from before such a default), or null when there is none to
 * be had.
 */
function fetchTheme(themeId) {
    return fetch(`${basePath()}/api/themes/${encodeURIComponent(themeId)}?written=true`)
        .then(res => {
            if (!res.ok) return null;
            return res.json().catch(() => null);
        })
        .then(namedValues)
        .catch(() => null);
}

/**
 * What a definition draws when its theme cannot be had: no variables, so the
 * stylesheet's own (each variable's fallback in the theme rule's table), or
 * the light built-in's for a project set to light.
 */
function fallbackTheme(settings) {
    const variables = settings.theme === 'light' ? THEME_VALUES.light_fallback : {};
    return { id: null, variables, element_defaults: {} };
}

/** A value that leaves the theme's own in place: none, or empty text. */
function leavesTheTheme(value) {
    return value == null || value === '';
}

/**
 * The variables a theme draws with: its own, with the project's settings over
 * them in the order the theme rule's table gives (`theme_overrides` naming its
 * own variables, the others one each). A setting or override left blank
 * leaves the theme's value.
 */
function variablesOver(theme, settings) {
    const vars = { ...namedValues(theme.variables) };
    for (const { setting, variable } of THEME_VALUES.settings_over_theme) {
        const given = variable === null ? namedValues(settings[setting]) : { [variable]: settings[setting] };
        for (const [name, value] of Object.entries(given || {})) {
            if (!leavesTheTheme(value)) vars[name] = value;
        }
    }
    return vars;
}

/**
 * Put the project's variables on the document, and the font on the body. One
 * the variables leave out is taken off, so the stylesheet's own draws rather
 * than the last theme's. Hover and the active button's colour derive from
 * these in CSS; a few are used by no rule in panel-elements.css and are there
 * for theme authors and user CSS, through var(--panel-*).
 */
function putOnDocument(vars) {
    putVariables(document.documentElement, vars, document.body);
}

/** A theme value that names a variable, `var(name)`, the name its group. */
const VARIABLE_REFERENCE = /^var\(([^)]+)\)$/;

/**
 * Resolve a theme `"var(name)"` reference to its underlying variable value.
 * Returns the original value unchanged if it isn't a var() string, and null
 * for a reference to a variable that is not there.
 */
function resolveVar(value, variables) {
    if (typeof value !== 'string') return value;
    const match = value.match(VARIABLE_REFERENCE);
    if (!match) return value;
    const v = variables?.[match[1].trim()];
    return v != null ? v : null;
}

/**
 * A type's theme defaults as a control draws them. A `var(name)` naming a
 * variable is that variable as the page draws it (`variables`: the theme's
 * own with the project's settings over them, else the stylesheet's own), so
 * a default tied to the accent follows the project's Accent Color. A CSS
 * custom property, `var(--name)`, is the browser's to resolve and stays as
 * written. A name that is no variable is no default: the control draws its own.
 */
function drawnDefaults(defaults, variables) {
    const drawn = drawnVariables(namedValues(variables));
    const out = {};
    for (const [key, value] of Object.entries(namedValues(defaults) || {})) {
        if (!namesVariable(value)) {
            out[key] = value;
            continue;
        }
        const resolved = resolveVar(value, drawn);
        if (resolved !== null) out[key] = resolved;
    }
    return out;
}

/** Whether a theme value is `var(name)` naming a theme variable, not a CSS custom property. */
function namesVariable(value) {
    const name = typeof value === 'string' ? value.match(VARIABLE_REFERENCE)?.[1].trim() : undefined;
    return Boolean(name) && !name.startsWith('--');
}

/** The picture half of a theme's page defaults, onto `bg`. */
function addDefaultPicture(bg, defaults, variables) {
    const image = resolveVar(defaults.background_image, variables);
    if (!image) return;
    bg.image = image;
    if (defaults.background_image_size) bg.image_size = defaults.background_image_size;
    if (defaults.background_image_position) bg.image_position = defaults.background_image_position;
    if (defaults.background_image_opacity != null) bg.image_opacity = defaults.background_image_opacity;
}

/** The gradient half of a theme's page defaults, onto `bg`: both ends, or none. */
function addDefaultGradient(bg, gradient, variables) {
    if (!gradient || typeof gradient !== 'object') return;
    const from = resolveVar(gradient.from, variables);
    const to = resolveVar(gradient.to, variables);
    if (from && to) {
        bg.gradient = { from, to, angle: gradient.angle };
    }
}

/**
 * Convert theme.page_defaults (with background_color/_image/_gradient keys
 * and `var(name)` references) into a page.background-shaped object, or null
 * when nothing in it resolves.
 */
function backgroundFromDefaults(defaults, variables) {
    if (!defaults) return null;
    const bg = {};
    const color = resolveVar(defaults.background_color, variables);
    if (color) bg.color = color;
    addDefaultPicture(bg, defaults, variables);
    addDefaultGradient(bg, defaults.background_gradient, variables);
    return Object.keys(bg).length ? bg : null;
}

/** A layer filling the page surface behind its controls. */
function backgroundLayer(className) {
    const layer = document.createElement('div');
    layer.className = className;
    return layer;
}

/**
 * A page picture's size as CSS: the schema's word for it (one this version
 * does not know draws as the one the table names). Stretch fills the page, as
 * a button's picture does (paint.js): the word itself is no size a browser
 * draws.
 */
export function pagePictureSize(bg) {
    const size = chosenWord('PageBackground', 'image_size', bg.image_size);
    return size === 'stretch' ? '100% 100%' : size;
}

/** Draw a page.background-shaped object onto a page surface. */
function drawBackground(surface, bg) {
    surface.style.position = 'relative';
    // Solid color
    if (bg.color) {
        surface.style.backgroundColor = bg.color;
    }
    // Background image with opacity; a reference that names no picture draws none.
    const imageUrl = assetUrl(bg.image);
    if (imageUrl) {
        const imgLayer = backgroundLayer('panel-page-bg-image');
        drawFadedPicture(imgLayer, {
            url: imageUrl,
            size: pagePictureSize(bg),
            position: bg.image_position || 'center',
            opacity: bg.image_opacity ?? 1,
        });
        surface.prepend(imgLayer);
    }
    // Gradient overlay (renders on TOP of image)
    const gradient = gradientCss(bg.gradient);
    if (gradient) {
        const gradLayer = backgroundLayer('panel-page-bg-gradient');
        gradLayer.style.position = 'absolute';
        gradLayer.style.inset = '0';
        gradLayer.style.zIndex = '1';
        gradLayer.style.pointerEvents = 'none';
        gradLayer.style.background = gradient;
        surface.prepend(gradLayer);
    }
}

/** A theme as a page with it for its own draws it: the theme as it is, with none of the project's settings over it. */
function pageLook(theme) {
    return {
        id: String(theme.id || ''),
        variables: namedValues(theme.variables) || {},
        elementDefaults: namedValues(theme.element_defaults) || {},
        pageDefaults: namedValues(theme.page_defaults),
    };
}

/** A page background that sets nothing of its own. */
function setsNothing(bg) {
    return !bg || (!bg.color && !bg.image && !bg.gradient);
}

export class PanelTheme {
    constructor(host) {
        this._host = host;
        // What every renderer merges under a control's own style, by type.
        this.elementDefaults = {};
        // The variables the applied theme is actually drawing from, which is
        // not theme.variables: see _put.
        this.variables = {};
        // The applied theme's page_defaults, which a page with no background
        // of its own takes (paintBackground).
        this.pageDefaults = null;
        // The theme in hand, used again while the definition names it.
        this.current = null;
        // The last theme asked for and the settings over it (apply): an
        // answer for any other theme is for nobody.
        this._asked = { themeId: null, settings: {} };
        // How many times each saved theme has changed under the panel, and how
        // many times every theme may have (a change naming none): an answer
        // asked for before its theme's last change is the file as it was.
        this._changes = { any: 0, of: new Map() };
        // The Theme Studio's working copy (takeWorkingCopy).
        this.inline = null;
        // The Builder's count of saved-theme changes last seen (takeSavedCount).
        this._savedCount = undefined;
        // Set while apply's own redraw runs.
        this._applying = false;
        // The themes pages have of their own (modules/page_theme.js), and the
        // one of the page being drawn (drawIn).
        this._pages = new PageThemes(fetchTheme, pageLook);
        this._drawing = null;
        // The first draw has happened, or stopped waiting: see drawWhenReady.
        this.firstSettled = false;
        this._awaitingFirst = false;
    }

    /** The working copy an editor message carries: kept when it is one, dropped when the message names none. */
    takeWorkingCopy(msg) {
        // The Theme Studio sends a live working-copy theme so edits apply
        // within a frame (no fetch). When omitted, fall back to the normal
        // /api/themes/<id> fetch path.
        if (msg.inlineTheme && typeof msg.inlineTheme === 'object') {
            this.inline = msg.inlineTheme;
        } else if (Object.prototype.hasOwnProperty.call(msg, 'inlineTheme')) {
            // Explicitly null/undefined cleared from parent — drop any prior inline theme
            this.inline = null;
        }
    }

    /**
     * The Builder's count of saved-theme changes, on an editor message
     * (`themesVersion`): when it moves, the theme in hand is let go, so the
     * draw the message brings fetches it again. The Builder's canvas has no
     * socket of its own to hear `themes.changed` on (takeChange). The
     * working copy stays.
     */
    takeSavedCount(msg) {
        if (!Object.prototype.hasOwnProperty.call(msg, 'themesVersion')) return;
        if (this._savedCount !== undefined && msg.themesVersion !== this._savedCount) this._letGo(null);
        this._savedCount = msg.themesVersion;
    }

    /** Put a theme on the page, and redraw it if that changed how it looks.
     *
     *  Returns a promise that settles once a theme (or the fallback) has been
     *  applied, so the first draw can wait for it rather than drawing the whole
     *  page twice. It never rejects. `repaint: false` is for exactly that
     *  caller: it is about to draw the page itself, so there is nothing yet to
     *  repaint.
     *
     *  Themes are asked for one after another and answer in any order: an
     *  answer goes on only while the theme it is for is still the one asked
     *  for last, and was asked for since that theme last changed, with the
     *  settings asked for last over it.
     *
     *  The themes pages have of their own are asked for with it, and the
     *  promise waits for them too.
     */
    apply(settings, { repaint = true } = {}) {
        if (this._applying) return Promise.resolve();
        const pages = this._takePages(settings, repaint);
        const own = this._applyOwn(settings, repaint);
        return pages ? Promise.all([own, pages]) : own;
    }

    /** The theme id a page has of its own; none for a page in the project's. */
    _ownThemeId(page, settings = this._host.settings()) {
        const id = page?.theme_id;
        return typeof id === 'string' && id && id !== themeIdOf(settings || {}) ? id : null;
    }

    /**
     * Ask for the themes the definition's pages have of their own. Null when
     * all are in hand. One that lands late draws again a page on screen that
     * has a theme of its own (`repaint`).
     */
    _takePages(settings, repaint) {
        const ids = (this._host.pages() || []).map((page) => this._ownThemeId(page, settings)).filter(Boolean);
        const waiting = this._pages.take([...new Set(ids)]);
        if (!waiting) return null;
        return waiting.then(() => { if (repaint && this._host.onScreen().some((page) => this._ownThemeId(page))) this._host.repaint(); });
    }

    /** `apply` for the project's own theme. */
    _applyOwn(settings, repaint) {
        const themeId = themeIdOf(settings);
        this._asked = { themeId, settings };

        // The Theme Studio's working copy, applied synchronously without
        // hitting the network so picker drags reflect within a frame instead
        // of after a round-trip; else the theme already in hand.
        const held = this._held(themeId);
        if (held) {
            this.current = held;
            this._putOn(held, settings, repaint);
            return Promise.resolve();
        }

        const changes = this._changesTo(themeId);
        return fetchTheme(themeId)
            .then(theme => {
                if (changes !== this._changesTo(themeId) || this._asked.themeId !== themeId) return;
                if (theme) this.current = theme;
                const asked = this._asked.settings;
                this._putOn(theme || fallbackTheme(asked), asked, repaint);
            })
            .catch(err => console.warn('[panel] the page could not be drawn again with its theme:', err));
    }

    /** Draw the page for a definition that has just arrived: now, or the first time, once the theme is here. */
    drawWhenReady() {
        // The first definition is the cold start, and the theme that decides
        // what every element looks like is still one fetch away -- so wait for
        // it here rather than draw the whole page and draw it again when it
        // lands. Only here: the panel's renderCurrentPage() itself still draws
        // when called, which is what every other caller (and every test) expects.
        if (this.firstSettled) {
            this._host.draw();
        } else if (!this._awaitingFirst) {
            this._awaitingFirst = true;
            this._drawWhenThemeArrives();
        }
    }

    /**
     * Draw a page on `node` in the theme it has: its own goes on the node, and
     * what `draw` draws is drawn in it. A sub-page with none of its own is
     * drawn in the theme of the page it is on.
     */
    drawIn(node, page, draw) {
        const own = this._pages.look(this._ownThemeId(page));
        if (own) dress(node, own);
        const around = this._drawing;
        this._drawing = own || lookAround(node) || around;
        try {
            return draw();
        } finally {
            this._drawing = around;
        }
    }

    /**
     * A control's style with its type's theme defaults under it, as drawn
     * (`drawnDefaults`). `node` is the control on the screen; without one it
     * is a control of the page being drawn.
     */
    styleFor(elementType, elementStyle, node = null) {
        const look = this._lookAt(node);
        return { ...drawnDefaults(look.elementDefaults[elementType], look.variables), ...elementStyle };
    }

    /** What a control, or a page's surface, is drawn in: its page's own theme, else the project's. */
    _lookAt(node) {
        return (node && lookAround(node)) || this._drawing || this;
    }

    /**
     * Draw a page's background onto its surface: its own, or -- when it sets
     * none -- the theme's page_defaults, so a page that does not opt out looks
     * like the active theme.
     */
    paintBackground(surface, bg) {
        if (setsNothing(bg)) bg = this._pageBackground(this._lookAt(surface));
        if (!bg) return;
        drawBackground(surface, bg);
    }

    /**
     * A sub-page's background in its container: the one it sets itself, or its
     * own theme's, and nothing for one with neither, whose container's box
     * shows through.
     */
    paintSubpageBackground(surface, page) {
        if (this._pages.look(this._ownThemeId(page))) this.paintBackground(surface, page.background);
        else if (!setsNothing(page.background)) drawBackground(surface, page.background);
    }

    /**
     * One of the project's saved themes changed on the server (saved,
     * imported or deleted, or a whole project replaced: `themes.changed`,
     * `themeId` naming it, or none when any may have). The theme in hand is
     * used again while the definition names it, so the page would keep its
     * old look, or the fallback when the theme was missing, until it was
     * reloaded: the theme that changed is let go, in hand or on its way, so
     * the next ask fetches it as saved, and when it is the one the definition
     * or one of its pages names, it is fetched again now and the page redrawn
     * in place on it. The
     * Theme Studio's working copy stays. Nothing happens before the first
     * draw, which fetches the theme itself. Not for the Builder's canvas or
     * Preview, which take the theme from the Builder.
     */
    takeChange(themeId) {
        if (!this.firstSettled) return;
        const changed = themeId ?? null;
        const isAPages = this._letGo(changed);
        const settings = this._host.settings() || {};
        if (!isAPages && ![null, themeIdOf(settings)].includes(changed)) return;
        this.apply(settings, { repaint: false }).then(() => this._host.draw());
    }

    /**
     * A saved theme changed (`themeId`, or any when null): it goes from hand,
     * and so does every answer for it already on its way. True when a page
     * has it for its own.
     */
    _letGo(themeId) {
        if (themeId === null) this._changes.any += 1;
        else this._changes.of.set(themeId, this._changesOf(themeId) + 1);
        if (themeId === null || this.current?.id === themeId) this.current = null;
        return this._pages.letGo(themeId);
    }

    /** The themes a definition brings for its own pages (the picture of a collection), which the server does not have. */
    takeGiven(themes) {
        this._pages.give(themes);
    }

    /** How many times this theme has changed under the panel, by its own changes and changes naming none. */
    _changesTo(themeId) {
        return this._changes.any + this._changesOf(themeId);
    }

    _changesOf(themeId) {
        return this._changes.of.get(themeId) || 0;
    }

    /** The theme in hand for this id: the Theme Studio's working copy first, else the one applied last. */
    _held(themeId) {
        if (this.inline && this.inline.id === themeId) return this.inline;
        if (this.current && this.current.id === themeId) return this.current;
        return null;
    }

    /** The page background a page with none of its own draws: its theme's page_defaults. */
    _pageBackground(look = this) {
        return backgroundFromDefaults(look.pageDefaults, look.variables);
    }

    /**
     * What a theme changes on a page only when the page is drawn: its
     * element defaults as drawn, and the background a page with none of its
     * own takes (both resolved here, not by CSS, so a default or a page colour
     * tied to a variable moves with it). Every variable reaches the rest of
     * the page at once.
     */
    _look() {
        const defaults = Object.entries(this.elementDefaults || {})
            .map(([type, own]) => [type, drawnDefaults(own, this.variables)]);
        return JSON.stringify([defaults, this._pageBackground()]);
    }

    /** Put a theme on, tell the frames already open, and ask for the page again when that moved how it looks. */
    _putOn(theme, settings, repaint) {
        const before = this._look();
        this._put(theme, settings);
        this._host.retellFrames();
        if (repaint && before !== this._look()) this._redraw();
    }

    /** The page again for a theme just put on; a redraw that fails leaves the next theme free to go on. */
    _redraw() {
        this._applying = true;
        try {
            this._host.repaint();
        } finally {
            this._applying = false;
        }
    }

    /** Draw the first page once the theme is in hand -- but draw it regardless.
     *
     *  Everything an element looks like comes from a theme that is one fetch
     *  away, and `apply` returns before it lands. Drawing first and again
     *  when it arrives is what made a custom control cost two frame loads
     *  instead of one, and rebuilding every frame on a page is the most
     *  expensive thing the panel does.
     *
     *  A theme that never answers must not leave a blank panel, so the wait is
     *  capped: past it the page draws with no theme -- which is what the
     *  discarded first pass used to draw -- and repaints when the theme lands.
     */
    _drawWhenThemeArrives() {
        const drawFirst = () => {
            if (this.firstSettled) return;
            this.firstSettled = true;
            this._host.draw();
        };
        const giveUpWaiting = setTimeout(drawFirst, FIRST_THEME_WAIT_MS);
        this.apply(this._host.settings() || {}, { repaint: false }).then(() => {
            clearTimeout(giveUpWaiting);
            // Already drew without it: this is now an ordinary theme change to
            // a page that is up, which is the repaint apply normally does.
            if (this.firstSettled) this._host.repaint();
            else drawFirst();
        });
    }

    /**
     * Put one theme on whole, with the project's settings over its variables,
     * and keep what it makes. The same for a theme fetched, one handed over
     * and the fallback for one that cannot be had.
     */
    _put(theme, settings) {
        // The variables every element ends up drawing from: the theme's own
        // with the project's settings over them. Elements get these for free
        // because they read the --panel-* custom properties set here;
        // page_defaults do not, because their `var(name)` references are
        // resolved in JS. Resolving those against theme.variables painted the
        // page in the theme's colour while every element on it honoured the
        // override.
        this.variables = variablesOver(theme, settings);
        putOnDocument(this.variables);
        this.elementDefaults = namedValues(theme.element_defaults) || {};
        this.pageDefaults = namedValues(theme.page_defaults);
    }
}

// --- The Theme Studio's control picker ---------------------------------------

/**
 * The name the picker shows for each kind of control, which is the name of the
 * Theme Studio section its click opens: the name the Builder's element palette
 * gives the type (ELEMENT_TYPES in uiBuilderHelpers.ts, for each type
 * ELEMENT_SECTIONS in elementControls.ts has a section for;
 * tests/test_theme_studio_names_mirror.py holds the two equal). A kind with no
 * section shows its type.
 */
export const THEME_STUDIO_NAMES = {
    button: 'Button', label: 'Label', slider: 'Slider', fader: 'Fader',
    color_picker: 'Color Picker',
    select: 'Select', text_input: 'Text Input', status_led: 'Status LED',
    gauge: 'Gauge', level_meter: 'Level Meter', list: 'List', matrix: 'Matrix',
    group: 'Container', subpage_container: 'Sub-page Container', image: 'Image', clock: 'Clock',
    page_nav: 'Page Nav', camera_preset: 'Camera Preset', keypad: 'Keypad',
};

const PICKED_OUTLINE = '2px solid rgba(33,150,243,0.7)';

/**
 * Theme Studio direct manipulation on the design canvas: the control under the
 * pointer is outlined and named, and a click on one tells the Builder which
 * (`openavc:theme-element-click`, through `post`) instead of reaching it. One
 * per drawn page surface, each with its own name tag in the document, which
 * `remove` takes away when that surface ends.
 */
export class ThemeStudioPicker {
    constructor(surface, post) {
        this._surface = surface;
        this._post = post;
        this._hovered = null;
        this._tag = document.createElement('div');
        this._tag.style.cssText = [
            'position: fixed', 'padding: 2px 6px', 'font-size: 10px', 'font-weight: 600',
            'background: rgba(0,0,0,0.8)', 'color: #fff', 'border-radius: 3px',
            'pointer-events: none', 'z-index: 9999', 'display: none', 'white-space: nowrap',
        ].join(';');
        document.body.appendChild(this._tag);
        surface.addEventListener('mousemove', (e) => this._move(e));
        surface.addEventListener('mouseleave', () => this._leave());
        surface.addEventListener('click', (e) => this._click(e), true);
    }

    /** The placed control a node belongs to, or null for the page itself. */
    _controlOf(target) {
        let el = target;
        while (el && el !== this._surface) {
            if (el.dataset && el.dataset.elementType) return el;
            el = el.parentElement;
        }
        return null;
    }

    _move(e) {
        const control = this._controlOf(e.target);
        if (control === this._hovered) {
            if (control) this._placeTag(control);
            return;
        }
        this._unmark();
        this._hovered = control;
        if (control) {
            control.style.outline = PICKED_OUTLINE;
            control.style.outlineOffset = '-2px';
            const type = control.dataset.elementType;
            this._tag.textContent = THEME_STUDIO_NAMES[type] || type;
            this._tag.style.display = 'block';
            this._placeTag(control);
        } else {
            this._tag.style.display = 'none';
        }
    }

    _leave() {
        if (this._hovered) {
            this._unmark();
            this._hovered = null;
        }
        this._tag.style.display = 'none';
    }

    _click(e) {
        const control = this._controlOf(e.target);
        if (!control) return;
        e.preventDefault();
        e.stopPropagation();
        if (this._hovered) {
            this._unmark();
            this._hovered = null;
        }
        this._tag.style.display = 'none';
        this._post({
            type: 'openavc:theme-element-click',
            elementType: control.dataset.elementType,
            elementId: control.dataset.elementId,
        });
    }

    /** The name tag centred above the control. */
    _placeTag(control) {
        const r = control.getBoundingClientRect();
        this._tag.style.left = (r.left + r.width / 2 - this._tag.offsetWidth / 2) + 'px';
        this._tag.style.top = (r.top - 22) + 'px';
    }

    _unmark() {
        if (!this._hovered) return;
        this._hovered.style.outline = '';
        this._hovered.style.outlineOffset = '';
    }

    /** The name tag goes with the canvas draw that made it (the panel calls this when its surface ends). */
    remove() {
        this._tag.remove();
    }
}
