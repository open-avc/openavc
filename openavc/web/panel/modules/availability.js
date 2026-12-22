/**
 * Whether what a control shows can be believed, and whether pressing it can
 * land: the device a state key reports from, the devices a binding reads, the
 * unreachable and asleep rule, the two marks that say so on a control, and
 * which bindings a change of state reaches.
 *
 * The fact is `device.<id>.presence`, the one word the server publishes for
 * what a device's state adds up to (core/device_presence.py holds the words
 * and their order; the device manager writes it in the same batch as every
 * part it is made of, `connected` and `asleep` among them). `online` is up,
 * `asleep` keeps a wake control's reading, and every other word is away.
 * `deviceOffline`, `deviceAsleep` and `devicesFlipped` read that one key and
 * no part of it: what each word means is decided on the server, and the
 * panel only draws it. tests/test_panel_presence_mirror.py holds the two
 * words to the server's and fails a panel module that reads a part again.
 *
 * A wake press (`wake_devices`: a command that works with the device off the
 * network, such as a Wake-on-LAN Power On) goes out under every word but
 * those where no command goes out at all (`TAKES_NO_COMMAND`: a device
 * turned off, waiting for its driver, or paused). A device asleep or restarting when it was paused keeps that word,
 * so there the panel leaves the wake press unmarked and the server's refusal
 * says the device is paused.
 *
 * A press to a device whose connection is held open until it answers (one
 * gone quiet in standby whose port still opens) goes out while the hold
 * lasts, and the word stays `offline` for the whole spell: the hold opens
 * and closes on a cycle, and a mark following it would flicker. So such a
 * press is marked like any other press to an offline device.
 *
 * The two marks, and why they are not the same mark:
 *
 * - A `show` binding on an unreachable device means "this number is not
 *   worth believing": the value is masked and the element is drained of
 *   colour (`device-offline`), because a confident-looking reading is the lie.
 *   A reading is spoiled by ONE bad source, so it marks on any.
 * - A `do` action on an unreachable device means "pressing this will be
 *   refused": the label, the colour and the artwork are all still correct,
 *   and only the availability is not. It gets the same dashed edge
 *   (`action-offline`) and keeps everything else, which is what stops a page
 *   going grey because one device is rebooting. An action still does
 *   something as long as one target is there -- a System On macro touching
 *   eight devices is not unavailable because a display is off -- so it marks
 *   only when NOTHING it can reach is up.
 *
 * Both marks stay on the control when the project, or the control, has turned
 * the panel's own look for a device that is away off (`automatic.js`): the
 * stylesheet then draws nothing for them, and a reading is drawn as it last
 * was (`readingOffline` is false). `data-presence` beside them is the device's
 * word, so a stylesheet can tell asleep from offline.
 *
 * NEVER in the design canvas. Everything here is a RUNTIME condition, not a
 * property of the page being drawn, and the canvas is fed the IDE's live
 * state -- so on a bench where the gear is not plugged in yet, every bound
 * control would draw dimmed and dashed and the author could not see the
 * colours, the handle or the artwork they are placing. The Preview button is
 * the honest answer for "what does the room see": it runs the same renderer
 * over a real WebSocket.
 *
 * `action_devices` and `wake_devices` are resolved on the server
 * (`ui/action_devices.py`); following a macro into a group is not something
 * the renderer can do. Preview draws the Builder's copy of the page, which
 * never carries them, so there they come from the server's own definition,
 * matched by element id (`takeServed`): they follow an edit once the Builder
 * saves it.
 *
 * The panel lends what it holds (`host`), each read at call time: its state
 * object is replaced wholesale by a snapshot, and its element map by a redraw.
 *
 * `readingOffline` and `deviceIdForKey` are copied on the server
 * (ui/reading_offline.py), for its account of what a toggle's press sends
 * (core/press_rule.py `resolve_press`): a toggle presses the way its light is
 * drawn. tests/test_press_parity.py holds the two to one corpus.
 */

// The `device.<id>.*` properties the PLATFORM maintains rather than the device
// reports (DEVICE_PLATFORM_PROPS), and a child entity's reserved props under
// `device.<id>.<type>.<local>.<prop>` (CHILD_PLATFORM_PROPS). They describe the
// device -- whether it is reachable, what it is called, whether it is enabled,
// its web page -- so they stay true while it is unreachable and must keep
// rendering. `connected` above all: an LED bound to it IS the offline report,
// and blanking that would hide the one honest thing on the page. A child's
// four tell the truth while the parent is away exactly as the device's own
// pair does, so a panel bound to a child's fault draws it at the moment the
// child has something to say. Everything else under `device.` came from the
// far end of a wire that is no longer there. Both sets are the server's lists
// (core/device_info.PLATFORM_DEVICE_KEYS, drivers/spec.CHILD_RESERVED_PROPS),
// generated into device_keys.gen.js and held there by
// tests/test_panel_platform_keys_mirror.py.
import { chosen } from './automatic.js';
import { CHILD_PLATFORM_PROPS, DEVICE_PLATFORM_PROPS } from './device_keys.gen.js';

// The word for a device that is up: its readings count and its press
// lands, the server's one word that takes commands (TAKES_COMMANDS).
const ONLINE = 'online';
// The word for a device put to sleep on purpose, whose wake control keeps
// its reading.
const ASLEEP = 'asleep';
// The words under which no press lands, one that works with the device off
// the network included (the server's TAKES_NO_COMMAND): turned off in the
// project, waiting for its driver, or paused for Live Test or a Device Audit.
const TAKES_NO_COMMAND = new Set(['disabled', 'waiting_for_driver', 'paused']);

/**
 * The device a state key reports FROM, or null when it names none.
 *
 * `device.<id>.<prop>` is the whole rule, and a child key carries the same
 * second segment (`device.<id>.<type>.<local>.<prop>`), so one split covers
 * both. A key naming one of the platform-maintained props is deliberately
 * not attributed to the device: those keep telling the truth when it is
 * gone, and a panel bound to them is reporting the fault, not hiding it.
 */
export function deviceIdForKey(key) {
    if (typeof key !== 'string' || !key.startsWith('device.')) return null;
    const parts = key.split('.');
    if (parts.length < 3 || namesPlatformProp(parts)) return null;
    return parts[1] || null;
}

/** Whether a split `device.` key names one of the platform's own props, a device's or a child's. */
function namesPlatformProp(parts) {
    if (parts.length === 3) return DEVICE_PLATFORM_PROPS.has(parts[2]);
    // `device.<id>.<type>.<local>.<prop>` — the child's own reserved props
    // are the platform's account of the child, not a reading from the far
    // end of the wire, so they are exempt for the same reason.
    if (parts.length === 5) return CHILD_PLATFORM_PROPS.has(parts[4]);
    return false;
}

/**
 * The four fields a binding names state by, read here for its devices and in
 * `changeReaches` for a change: a whole key, a visible_when's keys, a matrix's
 * concrete keys, a list's pattern. A new one is added in both.
 */
function keysNamed(binding) {
    const keys = [];
    if (binding.key) keys.push(binding.key);
    if (Array.isArray(binding._keys)) keys.push(...binding._keys);
    if (Array.isArray(binding._patterns)) keys.push(...binding._patterns);
    if (binding.key_pattern) keys.push(binding.key_pattern);
    return keys;
}

/** Every device a binding reads from, or null. Cached on the binding: bindings are rebuilt with the page. */
export function bindingDeviceIds(b) {
    if (b._deviceIds !== undefined) return b._deviceIds;
    const ids = new Set(keysNamed(b.binding || {}).map(deviceIdForKey).filter(Boolean));
    b._deviceIds = ids.size ? [...ids] : null;
    return b._deviceIds;
}

/**
 * The devices whose presence word a change of state moved, or null for none:
 * a device's own `presence` (three segments, not a child's). The server
 * writes it with every part it is made of, so a drop, a sleep, a pause or a
 * wake all reach here through it.
 */
export function devicesFlipped(changedKeys) {
    let flipped = null;
    for (const k of changedKeys || []) {
        const id = reachabilityOf(k);
        if (id !== null) (flipped || (flipped = new Set())).add(id);
    }
    return flipped;
}

/** The device whose presence word a changed key holds (`device.<id>.presence`), or null. */
function reachabilityOf(key) {
    if (typeof key !== 'string') return null;
    const id = key.split('.')[1];
    return id && key === `device.${id}.presence` ? id : null;
}

/**
 * Whether a change of state reaches a binding: a device it reads from came
 * or went (`flipped`, from devicesFlipped), so the value is the same and what
 * it is worth has changed; or one of the keys it reads moved.
 */
export function changeReaches(b, changedKeys, flipped) {
    const ids = flipped && bindingDeviceIds(b);
    if (ids && ids.some((id) => flipped.has(id))) return true;
    // Each kind of field the binding carries has to be hit; one naming no key
    // at all is drawn anyway.
    return wholeKeysHit(b.binding, changedKeys) && patternsHit(b.binding, changedKeys);
}

/** A key read whole moved: any of a visible_when's keys (which stand in for a key), else its key. */
function wholeKeysHit(binding, changedKeys) {
    const keys = binding?._keys;
    if (keys) return keys.some((k) => changedKeys.includes(k));
    const key = binding?.key;
    return !key || changedKeys.includes(key);
}

/**
 * A key under a pattern moved: a matrix's concrete keys, else a list's
 * pattern, each matched on its prefix before the first `*` (a concrete key is
 * its own prefix).
 */
function patternsHit(binding, changedKeys) {
    const patterns = binding?._patterns;
    if (patterns) return patterns.some((p) => prefixHit(p, changedKeys));
    const pattern = binding?.key_pattern;
    return !pattern || prefixHit(pattern, changedKeys);
}

function prefixHit(pattern, changedKeys) {
    const prefix = pattern.replace(/\*.*$/, '');
    return changedKeys.some((k) => k.startsWith(prefix));
}

/** Every page element of a resolved definition, then its master elements. */
function definitionElements(ui) {
    const pages = Array.isArray(ui?.pages) ? ui.pages : [];
    const masters = Array.isArray(ui?.master_elements) ? ui.master_elements : [];
    return pages.flatMap(p => (Array.isArray(p?.elements) ? p.elements : [])).concat(masters);
}

/** Element id -> the devices its press reaches (`key`), from a resolved definition. */
function devicesById(ui, key) {
    const byId = new Map();
    for (const element of definitionElements(ui)) {
        if (element?.id && Array.isArray(element[key])) byId.set(element.id, element[key]);
    }
    return byId;
}

/**
 * The room as the panel's controls draw it (held as `app.availability`).
 *
 * `host`: `state()`, `settings()`, `editMode()`, `controls()` (every control on screen as
 * `[element id, control]`, each copy of one drawn twice) and
 * `controlOf(binding)` (the copy of its control a binding draws), each read at
 * call time.
 */
export class Availability {
    constructor(host) {
        this._host = host;
        // Preview only: element_id -> the devices its press reaches, from the
        // server's ui.definition (the Builder's copy never carries them).
        this.servedActionDevices = null;
        // Preview only: element_id -> the devices its press reaches through a
        // command that works while they are offline (`wake_devices`).
        this.servedWakeDevices = null;
    }

    /** Preview's copy of what each press reaches, from the server's definition. */
    takeServed(ui) {
        this.servedActionDevices = devicesById(ui, 'action_devices');
        this.servedWakeDevices = devicesById(ui, 'wake_devices');
    }

    /**
     * The device's presence word, or null while nobody has said: no word
     * published yet (a panel drawn before its first snapshot), which must
     * render normally rather than as a page full of dead controls.
     */
    _presence(deviceId) {
        const word = this._host.state()[`device.${deviceId}.presence`];
        return typeof word === 'string' ? word : null;
    }

    /** Whether a device is known to be away right now: any word but `online`. */
    deviceOffline(deviceId) {
        if (this._host.editMode()) return false;
        const word = this._presence(deviceId);
        return word !== null && word !== ONLINE;
    }

    /** True while the device is asleep on purpose (never in the design canvas). */
    deviceAsleep(deviceId) {
        if (this._host.editMode()) return false;
        return this._presence(deviceId) === ASLEEP;
    }

    /** True when a key's device is known to be unreachable right now. */
    keyOffline(key) {
        const id = deviceIdForKey(key);
        return id ? this.deviceOffline(id) : false;
    }

    /** The devices an element's press reaches through a command that works offline. */
    wakeDevices(elementDef) {
        const list = this.servedWakeDevices
            ? this.servedWakeDevices.get(elementDef?.id)
            : elementDef?.wake_devices;
        return Array.isArray(list) ? list : [];
    }

    /**
     * Whether this binding's reading is drawn as one that cannot be believed:
     * its device is away (`awayDevice`), and the control draws that.
     */
    readingOffline(b) {
        return this.awayDevice(b) !== null && this._drawsAway(b.elementDef);
    }

    /** Whether a control draws its device being away, or keeps what it last showed. */
    _drawsAway(elementDef) {
        return chosen(this._host.settings(), elementDef, 'device_away') !== false;
    }

    /**
     * The device that spoils this binding's reading, or null.
     *
     * One exception: a device put to sleep on purpose (its word `asleep`)
     * keeps the readings of a control whose press wakes it. That press goes
     * out with the device off the network (`wake_devices`, resolved on the
     * server from the drivers' `available_offline`), and its feedback is the
     * true "off", so the Power On button stays live while every other control
     * bound to the device greys out.
     */
    awayDevice(b) {
        const ids = bindingDeviceIds(b);
        if (!ids) return null;
        const wakes = this.wakeDevices(b.elementDef);
        return ids.find(id => this.deviceOffline(id) && !(wakes.includes(id) && this.deviceAsleep(id))) ?? null;
    }

    /**
     * Mark the element a binding draws into as unavailable, or clear it, and
     * as having no value, or clear that; answers whether the reading is to be
     * drawn as one that cannot be believed. Asked before a renderer looks at
     * what it last drew: a control that keeps its value still takes the mark.
     *
     * Tallied per element rather than toggled, because one element can carry
     * several bindings (a select's value and its look) which may name
     * different devices -- the control is unavailable while ANY of them is.
     */
    markReading(b) {
        const away = this.awayDevice(b);
        const host = this._host.controlOf(b)?.el || b.element;
        if (host?.classList) {
            this._markAway(b, host, away);
            this._markNoValue(b, host);
        }
        return away !== null && this._drawsAway(b.elementDef);
    }

    /** Mark a control one of whose readings comes from a device that is away. */
    _markAway(b, host, away) {
        const tally = host._offlineBindings || (host._offlineBindings = new Map());
        if (away !== null) tally.set(b, away); else tally.delete(b);
        // Not a Container: the mark's look reaches every control inside it.
        host.classList.toggle('device-offline', tally.size > 0 && b.elementDef?.type !== 'group');
        this._sayPresence(host);
    }

    /** Whether a control stands "--" in for a value nobody has reported. */
    standsInForNoValue(elementId) {
        const control = this._host.controls().find(([id]) => id === elementId)?.[1];
        return chosen(this._host.settings(), control?.elementDef, 'no_value') !== false;
    }

    /** Mark a control one of whose keys holds nothing yet. */
    _markNoValue(b, host) {
        const key = b.binding?.key;
        if (!key || this._host.editMode()) return;
        const value = this._host.state()[key];
        const tally = host._noValueBindings || (host._noValueBindings = new Set());
        if (value === undefined || value === null) tally.add(b); else tally.delete(b);
        host.classList.toggle('no-value', tally.size > 0);
    }

    /** The word of the device a control's marks are about, beside them (`data-presence`). */
    _sayPresence(host) {
        const [reading] = host._offlineBindings ? host._offlineBindings.values() : [];
        const word = this._presence(reading ?? host._strandedDevice ?? '');
        if (word) host.setAttribute('data-presence', word);
        else host.removeAttribute('data-presence');
    }

    /**
     * Mark controls whose ACTIONS cannot land. Not a binding: an action-only
     * button has none, which is exactly why it used to carry no mark at all.
     */
    markActions() {
        for (const [id, entry] of this._host.controls()) {
            const el = entry?.el;
            if (el && el.classList) {
                this._markAction(el, this._actionDevices(id, entry), this.wakeDevices(entry?.elementDef));
            }
        }
    }

    /** Whether a wake press to this device is refused: its word takes no command at all. */
    _wakeRefused(deviceId) {
        if (this._host.editMode()) return false;
        return TAKES_NO_COMMAND.has(this._presence(deviceId));
    }

    /** The devices a control's press reaches: Preview's served copy, else its own definition's. */
    _actionDevices(id, entry) {
        return this.servedActionDevices
            ? this.servedActionDevices.get(id)
            : entry?.elementDef?.action_devices;
    }

    _markAction(el, devices, wakes = []) {
        const commanded = Array.isArray(devices) ? devices : [];
        if (!commanded.length && !wakes.length) {
            // Preview re-reads this without a re-render when the server's
            // definition moves, so a control that now reaches nothing has
            // to lose a mark it was drawn with.
            el.classList.remove('action-offline');
            this._strand(el, null);
            return;
        }
        const stranded = commanded.every(id => this.deviceOffline(id))
            && wakes.every(id => this._wakeRefused(id));
        // Never both: an element already carrying the reading mark has
        // been drained, and adding a second dashed edge over it would draw
        // the border twice.
        el.classList.toggle(
            'action-offline',
            stranded && !el.classList.contains('device-offline'),
        );
        this._strand(el, stranded ? (commanded[0] ?? wakes[0]) : null);
    }

    /** Remember the device a control's press cannot reach, and say its word. */
    _strand(el, deviceId) {
        el._strandedDevice = deviceId;
        this._sayPresence(el);
    }

    /**
     * The reading mark, one destination at a time. A matrix is the one
     * control that can be half true, so it is marked per row rather than per
     * element: every node of a destination's row takes the mark. Answers which
     * destinations are drawn as unreported.
     */
    markMatrixRows(matrix, elementDef) {
        const away = matrix.offlineDestinations();
        for (const [index, nodes] of matrix.destinationRows()) {
            for (const node of nodes) node.classList.toggle('device-offline', !!away[index]);
        }
        return this._drawsAway(elementDef) ? away : away.map(() => false);
    }
}
