/**
 * The panel being tried out in the Programmer: the page in Panel Settings >
 * Automatic behavior and the stylesheet's "Show as" (`preview=1&tryout=1`).
 *
 * It behaves as a live panel does, so what is shown is what a space would
 * see, and it is connected to nothing: no socket, no server's state, and a
 * press goes nowhere. What it stands in for is one named case (`show`):
 *
 *   normal            values as the Programmer sends them
 *   device_away       (the state sent says the device is away)
 *   no_value          (the state sent holds no reading)
 *   macro_running     every macro a control's press runs is going, over and over
 *   command_refused   each command is refused a moment after it is sent
 *   error_messages    a failed command's message, at once and on each press
 *   offline_cover     the connection to the system is lost
 *   connection_tag    the word in the corner alone
 *   simulated_tag     the devices are simulated
 *   touch_effects     nothing of its own: a finger is what shows it
 *   notes             (the page sent holds a picture that is not there)
 *
 * The rule worth knowing before changing anything here: a case is made to
 * happen through the same door a real one comes through, never drawn here, so
 * it follows the project's switches and stylesheet by itself.
 */

/** How long a run takes to go from start to end, and how often it moves. */
const RUN_MS = 6000;
const RUN_TICK_MS = 250;
const RUN_STEPS = ['Starting', 'Warming up', 'Almost ready'];
const REFUSED_AFTER_MS = 500;
const SAMPLE_FAILURE = "Can't reach the projector. Check its power and network connection.";

/** Is this Builder frame one to try out, rather than the live Preview? */
export function isTryout(params, embedded) {
    return embedded && params.get('tryout') === '1';
}

export class Tryout {
    /**
     * @param host the panel, lent: `runs()` (modules/macro_runs.js),
     *     `set(changes)`, `refuse(elementId)`, `fail(text)`, `quiet()` (take
     *     the failure message down), `connected(is)` and `word(connected)`.
     */
    constructor(host) {
        this._host = host;
        this._show = 'normal';
        this._timers = new Set();
        this._runTimer = null;
    }

    /** Show a case, on the page just drawn. */
    show(name) {
        this._stop();
        this._show = name || 'normal';
        this._host.connected(this._show !== 'offline_cover');
        if (this._show === 'macro_running') this._run();
        if (this._show === 'error_messages') this._host.fail(SAMPLE_FAILURE);
        if (this._show === 'connection_tag') this._host.word(false);
    }

    /** A control sent something: what answers it here. */
    sent(msg) {
        const id = msg?.element_id;
        if (!id) return;
        if (this._show === 'command_refused') this._later(() => this._host.refuse(id), REFUSED_AFTER_MS);
        if (this._show === 'error_messages') this._later(() => this._host.fail(SAMPLE_FAILURE), 100);
    }

    /** Every macro the page runs, from start to end and round again. */
    _run() {
        const macros = this._host.runs().onScreen();
        let at = 0;
        const move = () => {
            const share = (at % RUN_MS) / RUN_MS;
            const step = Math.floor(share * RUN_STEPS.length);
            for (const id of macros) {
                if (at === 0) this._host.runs().started({ macro_id: id, total_steps: RUN_STEPS.length });
                this._host.runs().progress({
                    macro_id: id, step_index: step, total_steps: RUN_STEPS.length, description: RUN_STEPS[step],
                });
            }
            this._host.set(Object.fromEntries(macros.flatMap((id) => [
                [`system.macro.${id}.running`, true],
                [`system.macro.${id}.progress`, Math.round(share * 100)],
                [`system.macro.${id}.step`, RUN_STEPS[step]],
            ])));
            at += RUN_TICK_MS;
        };
        move();
        this._runTimer = setInterval(move, RUN_TICK_MS);
    }

    _later(fn, ms) {
        const timer = setTimeout(() => {
            this._timers.delete(timer);
            fn();
        }, ms);
        this._timers.add(timer);
    }

    _stop() {
        clearInterval(this._runTimer);
        this._runTimer = null;
        for (const timer of this._timers) clearTimeout(timer);
        this._timers.clear();
        this._host.quiet();
        if (this._show === 'macro_running') this._host.runs().forgetRuns();
    }
}
