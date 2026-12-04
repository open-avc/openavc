/**
 * A press and a drag: how each ends however the browser delivers its end,
 * and which frame a press sends when it is pressed and when it is let go, a
 * button's in each of its four modes and a camera preset's, always a tap.
 *
 *   tap         -- `ui.press` at the press
 *   hold_repeat -- `ui.press` at the press and again every interval while held
 *   tap_hold    -- nothing at the press; at the release `ui.hold` if it was
 *                  held for the threshold, else `ui.press`
 *   toggle      -- `ui.toggle_off` while the toggle's own light would be lit
 *                  (modules/toggle.js `toggleLit`: its reading is its value
 *                  and its device answers), else `ui.press`; a toggle with
 *                  no key is a tap
 *
 * and `ui.release` at every release. The release cannot be missed: kiosk
 * WebViews and mobile browsers sometimes swallow the button's own touchend,
 * so the window's release and blur end the press too, and a press that is
 * let go twice sends one release. A press follows the finger that pressed
 * it the way a drag does (`dragPointer`): another finger's lift, on another
 * button or anywhere on the page, does not let it go, so a hold-to-move
 * button keeps moving while another finger lifts; and a second finger on a
 * button already held is not its press.
 *
 * The rule worth knowing before changing anything here: the toggle's verdict
 * is copied on the server (`resolve_press` in core/press_rule.py), which
 * checks a toggle without pressing it, and tests/test_press_parity.py runs
 * both over one corpus, a device away and a device asleep included. A change
 * to `pressOf` or `frameAtPress` goes there too.
 *
 * The hold timers are the panel's (`holdTimers`): a page change, a dialog
 * closing, the socket dropping and the panel going to the background each
 * end them, so the panel lends `repeat` and `endHold` to every press.
 *
 * A drag (a slider, a fader, a routing matrix's crosspoint) ends on one set
 * of events, `DRAG_ENDS`: a pointer, a mouse or a touch let go, the browser
 * cancelling the pointer or the touch, or the window losing focus with the
 * finger or the mouse still down. A drag that missed its end would stay
 * held, following the next finger anywhere on the page. A fader's and a
 * crosspoint's drag also follows only the finger that started it
 * (`dragPointer`), so a second finger or a palm neither moves it nor ends it.
 */

import { pressTiming } from './project_values.js';
import { toggleLit } from './toggle.js';

/** The ends of a drag that let it go where it is: a pointer, a mouse (a fader starts on its mousedown) or a touch lifted. */
const DRAG_LET_GO = ['pointerup', 'mouseup', 'touchend'];

/**
 * The ends of a drag that abandon it: the browser cancelling the pointer or
 * the touch (a system gesture, a notification pulled down) and the window
 * losing focus. None carries a point the drag was let go over.
 */
const DRAG_ABANDONED = ['pointercancel', 'touchcancel', 'blur'];

/** Every way a drag ends. A slider listens for them on its own range input, a fader and a crosspoint at the window. */
export const DRAG_ENDS = [...DRAG_LET_GO, ...DRAG_ABANDONED];

/**
 * End a drag at the first of its ends the window hears that `owns` says is
 * its own (every end, when it is not given), once: `onEnd(event, letGo)`,
 * `letGo` false for a cancel or a lost focus. Every listener comes off at
 * that end; the function returned takes them off for a drag something else
 * ended (its page redrawn).
 */
export function endDragAtTheWindow(onEnd, owns = () => true) {
    const end = (e) => {
        if (!owns(e)) return;
        stop();
        onEnd(e, DRAG_LET_GO.includes(e.type));
    };
    const stop = () => {
        for (const type of DRAG_ENDS) window.removeEventListener(type, end);
    };
    for (const type of DRAG_ENDS) window.addEventListener(type, end, { passive: true });
    return stop;
}

/**
 * The one finger, pen or mouse a press or a drag follows: the one whose
 * press, `down` on `target`, started it. `down` is a pointerdown (a
 * crosspoint's), or a touchstart or a mousedown (a button's, a fader's), and
 * `pointerDown` the pointerdown the browser numbered it with just before (a
 * pointerdown `down` is its own). Another finger or a palm on the glass is
 * not the press's, so its move draws nothing and its lift ends nothing. Told
 * apart:
 *
 *   a pointer event -- by the pointerId of its pointerdown;
 *   a touch event   -- by the press's own touch: a touchstart's, the one on
 *                      `target`; a pointerdown's, learnt from the first
 *                      touchstart `target` hears after it (a browser sends a
 *                      finger's pointerdown and then its touchstart, and
 *                      numbers the two apart); a lift is the press's when its
 *                      own touch is no longer on the glass, lifted now or
 *                      lifted with no event of its own;
 *   a mouse event   -- never the press's when a numbered touch pressed it (a
 *                      control that cancels its touchstart hears no mouse
 *                      events from its own finger); otherwise the press's
 *                      only while its pointer is the primary one, the only
 *                      one a browser makes mouse events for.
 *
 * The window losing focus, a pointer event while the press's pointerdown is
 * not known, and a touch event while its own touch is not known, are every
 * press's: nothing tells them apart, and a press that let one pass could
 * miss its only end.
 *
 * `owns(e)` says whether an event is the press's, `pointOf(e)` where the
 * press's pointer was for it (a touch event carries its point among its
 * changed touches; null for a touch event its own touch did not move, press
 * or lift in; a touch event that numbers no touch is read at its first), and
 * `stop()` stops listening for the touch.
 */
export function dragPointer(down, target, pointerDown = down) {
    const press = {
        pointer: pointerDown && pointerDown.type === 'pointerdown' ? pointerDown : null,
        byTouch: down.type === 'touchstart',
    };
    const touch = ownTouch(down, target);
    return {
        owns: (e) => ownsEvent(e, press, touch.id),
        pointOf: (e) => pointIn(e, touch.id),
        stop: () => touch.stop(),
    };
}

/**
 * The touch a press made: its number (null while not known), the one on
 * `target` for a touchstart, learnt for a touch's pointerdown from the first
 * touchstart `target` hears after it.
 */
function ownTouch(down, target) {
    const touch = { id: null, stop: () => {} };
    const learn = (e) => {
        const own = Array.from(e.changedTouches || []).find((t) => target.contains(t.target));
        if (own) touch.id = own.identifier;
    };
    if (down.type === 'touchstart') {
        learn(down);
    } else if (down.pointerType === 'touch') {
        target.addEventListener('touchstart', learn, { once: true, passive: true });
        touch.stop = () => target.removeEventListener('touchstart', learn);
    }
    return touch;
}

/** The touch numbered `id` among `touches`, or undefined. */
const touchIn = (touches, id) => Array.from(touches || []).find((t) => t.identifier === id);

/** Where the pointer of a press whose own touch is numbered `touchId` was for `e`: see dragPointer. */
function pointIn(e, touchId) {
    if (!e.changedTouches) return e.touches ? e.touches[0] : e;
    return touchId === null ? e.changedTouches[0] : (touchIn(e.changedTouches, touchId) || null);
}

/** Whether `e` is the press's: `press` its pointerdown and whether a touch pressed it, its own touch numbered `touchId`. */
function ownsEvent(e, press, touchId) {
    if (e.type.startsWith('pointer')) return !press.pointer || e.pointerId === press.pointer.pointerId;
    if (e.type.startsWith('touch')) return ownsTouchEvent(e, touchId);
    if (e.type.startsWith('mouse')) return ownsMouseEvent(press, touchId);
    return true;
}

/** A mouse event is never a numbered touch's press's, else the press's while its pointer is the primary one. */
function ownsMouseEvent(press, touchId) {
    if (press.byTouch && touchId !== null) return false;
    return !press.pointer || press.pointer.isPrimary !== false;
}

/** A touch event is the drag's when its own touch is not known, lifted now, or no longer on the glass. */
function ownsTouchEvent(e, touchId) {
    if (touchId === null || touchIn(e.changedTouches, touchId)) return true;
    return !touchIn(e.touches, touchId);
}

/**
 * Controls whose press is a tap whatever their first action says: a camera
 * preset's editor offers actions and no mode. core/press_rule.py
 * `TAP_ONLY_TYPES` is the server's copy.
 */
const TAP_ONLY_TYPES = new Set(['camera_preset']);

/**
 * What a control's press binding asks for. The binding is a list of actions,
 * and its mode and the mode's settings come from the first; a press that is
 * one action rather than a list is read the same way. A blank hold or repeat
 * timing is the project schema's (modules/project_values.js `pressTiming`),
 * which the Builder's fields show.
 *
 * `toggleLook` is the binding a toggle's own indication draws from, with
 * where its two words are authored (`_labelBase`).
 */
export function pressOf(element) {
    const { pressBinding, isList } = firstAction(element);
    return {
        mode: TAP_ONLY_TYPES.has(element.type) ? 'tap' : modeOf(pressBinding),
        repeatMs: pressTiming(pressBinding.hold_repeat_ms, 'hold_repeat_ms'),
        thresholdMs: pressTiming(pressBinding.hold_threshold_ms, 'hold_threshold_ms'),
        // Read again at each press: the toggle compares what it says then.
        binding: pressBinding,
        toggleLook: toggleLookOf(pressBinding, isList),
    };
}

/** The first action of a press binding (`{}` when there is none), and whether the binding is a list. */
function firstAction(element) {
    const pressActions = element.bindings?.do?.press || [];
    const isList = Array.isArray(pressActions);
    return { pressBinding: (isList ? pressActions[0] : pressActions) || {}, isList };
}

/** A press's mode: its own, else a tap; a toggle with nothing to compare is a tap. */
function modeOf(pressBinding) {
    const mode = pressBinding.mode || 'tap';
    return (mode === 'toggle' && !pressBinding.toggle_key) ? 'tap' : mode;
}

/** The binding a toggle's own indication draws from. */
function toggleLookOf(pressBinding, isList) {
    return {
        key: pressBinding.toggle_key,
        value: pressBinding.toggle_value,
        on_label: pressBinding.on_label,
        off_label: pressBinding.off_label,
        _labelBase: isList ? ['bindings', 'do', 'press', 0] : ['bindings', 'do', 'press'],
    };
}

/**
 * Make `el` press the way `press` says, as the control `element` (its id is
 * read at each send). `host` lends the panel's send, its state, whether a
 * key's reading can be believed for this control (`readingOffline`), and its
 * hold timers.
 */
export function attachPress(el, element, press, host) {
    let pressTime = 0;
    // The press being held, while one is: the finger or the mouse it follows
    // (dragPointer) and what takes its ends off the window again.
    let held = null;
    const letGo = () => {
        held.stopEnds();
        held.pointer.stop();
        held = null;
    };

    const onRelease = (e) => {
        // The button's own release and the window's both come here; only the
        // first one that is the press's own does anything.
        if (!held || !held.pointer.owns(e)) return;
        letGo();
        cancelIfAllowed(e);
        el.classList.remove('pressing');
        sendAtRelease(press, element, Date.now() - pressTime, host);
    };
    const onPress = (e) => {
        e.preventDefault();
        // A second finger on a held button is not its press. A press the held
        // one owns is its own finger or the mouse back down after a release
        // the browser never delivered: it presses again.
        if (held && !held.pointer.owns(e)) return;
        if (held) letGo();
        el.classList.add('pressing');
        pressTime = Date.now();
        held = { pointer: dragPointer(e, el), stopEnds: endAtTheWindow(onRelease) };
        sendAtPress(press, element, host);
    };

    el.addEventListener('mousedown', onPress);
    el.addEventListener('mouseup', onRelease);
    el.addEventListener('mouseleave', () => {
        // A hold ends when the pointer leaves; the press itself is ended by
        // the window's release.
        el.classList.remove('pressing');
        host.endHold(element.id);
    });
    el.style.touchAction = 'none';
    el.addEventListener('touchstart', onPress);
    el.addEventListener('touchend', onRelease);
    el.addEventListener('touchcancel', onRelease);
}

/** A release the browser lets the panel cancel is cancelled; a blur, or a
 *  touch the browser already scrolled with, is not. */
function cancelIfAllowed(e) {
    if (!e || !e.cancelable) return;
    if (e.preventDefault) e.preventDefault();
}

/**
 * The window's release, cancel and blur end the press wherever the browser
 * delivered them: each goes to `onRelease`, which lets go at the press's own,
 * and the function returned takes all four away again. A hold-repeat that
 * outlived the finger would send its press forever.
 */
function endAtTheWindow(onRelease) {
    window.addEventListener('mouseup', onRelease);
    window.addEventListener('touchend', onRelease, { passive: true });
    window.addEventListener('touchcancel', onRelease, { passive: true });
    window.addEventListener('blur', onRelease);
    return () => {
        window.removeEventListener('mouseup', onRelease);
        window.removeEventListener('touchend', onRelease);
        window.removeEventListener('touchcancel', onRelease);
        window.removeEventListener('blur', onRelease);
    };
}

/** The frame a press of `element` sends. */
const frame = (type, element) => ({ type, element_id: element.id });

/**
 * The frame a press sends at once, reading state through `read`: `ui.press`
 * for a tap and a hold-repeat, null for a tap-or-hold (decided at the
 * release) or a mode nobody knows, and for a toggle `ui.toggle_off` while it
 * reads as on the way its light does (`toggleLit`), else `ui.press`.
 * `offline(key)` says the key's reading cannot be believed (its device is
 * away), so a toggle drawn off presses on whatever its device said last.
 */
export function frameAtPress(press, read, offline = () => false) {
    if (press.mode === 'tap' || press.mode === 'hold_repeat') return 'ui.press';
    if (press.mode !== 'toggle') return null;
    const { toggle_key: key, toggle_value: value } = press.binding;
    return toggleLit({ value }, read(key), offline(key)) ? 'ui.toggle_off' : 'ui.press';
}

/** What the press sends, and a hold-repeat's timer started after it. */
function sendAtPress(press, element, host) {
    const type = frameAtPress(press, host.read, (key) => host.readingOffline(element, key));
    if (type) host.send(frame(type, element));
    if (press.mode === 'hold_repeat') {
        host.repeat(element.id, press.repeatMs, () => host.send(frame('ui.press', element)));
    }
}

/**
 * What the release sends after `heldMs`: the hold ended or decided, then the
 * release. With `frameAtPress`, every frame a press sends, which the server's
 * `panel_sends` (core/press_rule.py) is held to by tests/test_press_parity.py.
 */
export function sendAtRelease(press, element, heldMs, host) {
    if (press.mode === 'hold_repeat') {
        host.endHold(element.id);
    } else if (press.mode === 'tap_hold') {
        host.send(frame(heldMs >= press.thresholdMs ? 'ui.hold' : 'ui.press', element));
    }
    host.send(frame('ui.release', element));
}

/** The modes `frameAtPress` and `sendAtRelease` send a press in. */
const PRESS_MODES = new Set(['tap', 'hold_repeat', 'toggle', 'tap_hold']);

/** The interactions a press sends in one mode only, each with its mode. */
const MODE_ONLY_INTERACTIONS = new Map([['toggle_off', 'toggle'], ['hold', 'tap_hold']]);

/**
 * Whether this panel ever sends `interaction` for `element`, by its press
 * mode, as `frameAtPress` and `sendAtRelease` send: a press in a mode they
 * know, a toggle's Off only from a toggle with a value to be lit by, a hold
 * only from a tap-and-hold, every other interaction always. The macro runs'
 * claims and busy mark ask it (macro_runs.js). The server's copy is
 * `panel_sends` (core/press_rule.py); tests/test_press_parity.py holds both
 * to the frames.
 */
export function panelSends(element, interaction) {
    const press = pressOf(element);
    if (interaction === 'press') return PRESS_MODES.has(press.mode);
    const only = MODE_ONLY_INTERACTIONS.get(interaction);
    if (only === undefined) return true;
    return press.mode === only && (only !== 'toggle' || press.binding.toggle_value != null);
}
