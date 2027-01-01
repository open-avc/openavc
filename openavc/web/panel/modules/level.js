/**
 * The level controls, a slider and a fader: a control that sets a number by
 * how far along its travel it is, and shows the number its device reports.
 *
 * Both read one scale (LevelScale): a range, the response curve that turns
 * travel into a share of that range, and the device's own output range,
 * either stretched over the whole travel or reached only inside it (the dead
 * space). A reading comes in through it (`reading`, device to display); what
 * the control sends is the display value, which the server scales onto the
 * output range (`scale_value_forward` in openavc/core/ui_events.py), so the
 * two directions of that rule are written in two languages, held to one
 * corpus (tests/fixtures/level_scale_cases.json, run by
 * tests/test_level_scale_parity.py). Both send through one rate
 * (`liveSender`).
 *
 * A reversed range never stands a control on its head: a Min above its Max is
 * turned round, and so is an output range the control is held inside, so the
 * bottom of the travel is always the low number. An output range stretched
 * over the travel keeps its direction: the bottom sends Output Min, whichever
 * of the two is larger.
 *
 * The two controls read some settings differently, and each keeps its own
 * reading: the slider snaps a moved value and then holds it to the range and
 * the output range, the fader holds it to the output range and then snaps;
 * their readout decimals and rates default differently.
 *
 * The page review reads this module for what a slider or fader reads off its
 * definition (tests/test_ui_page_review_mirrors.py credits each renderer with
 * the class it builds, LevelControl beneath it and the functions they hand
 * the definition to, never the other control's class), so a definition is
 * only ever read here through a parameter named `element`, and no DOM node
 * is given that name.
 */

import { DRAG_ENDS, dragPointer, endDragAtTheWindow } from './press.js';
import { boundedNumber } from './project_values.js';
import { numberToShow } from './readings.js';

const DEFAULT_DB_RANGE = 60;
const SLIDER_RATE_MS = 100;
const FADER_RATE_MS = 50;
const FADER_DECIMALS = 1;
// A logarithmic slider gets at least this many positions, so the low end of
// its travel can still be reached finely.
const LOG_MIN_STEPS = 200;

/** A number held between two others, `low` winning when they cross. */
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

/**
 * Snap a value to the nearest multiple of `step`, then strip the binary float
 * noise that Math.round(value/step)*step leaves behind (a 0.1 step yielding
 * 0.30000000000000004) by rounding to the step's own decimal places. Without
 * it a fractional-step control puts that noise on the wire: the engine only
 * rounds again when a driver declares a decimals rule. A step that is not
 * positive means "don't snap".
 */
export function snapToStep(value, step) {
    if (!(step > 0)) return value;
    const snapped = Math.round(value / step) * step;
    // Decimal places the step implies (0.1 -> 1, 0.25 -> 2, 5 -> 0). Panel
    // steps are clean decimals, so String() never goes exponential here.
    const s = String(step);
    const dot = s.indexOf('.');
    const decimals = dot === -1 ? 0 : s.length - dot - 1;
    return decimals > 0 ? Number(snapped.toFixed(decimals)) : snapped;
}

/**
 * The response curve: physical travel (0..1, bottom to top) to a share of the
 * range (0..1). Linear is the identity. Logarithmic makes the travel linear
 * in decibels, so equal travel is an equal loudness step the way a real audio
 * fader feels, instead of all the audible change crammed into the top of the
 * throw; `dbRange` is how many dB the throw spans (larger is finer down low).
 * Purely a feel: the value handed to the device is unchanged, so the server
 * never sees the curve.
 */
function responseCurve(travelFrac, response, dbRange) {
    if (response !== 'logarithmic') return travelFrac;
    const D = dbRange > 0 ? dbRange : DEFAULT_DB_RANGE;
    const denom = Math.pow(10, D / 20) - 1;
    if (denom <= 0) return travelFrac;
    return (Math.pow(10, (D * travelFrac) / 20) - 1) / denom;
}

/** The curve backwards: a share of the range (0..1) to travel (0..1), to place a handle or a mark. */
function responseCurveInverse(valueFrac, response, dbRange) {
    if (response !== 'logarithmic') return valueFrac;
    const D = dbRange > 0 ? dbRange : DEFAULT_DB_RANGE;
    const denom = Math.pow(10, D / 20) - 1;
    if (denom <= 0) return valueFrac;
    const vf = Math.max(0, Math.min(1, valueFrac));
    return (20 / D) * Math.log10(vf * denom + 1);
}

/** The numbers a fader's scale is marked with: three to seven round ones, and both ends. */
function scaleMarks(min, max) {
    const range = max - min;
    if (range === 0) return [min];
    const rawStep = range / 5;
    const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
    const nice = [1, 2, 2.5, 5, 10].find(n => n * mag >= rawStep) * mag;
    const marks = [];
    const start = Math.ceil(min / nice) * nice;
    for (let v = start; v <= max + nice * 0.01; v += nice) {
        const rounded = Math.round(v * 1e6) / 1e6;
        if (rounded >= min && rounded <= max) marks.push(rounded);
    }
    if (marks.length === 0 || marks[0] > min) marks.unshift(min);
    if (marks[marks.length - 1] < max) marks.push(max);
    return marks;
}

/** A level value as its readout: `decimals` places (whole when none), then the unit. */
function formatLevel(value, decimals, unit) {
    const n = Number(value);
    const s = decimals > 0 ? n.toFixed(decimals) : String(Math.round(n));
    return unit ? `${s} ${unit}` : s;
}

/** The readout of a level nobody has reported: dashes, with the unit. */
function unknownText(unit) {
    return unit ? `-- ${unit}` : '--';
}

/**
 * What a slider and a fader both read off their definition. `defaults` are
 * the two each assumes for itself: readout `decimals` and the send `rateMs`.
 * Asked-for decimals are held to the project schema's bound
 * (modules/project_values.js), which a gauge and a label read too.
 */
function levelSettings(element, defaults) {
    return {
        step: element.step ?? 1,
        unit: element.unit || '',
        response: element.response || 'linear',
        dbRange: element.response_db_range != null ? Number(element.response_db_range) : DEFAULT_DB_RANGE,
        decimals: boundedNumber('UIElement', 'display_decimals', element.display_decimals) ?? defaults.decimals,
        sendOnRelease: element.send_on_release === true,
        rateMs: element.send_throttle_ms != null ? Number(element.send_throttle_ms) : defaults.rateMs,
        outputMin: element.output_min,
        outputMax: element.output_max,
        scaleToFull: element.scale_to_full !== false,
    };
}

/**
 * A control's scale: its display range (`min`..`max`), the response curve
 * along its travel, and the device's output range. Built from a range and
 * the settings levelSettings read.
 */
class LevelScale {
    constructor(min, max, settings) {
        this.min = min;
        this.max = max;
        this.span = max - min;
        this.response = settings.response;
        this.dbRange = settings.dbRange;
        // A blank end of the output range is the control's own (the
        // Builder's "Same as Min"); with both blank there is no output range.
        const ranged = settings.outputMin != null || settings.outputMax != null;
        this.outputMin = settings.outputMin ?? (ranged ? min : null);
        this.outputMax = settings.outputMax ?? (ranged ? max : null);
        this.scaleToFull = settings.scaleToFull;
        if (!this.scaleToFull && Number(this.outputMin) > Number(this.outputMax)) {
            [this.outputMin, this.outputMax] = [this.outputMax, this.outputMin];
        }
    }

    /**
     * Whether the device's output range is reached inside the travel rather
     * than across it: the dead space. An output range of one value is held
     * the same way whatever Scale to Full says, since nothing can be
     * stretched over it: the control stays at that value, which is what the
     * server sends from anywhere along the travel.
     */
    get limited() {
        if (!this.ranged) return false;
        return !this.scaleToFull || this.outputMin === this.outputMax;
    }

    /** Whether the control has a device output range at all. */
    get ranged() {
        return this.outputMin != null && this.outputMax != null;
    }

    /** The display value at `travel` (0..1) along the control. */
    valueAt(travel) {
        return this.min + responseCurve(travel, this.response, this.dbRange) * this.span;
    }

    /** How far along its travel (0..1) the control shows `value`. */
    travelOf(value) {
        return responseCurveInverse((value - this.min) / this.span, this.response, this.dbRange);
    }

    /** `value` held inside the device's output range. */
    toOutput(value) {
        return clamp(value, this.outputMin, this.outputMax);
    }

    /**
     * A device's reading as a display value. With none to show (none
     * reported, or one that is not a number: numberToShow, modules/readings.js),
     * null, except in the design canvas (`design`): there a sample in the
     * middle of the usable range, so an author sees the handle, fill and
     * readout before choosing a binding or connecting equipment. The sample
     * never enters state.
     */
    reading(raw, design) {
        const reported = numberToShow(raw);
        if (reported !== null) return this.fromDevice(reported);
        if (!design) return null;
        const low = this.limited ? Math.max(this.min, this.outputMin) : this.min;
        const high = this.limited ? Math.min(this.max, this.outputMax) : this.max;
        return low + (high - low) / 2;
    }

    /**
     * A device value on the display range: stretched back from the output
     * range, or as it is where the control is held to it. The server's
     * stretch forward is `scale_value_forward` (core/ui_events.py); the two
     * are held to one corpus, tests/fixtures/level_scale_cases.json.
     */
    fromDevice(deviceValue) {
        if (!this.ranged || this.limited) return deviceValue;
        const frac = (deviceValue - this.outputMin) / (this.outputMax - this.outputMin);
        return this.min + frac * this.span;
    }
}

/**
 * How a level control puts its value on the wire (`sendValue(value)`). While
 * it moves, at most one value per `rateMs`: the first movement goes out at
 * once, and a movement inside the interval is held and sent (the newest one
 * only) when the interval ends, so the stream always lands where the control
 * stopped. A rate of 0 sends every movement. `release(v)` ends a gesture: it
 * sends v now and drops anything held, so nothing stale can follow it. On a
 * control that streams (`streaming`), a release that only repeats the value
 * the stream just sent is skipped, so a tap or an arrow key press is one
 * command, not two. Each timer is handed to `keepTimer`, for the surface the
 * control is drawn on to clear when it ends. Times come from performance.now(), never Date.now(): a wall clock
 * that steps (a time sync at boot) would hold the stream for as long as the
 * step.
 */
export function liveSender(sendValue, rateMs, streaming, keepTimer) {
    const rate = Number(rateMs) > 0 ? Number(rateMs) : 0;
    let lastSentAt = -Infinity;
    let timer = null;
    let held;
    let streamed;   // what the stream last sent, forgotten at each release
    const put = (v) => {
        lastSentAt = performance.now();
        sendValue(v);
    };
    const cancel = () => {
        if (timer) { clearTimeout(timer); timer = null; }
    };
    return {
        live: (v) => {
            const wait = rate - (performance.now() - lastSentAt);
            if (wait <= 0) {
                cancel();
                streamed = v;
                put(v);
                return;
            }
            held = v;
            if (!timer) {
                timer = setTimeout(() => { timer = null; streamed = held; put(held); }, wait);
                keepTimer(timer);
            }
        },
        release: (v) => {
            const repeat = streaming && !timer && streamed === v;
            cancel();
            streamed = undefined;
            if (!repeat) put(v);
        },
    };
}

/**
 * What a slider and a fader share: the host they borrow from the panel, the
 * settings both read, their value binding's key, the readout and the sender.
 * A subclass sets `scale`.
 */
class LevelControl {
    constructor(element, host, settings) {
        this.host = host;
        this.step = settings.step;
        this.unit = settings.unit;
        this.decimals = settings.decimals;
        this.sendOnRelease = settings.sendOnRelease;
        this.valueKey = element.bindings?.show?.value?.key;
        this.sender = liveSender(host.sendValue, settings.rateMs, !settings.sendOnRelease, host.keepTimer);
    }

    /** `value` as the readout shows it. */
    format(value) {
        return formatLevel(value, this.decimals, this.unit);
    }

    /** The display value a reading draws at. */
    readingOf(raw) {
        return this.scale.reading(raw, this.host.design());
    }

    /** What the control is first drawn showing: its device's reading, or the design sample; null with neither. */
    startingReading() {
        const raw = this.valueKey ? this.host.read(this.valueKey) : undefined;
        return this.readingOf(raw);
    }
}

/** A control's range, read as numbers: a blank end is the default, and a reversed range is turned round. */
export function displayRange(element) {
    const min = parseFloat(element.min ?? 0);
    const max = parseFloat(element.max ?? 100);
    return min > max ? [max, min] : [min, max];
}

/** How many positions a slider's range input has: one per step, and never fewer than one (or LOG_MIN_STEPS). */
function travelSteps(span, step, response) {
    const rawSteps = step > 0 ? Math.round(span / step) : 0;
    return response === 'logarithmic' ? Math.max(rawSteps, LOG_MIN_STEPS) : Math.max(rawSteps, 1);
}

/**
 * A slider: a native range input over a fill. The input runs in a POSITION
 * domain (0..steps) rather than in display values, because a native thumb is
 * always linear in its own value and only the travel can carry the curve. For
 * a linear response a position is one value step.
 */
export class SliderControl extends LevelControl {
    constructor(element, host) {
        const settings = levelSettings(element, { decimals: null, rateMs: SLIDER_RATE_MS });
        super(element, host, settings);
        this.scale = new LevelScale(...displayRange(element), settings);
        if (this.decimals == null) this.decimals = this.step < 1 ? 1 : 0;
        this.steps = travelSteps(this.scale.span, this.step, settings.response);
        this.vertical = element.orientation === 'vertical';
        this.showValue = element.style?.show_value === true;
        this.id = element.id;
        this.label = element.label || element.id;
    }

    /** What a screen reader calls it, once its words change. */
    rename(label) {
        this.label = label || this.id;
        this.input.setAttribute('aria-label', this.label);
    }

    /** Draw the track, its fill, the range input and the readout into `el`. */
    mount(el) {
        const wrapper = document.createElement('div');
        wrapper.className = 'slider-track-wrapper';
        const track = document.createElement('div');
        track.className = 'slider-track';
        this.fill = document.createElement('div');
        this.fill.className = 'slider-fill';
        track.appendChild(this.fill);
        wrapper.appendChild(track);
        this.input = this.drawInput();
        this.drawStart();
        this.listen();
        wrapper.appendChild(this.input);
        el.appendChild(wrapper);
        if (this.valueDisplay) el.appendChild(this.valueDisplay);
    }

    drawInput() {
        const input = document.createElement('input');
        input.type = 'range';
        input.setAttribute('aria-label', this.label);
        input.min = 0;
        input.max = this.steps;
        input.step = 1;
        return input;
    }

    /** The starting position, fill, spoken value and readout. */
    drawStart() {
        this.input.value = this.positionOf(this.startingReading() ?? this.scale.min);
        this.fillFromInput();
        const start = this.valueAtPosition(parseFloat(this.input.value));
        this.input.setAttribute('aria-valuetext', this.format(start));
        this.valueDisplay = null;
        if (this.showValue) {
            this.valueDisplay = document.createElement('div');
            this.valueDisplay.className = 'slider-value';
            this.valueDisplay.textContent = this.format(start);
        }
    }

    listen() {
        const input = this.input;
        input.addEventListener('input', () => this.moved());
        // 'change' fires when the value is committed: a release, a key.
        input.addEventListener('change', () => this.committed());
        // A drag in progress keeps readings off the thumb (the panel checks
        // `_dragging` before showing one). A range input is not reliably
        // focused during a touch drag, so every end of a drag is listened for
        // (press.js), not only its blur.
        input.addEventListener('pointerdown', () => { input._dragging = true; });
        const endDrag = () => { input._dragging = false; };
        for (const type of DRAG_ENDS) input.addEventListener(type, endDrag);
    }

    /** The thumb moved: redraw, and stream the value unless the control sends on release only. */
    moved() {
        const input = this.input;
        // Dead-space mode: the thumb cannot travel past the device's output limits.
        if (this.scale.limited) {
            const lo = this.positionOf(this.scale.outputMin);
            const hi = this.positionOf(this.scale.outputMax);
            input.value = clamp(parseFloat(input.value), Math.min(lo, hi), Math.max(lo, hi));
        }
        this.fillFromInput();
        const v = this.valueAtPosition(parseFloat(input.value));
        input.setAttribute('aria-valuetext', this.format(v));
        if (this.valueDisplay) this.valueDisplay.textContent = this.format(v);
        if (!this.sendOnRelease) this.sender.live(v);
    }

    /** The release sends the final value: the one command on send-on-release, where a live drag lands otherwise. */
    committed() {
        const v = this.valueAtPosition(parseFloat(this.input.value));
        if (this.valueDisplay) this.valueDisplay.textContent = this.format(v);
        this.sender.release(v);
    }

    /** The input position (0..steps) that shows display value `value`. */
    positionOf(value) {
        // A flat range is the start of the curve, not travel 0: the curve
        // backwards is not 0 there when its dB span overflows.
        const share = this.scale.span !== 0 ? (value - this.scale.min) / this.scale.span : 0;
        const travel = responseCurveInverse(share, this.scale.response, this.scale.dbRange);
        return clamp(Math.round(travel * this.steps), 0, this.steps);
    }

    /** The display value at input position `pos`: on the curve, snapped to the step, held to the range and any dead space. */
    valueAtPosition(pos) {
        let v = this.scale.valueAt(this.steps > 0 ? pos / this.steps : 0);
        if (this.step > 0) v = snapToStep(v, this.step);
        v = clamp(v, this.scale.min, this.scale.max);
        if (this.scale.limited) v = this.scale.toOutput(v);
        return v;
    }

    fillFromInput() {
        this.fillTo(this.steps > 0 ? (parseFloat(this.input.value) / this.steps) * 100 : 0);
    }

    fillTo(pct) {
        if (this.vertical) this.fill.style.height = pct + '%';
        else this.fill.style.width = pct + '%';
    }

    /** Show the device's reading, or that there is none. */
    show(raw, offline) {
        const value = this.readingOf(raw);
        if (offline || value === null) {
            this.showUnknown(offline || this.host.marksNoValue());
            return;
        }
        const input = this.input;
        input.classList.remove('no-reading');
        const pos = this.positionOf(value);
        input.value = pos;
        input.setAttribute('aria-valuetext', this.format(value));
        this.fillTo(this.steps > 0 ? (pos / this.steps) * 100 : 0);
        if (this.valueDisplay) this.valueDisplay.textContent = this.format(value);
    }

    /**
     * Nothing to read: the device unreachable, the key gone, or a live device
     * that has not reported it yet. The fill empties, the thumb is hidden (a
     * thumb at the bottom is a claim of minimum) and the readout says so
     * rather than printing the range's floor as a value. Not `marked`, the
     * project draws its own: the thumb stays, at the lowest, and the readout
     * is blank.
     */
    showUnknown(marked = true) {
        const input = this.input;
        input.value = this.positionOf(this.scale.min);
        input.removeAttribute('aria-valuetext');
        input.classList.toggle('no-reading', marked);
        this.fillTo(0);
        if (this.valueDisplay) this.valueDisplay.textContent = marked ? unknownText(this.unit) : '';
    }
}

/** 1 for a key that steps a fader up, -1 for one that steps it down, 0 for any other. */
function keyStep(key) {
    if (key === 'ArrowUp' || key === 'ArrowRight') return 1;
    if (key === 'ArrowDown' || key === 'ArrowLeft') return -1;
    return 0;
}

/** What a screen reader calls a fader: its label, or that it is one. */
const faderName = (id, label) => label || `Fader ${id}`;

/**
 * A fader: a handle on a track, dragged by mouse or touch or stepped with the
 * arrow keys, beside an optional scale of marks, over an optional readout.
 */
export class FaderControl extends LevelControl {
    constructor(element, style, host) {
        const settings = levelSettings(element, { decimals: FADER_DECIMALS, rateMs: FADER_RATE_MS });
        super(element, host, settings);
        this.scale = new LevelScale(...displayRange(element), settings);
        this.horizontal = (element.orientation || 'vertical') === 'horizontal';
        this.showValue = style.show_value !== false;
        this.showScale = style.show_scale !== false;
        this.id = element.id;
        this.label = faderName(element.id, element.label);
        // The finger or the mouse a drag follows (press.js dragPointer), and
        // what takes its ends off the window again, while one is held.
        this.drag = null;
        this.stopEnds = null;
        // The pointerdown the browser numbered the next grab's finger or mouse with.
        this.pointerDown = null;
    }

    /** What a screen reader calls it, once its words change. */
    rename(label) {
        this.label = faderName(this.id, label);
        this.handle.setAttribute('aria-label', this.label);
    }

    /** Draw the scale, the track and its handle, and the readout into `el`, then listen. */
    mount(el) {
        const body = document.createElement('div');
        body.className = 'fader-body';
        if (this.showScale) body.appendChild(this.drawMarks());
        this.trackWrap = this.drawTrack();
        body.appendChild(this.trackWrap);
        el.appendChild(body);
        this.valueDisplay = null;
        if (this.showValue) {
            this.valueDisplay = document.createElement('div');
            this.valueDisplay.className = 'fader-value';
            this.valueDisplay.textContent = this.format(0);
            el.appendChild(this.valueDisplay);
        }
        // Drawn by the function a drag uses, spoken value included: the arrow
        // keys read their starting point back from it.
        const start = clamp(this.startingReading() ?? 0, this.scale.min, this.scale.max);
        this.dragValue = start;
        this.place(start);
        this.listen();
    }

    drawMarks() {
        const marks = document.createElement('div');
        marks.className = 'fader-scale';
        for (const m of scaleMarks(this.scale.min, this.scale.max)) {
            const mark = document.createElement('div');
            mark.className = 'fader-mark';
            this.atTravel(mark, this.scale.travelOf(m));
            mark.textContent = m.toString();
            marks.appendChild(mark);
        }
        return marks;
    }

    drawTrack() {
        const trackWrap = document.createElement('div');
        trackWrap.className = 'fader-track-wrap';
        const track = document.createElement('div');
        track.className = 'fader-track';
        trackWrap.appendChild(track);
        if (this.scale.limited) this.drawDeadSpace(trackWrap);
        this.handle = this.drawHandle();
        trackWrap.appendChild(this.handle);
        return trackWrap;
    }

    /**
     * Shade the travel past the device's output limits, at either end. Placed
     * through the response curve, so a band lines up with where the handle
     * actually stops on a logarithmic fader.
     */
    drawDeadSpace(trackWrap) {
        const maxFrac = this.scale.travelOf(this.scale.outputMax);
        const minFrac = this.scale.travelOf(this.scale.outputMin);
        if (maxFrac < 1) trackWrap.appendChild(this.deadBand(`${maxFrac * 100}%`, '0'));
        if (minFrac > 0) trackWrap.appendChild(this.deadBand('0', `${(1 - minFrac) * 100}%`));
    }

    /** A dead-space band: from `start` along the travel to `end` short of its far end, across the whole track. */
    deadBand(start, end) {
        const dead = document.createElement('div');
        dead.className = 'fader-dead-space';
        const [from, to, side, otherSide] = this.horizontal
            ? ['left', 'right', 'top', 'bottom']
            : ['bottom', 'top', 'left', 'right'];
        dead.style[from] = start;
        dead.style[to] = end;
        dead.style[side] = '0';
        dead.style[otherSide] = '0';
        return dead;
    }

    drawHandle() {
        const handle = document.createElement('div');
        handle.className = 'fader-handle';
        handle.setAttribute('role', 'slider');
        handle.setAttribute('aria-label', this.label);
        handle.setAttribute('aria-valuemin', String(this.scale.min));
        handle.setAttribute('aria-valuemax', String(this.scale.max));
        handle.tabIndex = 0;
        return handle;
    }

    /** Put `node` at `frac` (0..1) along the travel. */
    atTravel(node, frac) {
        if (this.horizontal) node.style.left = `${frac * 100}%`;
        else node.style.bottom = `${frac * 100}%`;
    }

    /** Draw display value `value`: the handle where the curve puts it, its spoken value and the readout. */
    place(value) {
        this.drawAt(value, this.scale.travelOf(value));
    }

    drawAt(value, travel) {
        this.atTravel(this.handle, travel);
        this.handle.setAttribute('aria-valuenow', String(Math.round(value * 10) / 10));
        if (this.valueDisplay) this.valueDisplay.textContent = this.format(value);
    }

    listen() {
        const wrap = this.trackWrap;
        this.onMove = (e) => {
            // Only a move of the drag's own finger: another finger moving
            // would otherwise send this fader's value again at its rate.
            const point = this.drag && this.drag.pointOf(e);
            if (!point) return;
            e.preventDefault();
            this.follow(point);
        };
        // A browser sends a finger's or the mouse's pointerdown just before
        // its touchstart or mousedown; the first since the last grab numbers it.
        wrap.addEventListener('pointerdown', (e) => {
            if (!this.pointerDown) this.pointerDown = e;
        });
        wrap.addEventListener('mousedown', (e) => this.grab(e, 'mousemove'));
        wrap.style.touchAction = 'none';
        wrap.addEventListener('touchstart', (e) => this.grab(e, 'touchmove'));
        // The keys go through the same rate as a drag, so a held key streams
        // and its last step always lands.
        this.handle.addEventListener('keydown', (e) => this.stepByKey(e));
        // A drag still going when the surface it is drawn on ends lands its
        // last value and stops listening to the document and the window.
        this.host.onEnd(() => this.release());
    }

    /**
     * Take hold: follow the finger or the mouse that pressed (press.js
     * dragPointer), its moves sent as `moves`, and end at the first of its
     * own drag's ends the window hears (press.js), a cancel and a lost focus
     * included. A second finger on a fader already held is not its drag; a
     * press the drag owns is its own finger or the mouse back down after an
     * end the browser never delivered, and takes hold again.
     */
    grab(e, moves) {
        e.preventDefault();
        const pointerDown = this.pointerDown;
        this.pointerDown = null;
        if (this.drag && !this.drag.owns(e)) return;
        this.letGo();
        this.drag = dragPointer(e, this.trackWrap, pointerDown);
        this.stopEnds = endDragAtTheWindow(() => this.release(), this.drag.owns);
        document.addEventListener(moves, this.onMove);
        // Keeps readings off the handle mid-drag (show).
        this.handle._dragging = true;
        this.follow(this.drag.pointOf(e));
    }

    /** Stop following a drag's finger or mouse and listening for its ends, its value sent or not. */
    letGo() {
        if (this.stopEnds) this.stopEnds();
        this.stopEnds = null;
        if (this.drag) this.drag.stop();
        this.drag = null;
    }

    /** Move to `point`, where the drag's finger or mouse is. */
    follow(point) {
        const val = this.valueAtPointer(point);
        this.dragValue = val;
        this.place(val);
        if (!this.sendOnRelease) this.sender.live(val);
    }

    /** The display value under `point`. */
    valueAtPointer(point) {
        const rect = this.trackWrap.getBoundingClientRect();
        const frac = this.horizontal
            ? clamp((point.clientX - rect.left) / rect.width, 0, 1)
            : 1 - clamp((point.clientY - rect.top) / rect.height, 0, 1);
        return this.valueAtTravel(frac);
    }

    /** The display value at `travel` (0..1) along the track: on the curve, held to any dead space, snapped to the step. */
    valueAtTravel(travel) {
        let val = this.scale.valueAt(travel);
        if (this.scale.limited) val = this.scale.toOutput(val);
        return snapToStep(val, this.step);
    }

    /** End a drag: send its final value once, and stop listening to the document and the window. */
    release() {
        const wasDragging = this.drag !== null;
        this.letGo();
        this.pointerDown = null;
        this.handle._dragging = false;
        // On send-on-release this is the only send; on a live fader it lands
        // the stream on the end value.
        if (wasDragging) this.sender.release(this.dragValue);
        // A drag on an unreachable device leaves the readout showing the
        // number the operator dragged to, the confident wrong value this
        // control must not draw, so it goes straight back to unknown. (A drag
        // on a live device whose command is then refused is the other half,
        // answered when the refusal arrives: the panel's
        // _revertRefusedInteraction.)
        if (wasDragging && this.host.offline()) this.showUnknown();
        document.removeEventListener('mousemove', this.onMove);
        document.removeEventListener('touchmove', this.onMove);
    }

    /** An arrow key steps the value from the one it is showing (the bottom of the range when none). */
    stepByKey(e) {
        const direction = keyStep(e.key);
        if (!direction) return;
        e.preventDefault();
        const current = parseFloat(this.handle.getAttribute('aria-valuenow') || String(this.scale.min));
        const next = this.keyStepFrom(current, direction);
        this.place(next);
        this.sender.live(next);
    }

    /**
     * The value an arrow key steps to from `current`, up (1) or down (-1):
     * one step along, snapped, held to the range and to any dead space, so
     * the keys stop where a drag does.
     */
    keyStepFrom(current, direction) {
        const next = direction > 0
            ? Math.min(this.scale.max, snapToStep(current + this.step, this.step))
            : Math.max(this.scale.min, snapToStep(current - this.step, this.step));
        return this.scale.limited ? this.scale.toOutput(next) : next;
    }

    /** Show the device's reading, or that there is none; never while the handle is held. */
    show(raw, offline) {
        if (this.handle._dragging) return;
        const value = this.readingOf(raw);
        if (offline || value === null) {
            this.showUnknown(offline || this.host.marksNoValue());
            return;
        }
        this.handle.classList.remove('no-reading');
        const shown = clamp(value, this.scale.min, this.scale.max);
        // The arrow keys read their starting point off the spoken value, so
        // a reading that moves the handle moves that too.
        this.drawAt(shown, this.scale.span > 0 ? this.scale.travelOf(shown) : 0);
    }

    /**
     * Nothing to show: the device is gone, or it is right there and has not
     * reported this reading yet. The handle is hidden rather than parked at
     * the floor: a handle at the bottom is a claim of minimum, and on a
     * -80..0 fader that reads as fully attenuated. What was photographed for
     * the offline fault was the opposite claim, a handle at the top over
     * "0.0 dB", on an amplifier sitting at -6.0 and muted.
     *
     * `no-reading` goes on the handle rather than on the element, because the
     * element's `device-offline` mark is a different statement (dimmed and
     * dashed: "this control cannot be trusted") and a live device that simply
     * has not answered yet has earned neither.
     */
    showUnknown(marked = true) {
        this.atTravel(this.handle, 0);
        this.handle.removeAttribute('aria-valuenow');
        this.handle.classList.toggle('no-reading', marked);
        if (this.valueDisplay) this.valueDisplay.textContent = marked ? unknownText(this.unit) : '';
    }
}
