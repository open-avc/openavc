/**
 * The level meter: a bar of segments, each in the zone its place in the
 * range falls in (green, yellow, red, coloured by the stylesheet's
 * `[data-zone]` rules so a theme recolours them), lit up to a reading, with
 * the loudest recent reading held as a peak segment for a moment.
 *
 * `LevelMeterControl` draws the bar once and later shows each reading on it.
 * The peak it holds is the control's own: a page redraw draws a new meter
 * and starts again, and a refusal redraw shows the same meter again with its
 * peak kept. The panel keeps the element, its caption, its theme style, the
 * binding, the memo of what was last shown and the unavailable mark.
 *
 * The page review's renderer scan (tests/test_ui_page_review_mirrors.py)
 * credits LevelMeterControl to the level meter, the one renderer that hands
 * this module a definition, so it reads only the meter's own properties.
 */

import { numberToShow } from './readings.js';

export class LevelMeterControl {
    /** `style` is the element's style over the theme's level meter defaults. */
    constructor(element, style) {
        this.horizontal = element.orientation === 'horizontal';
        this.min = element.min ?? -60;
        this.max = element.max ?? 0;
        this.segments = style.meter_segments || 20;
        this.showPeak = style.show_peak !== false;
        this.greenTo = style.green_to ?? -12;
        this.yellowTo = style.yellow_to ?? -3;
        // Zones wholly under the range (dB ones on a meter from 0 to 100) say
        // nothing about it, so the bar is one colour.
        this.zoned = Math.max(this.greenTo, this.yellowTo) > this.min || this.max <= this.min;
        this.peakHoldMs = style.peak_hold_ms || 1500;
        this.peakValue = -Infinity;
        this.peakTime = 0;
    }

    /** Draw the bar into `el`, bottom (or left) the range's low end. */
    mount(el) {
        this.bar = document.createElement('div');
        this.bar.className = 'meter-bar';
        for (let i = 0; i < this.segments; i++) {
            const seg = document.createElement('div');
            seg.className = 'meter-segment';
            const segFrac = this.segments > 1 ? i / (this.segments - 1) : 0;
            seg.dataset.zone = this._zoneAt(this.min + segFrac * (this.max - this.min));
            this.bar.appendChild(seg);
        }
        el.appendChild(this.bar);
    }

    /** Light the segments up to a reading and mark the held peak; none lit without one. */
    show(raw, offline) {
        const reading = numberToShow(raw, offline);
        if (reading === null) {
            this._clear();
            return;
        }
        const value = Math.max(this.min, Math.min(this.max, reading));
        const span = this.max - this.min;
        const litCount = Math.round(this._shareOf(value, span) * this.segments);
        this._holdPeak(value);
        const peakIdx = this.segments > 1 ? Math.round(this._shareOf(this.peakValue, span) * (this.segments - 1)) : 0;
        this._light(litCount, peakIdx);
        this._fallAfterHold(raw, offline, value);
    }

    /** A held peak falls once its hold has run out, with or without another reading. */
    _fallAfterHold(raw, offline, value) {
        clearTimeout(this.falling);
        if (this.peakValue <= value) return;
        this.falling = setTimeout(() => this.show(raw, offline), this.peakTime + this.peakHoldMs + 1 - Date.now());
    }

    /** Where a value sits along the range, 0 to 1; 0 when the range has no width. */
    _shareOf(value, span) {
        return span > 0 ? (value - this.min) / span : 0;
    }

    /** Nothing lit and no peak: cleared rather than frozen at the level it last reported. */
    _clear() {
        clearTimeout(this.falling);
        this.peakValue = -Infinity;
        for (const s of this.bar.querySelectorAll('.meter-segment')) { s.classList.remove('lit'); s.classList.remove('peak'); }
    }

    _light(litCount, peakIdx) {
        const segs = this.bar.querySelectorAll('.meter-segment');
        for (let i = 0; i < segs.length; i++) {
            segs[i].classList.toggle('lit', i < litCount);
            segs[i].classList.toggle('peak', this.showPeak && i === peakIdx && i >= litCount);
        }
    }

    /** A louder reading becomes the peak at once; a quieter one only once the hold has run out. */
    _holdPeak(value) {
        const now = Date.now();
        if (value > this.peakValue || now - this.peakTime > this.peakHoldMs) {
            this.peakValue = value;
            this.peakTime = now;
        }
    }

    _zoneAt(segValue) {
        if (!this.zoned) return 'green';
        if (segValue >= this.yellowTo) return 'red';
        if (segValue >= this.greenTo) return 'yellow';
        return 'green';
    }
}
