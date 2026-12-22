/**
 * What the panel says about itself over the whole page (held as
 * `app._status`): the connection's word in the corner, the cover while the
 * connection is lost and the page taking no touches under it, and the
 * "Simulated" tag. Each is the project's to turn off (`modules/automatic.js`,
 * which also keeps the marks a project's stylesheet draws its own from).
 *
 * The panel lends `host`, each read at call time: `settings()`,
 * `state(key)`, `hasProject()` (whether a definition has arrived),
 * `designing()` (the design canvas), `builderPreview()` (a frame of the
 * Builder's that is not being tried out), `embedded()`, `root()` (the page's
 * node), `wordEl()` (the corner's) and `revert(elementId)`.
 */

import { markPanel, panelDoes } from './automatic.js';

/** How long "Connected" stays once the connection is back. */
const WORD_STAYS_MS = 3000;

export class PanelStatus {
    constructor(host) {
        this._host = host;
        this._hideTimer = null;
        this._wordWaits = false;
        /** True while the panel has lost the server. */
        this.lost = false;
    }

    /** The connection came or went. */
    connection(connected) {
        this.word(connected);
        this._takeTouches(connected);
        this.lost = !connected;
        document.body.classList.toggle('panel-offline', !connected);
    }

    /** The project's choices are here, or changed. */
    choices() {
        markPanel(this._host.settings(), this._host.designing());
        if (this._wordWaits) this.word(true);
        this.simulated();
    }

    /** The connection's word in the corner: shown while it is lost, flashed
     *  when it comes back. */
    word(connected) {
        clearTimeout(this._hideTimer);
        const el = this._host.wordEl();
        el.textContent = connected ? 'Connected' : 'Disconnected';
        el.className = connected ? 'connected' : 'disconnected';
        // Whether the project wants the word is not known before the project
        // is: the first connection's waits for it (`choices`).
        this._wordWaits = connected && !this._host.hasProject();
        if (!connected) return;
        const hide = () => el.classList.add('hidden');
        // The Builder's Preview reconnects every time it opens, and the
        // IDE shows its own connection state: no flash over the page.
        if (this._wordWaits || this._host.embedded()) hide();
        else this._hideTimer = setTimeout(hide, WORD_STAYS_MS);
    }

    /** The cover, and the page taking touches only while connected; neither
     *  when the project shows a lost connection its own way. */
    _takeTouches(connected) {
        const taken = connected || !this._covers();
        document.getElementById('offline-overlay')?.classList.toggle('visible', !taken);
        // Open overlays/sidebars live on document.body, outside the root, so
        // toggle their interactivity too — otherwise taps on an already-open
        // overlay (matrix lock/mute, keypad) still flip local optimistic UI
        // while the command is silently dropped offline.
        const pages = [this._host.root(), ...document.querySelectorAll('.panel-overlay')];
        for (const page of pages.filter(Boolean)) page.style.pointerEvents = taken ? '' : 'none';
    }

    /** Whether the project has the panel cover the page while the connection is lost. */
    _covers() {
        return panelDoes(this._host.settings(), 'auto_offline_cover');
    }

    /** An overlay just opened takes touches as the page under it does. */
    overlayOpened(overlay) {
        if (this.lost && this._covers()) overlay.style.pointerEvents = 'none';
    }

    /** A press nobody took is a refused one: with the project showing the lost
     *  connection its own way, a control can still be touched. */
    unsent(elementId) {
        if (this.lost && elementId) setTimeout(() => this._host.revert(elementId), 0);
    }

    /**
     * The "Simulated" tag in a corner while the devices are connected to
     * simulators instead of the real equipment. Simulation stays on through a
     * restart until somebody stops it, so a panel in a space left simulating
     * says so to whoever is standing at it. Never in the IDE's own previews:
     * the IDE says it across the top of every view.
     */
    simulated() {
        if (this._host.builderPreview()) return;
        const on = this._host.state('system.simulation_active') === true;
        document.body.classList.toggle('panel-simulated', on);
        const tag = document.getElementById('simulation-tag') || (on && drawTag());
        if (tag) tag.classList.toggle('visible', on);
    }
}

function drawTag() {
    const tag = document.createElement('div');
    tag.id = 'simulation-tag';
    tag.textContent = 'Simulated';
    document.body.appendChild(tag);
    return tag;
}
