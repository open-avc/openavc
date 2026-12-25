/**
 * THE table of what the panel does on its own, as the Programmer offers it:
 * Panel Settings > Automatic behavior, a control's Style > Automatic behavior,
 * and the stylesheet's "Show as". Each row is a project setting, what a control
 * calls the same choice where it can differ, what people see, what is left when
 * it is off, and what a project has to do its own way: the names its stylesheet
 * uses, the keys a control or a script reads, the event, and a ready-made
 * example (`starters/`, the same text docs/panel-automatic-behavior.md shows).
 *
 * The rule for which choice applies is the panel's (modules/automatic.js).
 * tests/test_panel_automatic_mirror.py holds the settings here to the project
 * schema's, the names to the ones the panel writes, and the examples to the docs.
 */
import { PROJECT_VALUES } from "../../../api/projectValues.gen";
import type { ElementAutomatic, MacroRunningLook, UISettings } from "../../../api/types";
import { BINDING_CAPABILITIES } from "../bindingCapabilities";
import { stylesheetClassNames } from "../customCssHelpers";
import commandRefusedCss from "./starters/command_refused.css?raw";
import deviceAwayCss from "./starters/device_away.css?raw";
import failureMessagePy from "./starters/failure_message.py?raw";
import macroRunningCss from "./starters/macro_running.css?raw";
import noValueCss from "./starters/no_value.css?raw";
import notesCss from "./starters/notes.css?raw";
import offlineCoverCss from "./starters/offline_cover.css?raw";
import touchEffectsCss from "./starters/touch_effects.css?raw";

/** A case the try-out panel shows (web/panel/modules/tryout.js). */
export type ShowAs =
  | "normal" | "device_away" | "no_value" | "macro_running" | "command_refused" | "error_messages"
  | "offline_cover" | "connection_tag" | "simulated_tag" | "touch_effects" | "notes";

export type BehaviorSetting =
  | "auto_device_away" | "auto_no_value" | "auto_macro_running" | "auto_command_refused" | "show_error_messages"
  | "auto_offline_cover" | "auto_connection_tag" | "auto_simulated_tag" | "auto_touch_effects" | "auto_notes";

/** Something a project does its own version with, and what it says. */
export interface Named {
  name: string;
  means: string;
}

export interface Behavior {
  setting: BehaviorSetting;
  /** What a control calls it, for one a control can choose for itself. */
  control?: keyof ElementAutomatic;
  label: string;
  /** What people see while it is on. */
  sees: string;
  /** What is left while it is off. */
  off: string;
  /** Something worth knowing before writing its style. */
  tip?: string;
  showAs: ShowAs;
  /** Its section in docs/panel-automatic-behavior.md. */
  anchor: string;
  /** Names the project stylesheet can use. */
  styles?: readonly Named[];
  /** State keys a control, a macro or a script can use. */
  keys?: readonly Named[];
  event?: Named;
  /** An example for the project stylesheet. */
  css?: string;
  /** An example script, and the variable it fills. */
  script?: { id: string; description: string; source: string; variable: { id: string; label: string } };
  /** Which control types it can happen to. */
  fits: (type: string) => boolean;
}

const capability = (type: string) => BINDING_CAPABILITIES[type];
const isOneOf = (...types: string[]) => (type: string) => types.includes(type);
/** A control that sends something when it is used. */
const sends = (type: string) => Boolean(capability(type)?.buttonStyle || capability(type)?.does);
const wholePanel = () => false;

export const BEHAVIORS: readonly Behavior[] = [
  {
    setting: "auto_device_away",
    control: "device_away",
    label: "Device away",
    sees: "A control greys out with a dashed edge and its value shows -- while its device cannot be reached.",
    off: "Controls keep their last value and your colors. Presses are still sent.",
    tip: "For one device's words, give its controls a class under Style > Custom Classes, such as projector, and write .projector.device-offline::after.",
    showAs: "device_away",
    anchor: "device-away",
    styles: [
      { name: ".device-offline", means: "It shows a value from a device that is away" },
      { name: ".action-offline", means: "It sends commands to a device that is away" },
      { name: "[data-presence]", means: "Which: offline, asleep, restarting" },
    ],
    keys: [
      { name: "device.<id>.presence", means: "online, offline, asleep, restarting" },
      { name: "device.<id>.offline_detail", means: "The reason, in a sentence" },
      { name: "device.<id>.restart_seconds", means: "While it restarts, the most seconds left" },
    ],
    css: deviceAwayCss,
    fits: (type) => Boolean(capability(type)),
  },
  {
    setting: "auto_no_value",
    control: "no_value",
    label: "No value yet",
    sees: "A value shows -- until the device reports one.",
    off: "The value is blank, a fader or slider rests at its lowest point, and a color picker shows no color.",
    showAs: "no_value",
    anchor: "no-value-yet",
    styles: [{ name: ".no-value", means: "Nothing has been reported for what it shows" }],
    css: noValueCss,
    fits: isOneOf("label", "gauge", "level_meter", "slider", "fader", "color_picker"),
  },
  {
    setting: "auto_macro_running",
    control: "macro_running",
    label: "While a macro runs",
    sees: "The button that started it shows it is running and takes no press until it ends.",
    off: "The button looks the same while its macro runs, and a second press starts the macro again. To ignore that press, set the macro's Overlap to Skip.",
    showAs: "macro_running",
    anchor: "while-a-macro-runs",
    styles: [
      { name: ".macro-busy", means: "A macro its press runs is running" },
      { name: "--macro-progress", means: "How far it is, from 0 to 1" },
      { name: "[data-macro-step]", means: "The words for the step it is on" },
    ],
    keys: [
      { name: "system.macro.<id>.running", means: "true while it runs" },
      { name: "system.macro.<id>.progress", means: "0 to 100, for a gauge or a level meter" },
      { name: "system.macro.<id>.step", means: "The words for the step, for a label" },
    ],
    css: macroRunningCss,
    fits: (type) => Boolean(capability(type)?.buttonStyle) || type === "camera_preset",
  },
  {
    setting: "auto_command_refused",
    control: "command_refused",
    label: "Command refused",
    sees: "The control goes back to the value the system knows when its command does not work.",
    off: "The control stays where the person left it until the device reports a value.",
    showAs: "command_refused",
    anchor: "command-refused",
    styles: [{ name: ".command-refused", means: "Its command did not work. It stays for a second and a half" }],
    css: commandRefusedCss,
    fits: sends,
  },
  {
    setting: "show_error_messages",
    control: "error_messages",
    label: "Show a message when a control fails",
    sees: "A band across the panel names the device and what went wrong, for about five seconds.",
    off: "Nothing is said on the panel. The event is still sent.",
    showAs: "error_messages",
    anchor: "show-a-message-when-a-control-fails",
    event: { name: "ui.failed.*", means: "A step reads what it carries: $trigger.message, $trigger.device and $trigger.element_id" },
    tip: "If the macro clears the words after a delay, set its trigger's Overlap, under Advanced, to Allow concurrent and give the macro a cancel group. Each failure is then shown for the full time.",
    script: {
      id: "failure_message",
      description: "Put why a control did not work in var.failure_message",
      source: failureMessagePy,
      variable: { id: "failure_message", label: "Failure message" },
    },
    fits: (type) => sends(type) || type === "custom" || type === "plugin",
  },
  {
    setting: "auto_offline_cover",
    label: "Connection lost",
    sees: "A cover goes over the page when the panel loses OpenAVC, and the page takes no touches.",
    off: "The page stays as it was and still takes touches. Nothing is sent until the connection is back. The word in the corner is a switch of its own, Connected tag.",
    showAs: "offline_cover",
    anchor: "connection-lost",
    styles: [{ name: ".panel-offline", means: "On the page: the connection is lost" }],
    keys: [{ name: "system.panel_connected", means: "false on a panel that has lost its connection" }],
    css: offlineCoverCss,
    fits: wholePanel,
  },
  {
    setting: "auto_connection_tag",
    label: "Connected tag",
    sees: "The word Connected or Disconnected shows in the corner.",
    off: "No word in the corner.",
    showAs: "connection_tag",
    anchor: "connected-and-simulated-tags",
    keys: [{ name: "system.panel_connected", means: "true while the panel is connected" }],
    fits: wholePanel,
  },
  {
    setting: "auto_simulated_tag",
    label: "Simulated tag",
    sees: "The word Simulated shows in the corner while devices are simulated.",
    off: "No word in the corner.",
    showAs: "simulated_tag",
    anchor: "connected-and-simulated-tags",
    styles: [{ name: ".panel-simulated", means: "On the page: devices are simulated" }],
    keys: [{ name: "system.simulation_active", means: "true while devices are simulated" }],
    fits: wholePanel,
  },
  {
    setting: "auto_touch_effects",
    control: "touch_effects",
    label: "Touch effects",
    sees: "A control changes when it is touched or pointed at.",
    off: "A control looks the same when it is touched. It still works.",
    showAs: "touch_effects",
    anchor: "touch-effects",
    styles: [{ name: ":active", means: "A finger is on it" }],
    css: touchEffectsCss,
    fits: isOneOf("button", "camera_preset", "page_nav", "list", "matrix", "fader", "keypad"),
  },
  {
    setting: "auto_notes",
    control: "notes",
    label: "Notes",
    sees: "Words show in place of a picture or a web page that did not load, and on an empty page.",
    off: "An empty box or a blank page. The notes still show while you design.",
    showAs: "notes",
    anchor: "notes",
    styles: [{ name: ".content-missing", means: "Its picture or web page did not load" }],
    css: notesCss,
    fits: isOneOf("image", "web", "custom", "plugin"),
  },
];

/** The looks a running macro can have, as a list offers them. */
export const MACRO_LOOKS: readonly (readonly [MacroRunningLook, string])[] = [
  ["pulse", "Pulse"],
  ["wheel", "Loading wheel"],
  ["progress", "Progress bar"],
  ["off", "Off"],
];

export const DOCS_PAGE = "https://docs.openavc.com/panel-automatic-behavior/";

/** What the project has chosen for a behavior: its setting, else the default. */
export function projectChoice(settings: Partial<UISettings> | undefined, behavior: Behavior): boolean | MacroRunningLook {
  const table = PROJECT_VALUES.UISettings[behavior.setting];
  return (settings?.[behavior.setting] ?? table.default) as boolean | MacroRunningLook;
}

export function isOff(choice: boolean | MacroRunningLook): boolean {
  return choice === false || choice === "off";
}

/** A choice as a list names it: a look's name, else On or Off. */
export function choiceLabel(choice: boolean | MacroRunningLook): string {
  if (typeof choice === "boolean") return choice ? "On" : "Off";
  return MACRO_LOOKS.find(([look]) => look === choice)?.[1] ?? choice;
}

/** The behavior a control calls `key`. */
export function controlBehavior(key: keyof ElementAutomatic): Behavior {
  return BEHAVIORS.find((behavior) => behavior.control === key) as Behavior;
}

// --- The example in the project stylesheet -----------------------------------

/** The classes the panel puts on by itself, its PIN screen's among them. */
const PANEL_MARKS = new Set([
  ...BEHAVIORS.flatMap(({ styles = [] }) => styles.map(({ name }) => name)).filter((name) => name.startsWith(".")),
  ".lock-overlay", ".lock-icon", ".lock-title", ".lock-input", ".lock-submit", ".lock-error",
].map((name) => name.slice(1)));

/** The stylesheet's classes that a person puts on a control. */
export function ownClassNames(css: string | null | undefined): string[] {
  return stylesheetClassNames(css).filter((name) => !PANEL_MARKS.has(name));
}

/** Where an example stands in the stylesheet: not there, there as written, or
 *  there and changed since: known by its first line, the comment naming it, or
 *  by a rule for one of the marks it styles. */
export type StarterState = "none" | "added" | "edited";

const unified = (css: string) => css.replace(/\r\n/g, "\n");

export function starterState(css: string, starter: string): StarterState {
  const sheet = unified(css);
  const text = unified(starter).trim();
  if (sheet.includes(text)) return "added";
  const styled = new Set(stylesheetClassNames(sheet));
  const marks = stylesheetClassNames(text).filter((name) => PANEL_MARKS.has(name));
  return sheet.includes(text.split("\n")[0]) || marks.some((name) => styled.has(name)) ? "edited" : "none";
}

export function withStarter(css: string, starter: string): string {
  const sheet = unified(css).trimEnd();
  return `${sheet ? `${sheet}\n\n` : ""}${unified(starter).trim()}\n`;
}

export function withoutStarter(css: string, starter: string): string {
  const [before, after = ""] = unified(css).split(unified(starter).trim());
  const kept = [before.trimEnd(), after.trim()].filter(Boolean).join("\n\n");
  return kept ? `${kept}\n` : "";
}
