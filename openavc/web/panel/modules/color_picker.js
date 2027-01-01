/**
 * The Color Picker: a control that sets a color, and shows the one its device
 * reports.
 *
 * Up to three parts under its label (`pickerParts`): the color area, a wheel or
 * a rectangle whose every point is a hue and how strong it is; the brightness
 * bar; and the swatches, a color each. What it sends is always the color as a
 * `#RRGGBB` code, and the server hands an action the other forms a light may
 * want (core/picked_color.py).
 *
 * A color is kept here as hue (degrees), saturation and brightness (0 to 1),
 * because a code forgets them: black has no hue, and a marker dragged there
 * would jump. A reading that is the color already drawn changes nothing, for
 * the same reason.
 *
 * The brightness bar does one of two things. Connected to the light's own
 * dimmer (`do.brightness`, `show.brightness`: `Dimmer`), it sends that a level
 * and the color it is left alone. With neither, it darkens the color sent.
 * Without a bar, or with the dimmer connected, a pick is always sent at full
 * brightness: how bright the light is, is the dimmer's to say.
 *
 * Either way the whole control shows how bright the light is: the color area
 * darkens, and never all the way, because the colors have to stay readable to
 * choose from, and the marker, the bar's handle and the chip beside the label
 * show the color as bright as the light has it.
 *
 * Which parts are drawn, how the swatches are laid out and the smallest box
 * that holds them are one rule in three languages (ui/color_picker.py, here and
 * the Builder's colorPickerLayout.ts), run over one corpus by
 * tests/test_color_picker_layout.py. The stylesheet decides between the two
 * layouts by the box's shape, at the same `wide_from`.
 */

import { rgbChannels } from './lit.js';
import { displayRange, liveSender, snapToStep } from './level.js';
import { dragPointer, endDragAtTheWindow } from './press.js';
import { chosenWord } from './project_values.js';
import { COLOR_PICKER } from './project_values.gen.js';
import { nothingToShow, numberToShow } from './readings.js';

const RATE_MS = 100;
/** How dark the color area gets with the brightness bar at its lowest. */
const DARKEST = 0.7;
/** Closer to the middle of the wheel than this is white: a finger cannot find the exact middle. */
const MIDDLE = 0.03;
/** What an arrow key moves: degrees of hue, and a share of saturation or brightness. */
const HUE_STEP = 5;
const LEVEL_STEP = 0.05;
/** A dimmer that counts further than this is sent whole numbers, any other a hundredth of its range. */
const WHOLE_STEPS_FROM = 10;
/** A swatch is lit within this many steps of 255 on each channel: a light that keeps percentages rounds. */
const NEAR = 2;
/** The color a picker shows on the design canvas, where nothing is read. */
const SAMPLE = '#0080FF';

const clamp01 = (n) => Math.max(0, Math.min(1, n));

/** [r, g, b], 0 to 255, of a hue, saturation and brightness. */
export function toRgb({ h, s, v }) {
    return [5, 3, 1].map((n) => {
        const k = (n + h / 60) % 6;
        return Math.round(255 * v * (1 - s * Math.max(0, Math.min(k, 4 - k, 1))));
    });
}

/** The hue, saturation and brightness of [r, g, b]; what a gray or black has none of stays as in `before`. */
export function fromRgb(rgb, before = { h: 0, s: 0 }) {
    const [r, g, b] = rgb.map((c) => c / 255);
    const most = Math.max(r, g, b);
    const spread = most - Math.min(r, g, b);
    if (most === 0) return { h: before.h, s: before.s, v: 0 };
    if (spread === 0) return { h: before.h, s: 0, v: most };
    return { h: hueOf([r, g, b], most, spread), s: spread / most, v: most };
}

function hueOf([r, g, b], most, spread) {
    if (most === r) return (((g - b) / spread + 6) % 6) * 60;
    if (most === g) return ((b - r) / spread + 2) * 60;
    return ((r - g) / spread + 4) * 60;
}

/** [r, g, b] as the `#RRGGBB` code a pick sends. */
export function codeOf(rgb) {
    return '#' + rgb.map((c) => c.toString(16).padStart(2, '0')).join('').toUpperCase();
}

/**
 * [r, g, b] of a color a device reports, or null: a code with or without its
 * `#` (what follows the first six digits is a white level), three numbers from
 * 0 to 255 with commas between them, or anything lit.js reads.
 */
export function readColor(value) {
    if (typeof value !== 'string') return null;
    const text = value.trim();
    if (/^[0-9a-f]{6}([0-9a-f]{2})?$/i.test(text)) return rgbChannels(`#${text}`);
    if (/^\d{1,3}(\s*,\s*\d{1,3}){2,}$/.test(text)) return rgbChannels(`rgb(${text})`);
    return rgbChannels(text);
}

/** Which parts a picker draws; one with neither swatches nor a color area draws the color area. */
export function pickerParts(element) {
    const swatches = element.show_swatches === false ? [] : swatchesOf(element);
    return {
        area: element.show_color_area !== false || !swatches.length,
        brightness: element.show_brightness === true,
        swatches,
    };
}

function swatchesOf(element) {
    return Array.isArray(element.swatches) ? element.swatches : COLOR_PICKER.default_swatches;
}

/** The columns and rows `count` swatches are drawn in, under or beside a color area or with none. */
export function swatchGrid(count, area, wide) {
    if (!count) return [0, 0];
    const lines = count <= COLOR_PICKER.one_line_of ? 1 : 2;
    const along = Math.ceil(count / lines);
    return area !== wide ? [along, lines] : [lines, along];
}

/** Where a color sits on the color area, as shares of its width and height. */
export function placeOf({ h, s }, wheel) {
    if (!wheel) return [h / 360, 1 - s];
    const angle = (h * Math.PI) / 180;
    return [0.5 + 0.5 * s * Math.cos(angle), 0.5 - 0.5 * s * Math.sin(angle)];
}

/** The hue and saturation at a place on the color area; `h` stays at the middle of a wheel, which has none. */
export function colorAt([x, y], wheel, h) {
    if (!wheel) return { h: clamp01(x) * 359.9, s: 1 - clamp01(y) };
    const dx = x * 2 - 1;
    const dy = 1 - y * 2;
    const s = clamp01(Math.hypot(dx, dy));
    if (s < MIDDLE) return { h, s: 0 };
    return { h: ((Math.atan2(dy, dx) * 180) / Math.PI + 360) % 360, s };
}

function part(className, tag = 'div') {
    const node = document.createElement(tag);
    node.className = className;
    return node;
}

/** Say where a marker is to a screen reader: `[now, words]` out of `most`, or null for nowhere. */
function speak(marker, at, most) {
    marker.setAttribute('aria-valuemin', '0');
    marker.setAttribute('aria-valuemax', String(most));
    for (const [i, name] of ['aria-valuenow', 'aria-valuetext'].entries()) {
        if (at) marker.setAttribute(name, String(at[i])); else marker.removeAttribute(name);
    }
}

/** Follow one finger or the mouse that pressed `node` to its end (press.js), `at(x, y)` in shares of `travel`. */
class Drag {
    constructor(node, travel, { at, end }) {
        this.node = node;
        this.travel = travel;
        this.at = at;
        this.end = end;
        this.pointer = null;
        this.stopEnds = null;
        this.onMove = (e) => { if (this.pointer.owns(e)) this.report(e); };
        node.addEventListener('pointerdown', (e) => this.start(e));
    }

    /** Whether another finger already has it. */
    taken(e) {
        return this.pointer !== null && !this.pointer.owns(e);
    }

    start(e) {
        if (e.button > 0 || this.taken(e)) return;
        this.stop();
        this.pointer = dragPointer(e, this.node);
        this.stopEnds = endDragAtTheWindow(() => this.finish(), (ev) => this.pointer.owns(ev));
        document.addEventListener('pointermove', this.onMove);
        this.node.classList.add('dragging');
        this.report(e);
    }

    report(e) {
        const box = this.travel.getBoundingClientRect();
        this.at((e.clientX - box.left) / box.width, (e.clientY - box.top) / box.height);
    }

    /** Let go, where the finger is: the drag's own end, or its page going away. */
    finish() {
        if (!this.pointer) return;
        this.stop();
        this.end();
    }

    stop() {
        if (!this.pointer) return;
        this.pointer.stop();
        this.stopEnds();
        this.pointer = null;
        document.removeEventListener('pointermove', this.onMove);
        this.node.classList.remove('dragging');
    }
}

/** Whether a picker's brightness bar runs the light's own dimmer. */
export function runsDimmer(element) {
    const { show, do: does } = element.bindings || {};
    return element.show_brightness === true && !!(show?.brightness || does?.brightness?.length);
}

/** `value` out of `full` in whole percent, and 0 only for nothing at all. */
const percentOf = (value, full) => (value > 0 ? Math.max(1, Math.round((value / full) * 100)) : 0);

/**
 * The light's own dimmer, which the brightness bar runs: its level as a share
 * of its range (`min` to `max`, 0 to 100 with neither), or null while nobody
 * has said.
 */
class Dimmer {
    constructor(element, host, rate) {
        this.host = host;
        [this.low, this.high] = displayRange(element);
        this.key = element.bindings?.show?.brightness?.key;
        this.sender = liveSender(host.sendValue, rate, element.send_on_release !== true, host.keepTimer);
        this.level = null;
    }

    /** The level in the dimmer's own units. */
    value() {
        const span = this.high - this.low;
        return this.low + snapToStep((this.level ?? 1) * span, span > WHOLE_STEPS_FROM ? 1 : span / 100);
    }

    /** Take the level from a reading. The Builder's canvas has one to show either way. */
    read(raw, offline) {
        const value = numberToShow(raw, offline) ?? (this.host.design() ? this.high : null);
        const span = this.high - this.low;
        this.level = value === null ? null : clamp01(span ? (value - this.low) / span : 1);
    }

    /** The level as a person reads it: percent of `max`, so 40 on a light that
     *  takes 1 to 100 is 40%, and one barely lit is not 0%. */
    percent() {
        if (this.level === null) return null;
        const [value, full] = this.low < 0 ? [this.level, 1] : [this.value(), this.high];
        return percentOf(value, full);
    }

    release() {
        this.sender.release(this.value());
        // A level a light that is away never got is not its level.
        if (this.host.offline()) this.level = null;
    }
}

export class ColorPicker {
    /** `host` is what it borrows from the panel for its color, `levelHost` for the light's dimmer. */
    constructor(element, host, levelHost) {
        this.host = host;
        this.parts = pickerParts(element);
        this.wheel = chosenWord('UIElement', 'picker_shape', element.picker_shape) === 'wheel';
        this.label = element.label || 'Color';
        /** Each part a screen reader calls by the label, with what it says after it. */
        this.named = [];
        this.sendOnRelease = element.send_on_release === true;
        this.valueKey = element.bindings?.show?.value?.key;
        const rate = element.send_throttle_ms ?? RATE_MS;
        this.dimmer = runsDimmer(element) ? new Dimmer(element, levelHost, rate) : null;
        this.sender = liveSender(host.sendValue, rate, !this.sendOnRelease, host.keepTimer);
        this.color = { h: 0, s: 0, v: 1 };
        /** Whether there is a color to show: read, or picked here. */
        this.known = false;
        this.drags = [];
    }

    /** Whether a finger is on it: a reading must not pull the color from under one. */
    get held() {
        return this.drags.some((drag) => drag.pointer);
    }

    /** Draw the parts into `el`, `caption` (its label, or null) in the header. */
    mount(el, caption) {
        this.el = el;
        // The box is what the stylesheet measures, and a box cannot restyle
        // itself by its own measure, so the parts are laid out one node in.
        const box = part('color-picker-box');
        const parts = part('color-picker-parts');
        const { area, brightness, swatches } = this.parts;
        parts.classList.toggle('no-area', !area);
        parts.appendChild(this.drawHeader(caption));
        const body = part('color-picker-body');
        if (area) body.appendChild(this.drawArea());
        if (brightness) body.appendChild(this.drawBar());
        if (area || brightness) parts.appendChild(body);
        if (swatches.length) parts.appendChild(this.drawSwatches());
        box.appendChild(parts);
        el.appendChild(box);
        this.host.onEnd(() => this.drags.forEach((drag) => drag.finish()));
        this.showFirstReadings();
    }

    /** What the light says as the control is drawn, if its readings are connected. */
    showFirstReadings() {
        const read = (key) => (key ? this.host.read(key) : undefined);
        this.show(read(this.valueKey), false);
        if (this.dimmer) this.showLevel(read(this.dimmer.key), false);
    }

    drawHeader(caption) {
        const header = part('color-picker-header');
        if (caption) header.appendChild(caption);
        if (this.parts.brightness) {
            this.percent = part('color-percent');
            header.appendChild(this.percent);
        }
        this.chip = part('color-chip');
        header.appendChild(this.chip);
        return header;
    }

    /** Have a screen reader call `node` by the label and `what` it is. */
    name(node, what) {
        this.named.push([node, what]);
        node.setAttribute('aria-label', `${this.label}, ${what}`);
    }

    /** What a screen reader calls it, once its words change. */
    rename(label) {
        this.label = label || 'Color';
        for (const [node, what] of this.named) node.setAttribute('aria-label', `${this.label}, ${what}`);
    }

    drawArea() {
        const field = part('color-area-field');
        this.area = part(`color-area ${this.wheel ? 'wheel' : 'rectangle'}`);
        this.shade = part('color-area-shade');
        this.marker = this.drawMarker('color', (dx, dy) => this.pick({
            h: (this.color.h + dx * HUE_STEP + 360) % 360,
            s: clamp01(this.color.s + dy * LEVEL_STEP),
        }));
        this.area.append(this.shade, this.marker);
        field.appendChild(this.area);
        this.follow(this.area, this.area, (x, y) => this.pick(colorAt([x, y], this.wheel, this.color.h)));
        return field;
    }

    drawBar() {
        this.bar = part('color-brightness');
        this.track = part('color-brightness-track');
        this.handle = this.drawMarker('brightness', (dx, dy) => (
            this.dimTo(clamp01((this.brightness() ?? 1) + (dx + dy) * LEVEL_STEP))
        ));
        this.track.appendChild(this.handle);
        this.bar.appendChild(this.track);
        this.follow(this.bar, this.track, (x) => this.dimTo(clamp01(x)), this.dimmer && (() => this.letGoOfDimmer()));
        return this.bar;
    }

    /** A round handle, moved with the arrow keys too: `step(dx, dy)` is one key press. */
    drawMarker(what, step) {
        const marker = part('color-marker');
        marker.tabIndex = 0;
        marker.setAttribute('role', 'slider');
        this.name(marker, what);
        marker.addEventListener('keydown', (e) => {
            const [dx, dy] = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key] || [0, 0];
            if (!dx && !dy) return;
            e.preventDefault();
            step(dx, dy);
        });
        return marker;
    }

    drawSwatches() {
        const { area, swatches } = this.parts;
        const grid = part('color-swatches');
        for (const [name, wide] of [['', false], ['wide-', true]]) {
            grid.style.setProperty(`--${name}columns`, String(swatchGrid(swatches.length, area, wide)[0]));
        }
        this.swatches = [];
        for (const written of swatches) {
            const rgb = readColor(written);
            const swatch = part('color-swatch', 'button');
            swatch.type = 'button';
            if (rgb) {
                swatch.style.backgroundColor = codeOf(rgb);
                this.name(swatch, codeOf(rgb));
                swatch.addEventListener('click', () => this.choose(rgb));
                this.swatches.push({ swatch, rgb });
            } else {
                swatch.disabled = true;
            }
            grid.appendChild(swatch);
        }
        return grid;
    }

    follow(node, travel, at, letGo = null) {
        this.drags.push(new Drag(node, travel, { at, end: letGo || (() => this.letGo()) }));
    }

    /** Whether the brightness bar is part of the color sent, and not the light's own dimmer. */
    get darkens() {
        return this.parts.brightness && !this.dimmer;
    }

    /** How bright the light is, 0 to 1, or null while nobody has said. */
    brightness() {
        if (this.dimmer) return this.dimmer.level;
        return this.known ? this.color.v : null;
    }

    /** Move the brightness bar: the light's dimmer, or the color itself. */
    dimTo(share) {
        if (!this.dimmer) {
            this.pick({ v: share });
            return;
        }
        this.dimmer.level = share;
        this.draw();
        if (!this.sendOnRelease || !this.held) this.dimmer.sender.live(this.dimmer.value());
    }

    letGoOfDimmer() {
        this.dimmer.release();
        this.draw();
    }

    /**
     * Change part of the color, and send it. A bar that darkens the color
     * keeps its place, except at its lowest: a color asked for and nothing
     * seen reads as a control that did not work.
     */
    pick(change) {
        const chosen = { ...this.color, ...change };
        const dark = !this.darkens || chosen.v === 0;
        if (change.v === undefined && dark) chosen.v = 1;
        this.color = chosen;
        this.known = true;
        this.draw();
        if (!this.sendOnRelease || !this.held) this.sender.live(this.code());
    }

    /** A swatch: its own color, brightness included. */
    choose(rgb) {
        this.color = fromRgb(rgb, this.color);
        this.known = true;
        this.draw();
        this.sender.release(this.code());
        this.answerOffline();
    }

    letGo() {
        this.sender.release(this.code());
        this.answerOffline();
    }

    /** A pick a light that is away never got is not its color: back to showing none. */
    answerOffline() {
        if (this.host.offline()) this.showUnknown(true);
    }

    code() {
        return codeOf(toRgb(this.color));
    }

    /** The color in a reading, or null for none. The Builder's canvas has one to show either way. */
    readingOf(raw, offline) {
        const value = this.host.design() && nothingToShow(raw, false) ? SAMPLE : raw;
        return nothingToShow(value, offline) ? null : readColor(value);
    }

    /** Show the device's reading, or that there is none. */
    show(raw, offline) {
        const rgb = this.readingOf(raw, offline);
        if (!rgb) {
            this.showUnknown(offline || (!!this.valueKey && this.host.marksNoValue()));
            return;
        }
        if (!this.known || codeOf(rgb) !== this.code()) this.color = fromRgb(rgb, this.color);
        this.known = true;
        this.draw();
    }

    /** Show the dimmer's reading, or that there is none. */
    showLevel(raw, offline) {
        this.dimmer.read(raw, offline);
        this.draw();
    }

    /** No color to show: no marker, no lit swatch, and `--` in the chip's place when `marked`. */
    showUnknown(marked) {
        this.known = false;
        this.marked = marked;
        this.draw();
    }

    /** The color as bright as the light has it. */
    seen() {
        return codeOf(toRgb({ ...this.color, v: this.color.v * (this.dimmer?.level ?? 1) }));
    }

    draw() {
        this.el.classList.toggle('no-color', !this.known);
        this.chip.textContent = this.known || !this.marked ? '' : '--';
        this.chip.style.backgroundColor = this.known ? this.seen() : '';
        if (this.marker) this.drawMarkerAndShade();
        if (this.handle) this.drawBarAt(this.brightness());
        this.lightSwatches();
    }

    /** Ring the swatch that is the color showing. */
    lightSwatches() {
        const rgb = toRgb(this.color);
        for (const { swatch, rgb: own } of this.swatches || []) {
            const lit = this.known && own.every((c, i) => Math.abs(c - rgb[i]) <= NEAR);
            swatch.classList.toggle('lit', lit);
            swatch.setAttribute('aria-pressed', String(lit));
        }
    }

    drawMarkerAndShade() {
        const [x, y] = placeOf(this.color, this.wheel);
        this.marker.style.left = `${x * 100}%`;
        this.marker.style.top = `${y * 100}%`;
        this.marker.style.backgroundColor = this.seen();
        speak(this.marker, this.known ? [Math.round(this.color.h), this.code()] : null, 360);
        const share = this.parts.brightness ? this.brightness() ?? 1 : 1;
        this.shade.style.opacity = String((1 - share) * DARKEST);
    }

    /** The brightness in whole percent, or null while nobody has said. */
    percentLit() {
        if (this.dimmer) return this.dimmer.percent();
        return this.known ? percentOf(this.color.v, 1) : null;
    }

    drawBarAt(share) {
        const percent = this.percentLit();
        const words = percent === null ? '' : `${percent}%`;
        this.percent.textContent = words;
        this.bar.classList.toggle('no-level', share === null);
        this.handle.style.left = `${share * 100}%`;
        this.handle.style.backgroundColor = this.seen();
        this.track.style.setProperty('--full-color', codeOf(toRgb({ ...this.color, v: 1 })));
        speak(this.handle, percent === null ? null : [percent, words], 100);
    }
}
