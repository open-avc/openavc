/**
 * THE rule for what the panel does on its own, and the marks that let a
 * project do it another way.
 *
 * Each automatic behavior is a project setting (`ui.settings.auto_*`, and
 * `show_error_messages`), and a control can differ (`element.automatic`): its
 * own choice where it has made one, else the project's. The server's copy, for
 * what a press would send without a panel, is ui/automatic.py;
 * tests/test_panel_automatic_mirror.py runs both over one corpus.
 *
 * Turning a behavior off takes away what the panel draws or does, never the
 * mark that says it is happening. The marks are what a project's stylesheet
 * draws its own version from, so their names are a promise
 * (docs/panel-automatic-behavior.md, held by the same test):
 *
 *   on a control   .device-offline  .action-offline  data-presence
 *                  .no-value  .macro-busy  data-macro-busy  data-macro-step
 *                  --macro-progress  .command-refused  .content-missing
 *   on the body    .panel-offline  .panel-simulated
 *
 * What is off is written on the node itself (`data-auto-off`), and the panel's
 * own rules in the stylesheets skip a node that lists theirs.
 */

import { chosenWord, panelSetting } from './project_values.js';

/** The behaviors a control can choose for itself, and the setting each follows. */
const FOLLOWS = {
    device_away: 'auto_device_away',
    no_value: 'auto_no_value',
    macro_running: 'auto_macro_running',
    command_refused: 'auto_command_refused',
    error_messages: 'show_error_messages',
    touch_effects: 'auto_touch_effects',
    notes: 'auto_notes',
};

/** The behaviors of the whole panel, and the words the body lists them by. */
const WHOLE_PANEL = {
    auto_offline_cover: 'offline-cover',
    auto_connection_tag: 'connection-tag',
    auto_simulated_tag: 'simulated-tag',
    auto_notes: 'notes',
};

const REFUSED_MARK_MS = 1500;

/** What a control does for `behavior`: its own choice, else the project's, else the default. */
export function chosen(settings, elementDef, behavior) {
    const own = elementDef?.automatic?.[behavior];
    const picked = own ?? panelSetting(settings, FOLLOWS[behavior]);
    return behavior === 'macro_running' ? chosenWord('UISettings', 'auto_macro_running', picked) : picked;
}

/** Whether a behavior of the whole panel is on. */
export function panelDoes(settings, setting) {
    return panelSetting(settings, setting) !== false;
}

/**
 * Write what is off for a control on its node, and the look of a running macro
 * when it is not the pulse; a control that changes nothing is written nothing.
 * On the design canvas its notes stay: there they tell the author what is
 * missing.
 */
export function markControl(el, elementDef, settings, designing) {
    const off = Object.keys(FOLLOWS).filter((behavior) => {
        if (designing && behavior === 'notes') return false;
        const pick = chosen(settings, elementDef, behavior);
        return pick === false || pick === 'off';
    });
    writeOff(el, off.map((behavior) => behavior.replace(/_/g, '-')));
    const look = chosen(settings, elementDef, 'macro_running');
    if (look !== 'pulse') el.setAttribute('data-macro-look', look);
}

/** What a control opens outside its own node (a matrix's source chooser) has the same off as it does. */
export function sameOff(node, control) {
    writeOff(node, (control.getAttribute('data-auto-off') || '').split(' ').filter(Boolean));
}

/** Write what is off for the whole panel on the body. */
export function markPanel(settings, designing) {
    const off = Object.keys(WHOLE_PANEL).filter((setting) => !panelDoes(settings, setting));
    writeOff(document.body, designing ? [] : off.map((setting) => WHOLE_PANEL[setting]));
}

function writeOff(node, words) {
    if (words.length) node.setAttribute('data-auto-off', words.join(' '));
    else node.removeAttribute('data-auto-off');
}

/** Mark a control whose command did not go through, for a moment; again from the start when it happens again. */
export function markRefused(el) {
    clearTimeout(el._refusedTimer);
    el.classList.remove('command-refused');
    void el.offsetWidth; // so an animation on the mark starts over
    el.classList.add('command-refused');
    el._refusedTimer = setTimeout(() => el.classList.remove('command-refused'), REFUSED_MARK_MS);
}
