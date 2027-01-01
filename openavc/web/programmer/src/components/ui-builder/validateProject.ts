/**
 * The Builder's Validate: what a project's controls, pages, master elements,
 * macro steps and triggers name that is not there (a condition's value naming
 * a variable or device the project lacks included), what the platform said
 * about each command, about what the pages hold that they may not (an id two
 * controls share, a container or an inherits that names nothing or loops, a
 * binding the panel cannot read) and about each page the idle page, a master's
 * pages or a macro's page move names that is not there (`api/pageIssues.ts`),
 * and what the page review says about each page.
 *
 * A control's checks are `CONTROL_CHECKS`, run in order for page and master
 * elements alike; a new check is one function and one entry there. What an
 * action names, and whether it resolves, is bindingActions.ts, which the
 * binding card's badges ask too; each says it in its own words. The geometry
 * and binding reach come from the page review (pageReview.ts), so Validate
 * and the AI write path reach the same verdict about the same page.
 *
 * The actions a control's checks read are the ones a press can run, where the
 * press itself finds them (`actionsInPlace` in bindingActions.ts, the server's
 * walk), so an action written where nothing runs it is not asked about;
 * tests/test_ui_action_slots.py holds Validate to the server's walk.
 *
 * The AI door's counterpart is openavc/ui/page_references.py, which asks most
 * of the same questions of a page's controls in its own sentences, and one
 * this cannot (a value_map against a select's options); the two are not
 * pinned to each other, except that both reach every place an action sits
 * (tests/fixtures/action_reference_cases.json). A page named outside the
 * pages' controls (the idle page, a master's pages, a macro's page move) is
 * openavc/ui/missing_pages.py's alone, which Validate lists as the AI's
 * review does.
 */
import type {
  Layout,
  MacroConfig,
  MacroStep,
  MasterElement,
  ProjectConfig,
  TriggerConfig,
  UIElement,
  UIPage,
} from "../../api/types";
import { blockConditions, readsNoValue, referencedKey, type BlockCondition } from "../../api/conditionEval";
import type { MissingPage, PageIssue } from "../../api/pageIssues";
import { DESTINATION_ROUTE, VALUE_MAP_ENTRIES } from "../../api/uiBindingReach.gen";
import {
  REFERENCE_NOUNS,
  actionsCommandDevice,
  actionsInPlace,
  bindingRefIds,
  elsewhere,
  brokenReference,
  pageExists,
  placedSteps,
  slotActions,
  type ActionSlot,
  type BindingRefIds,
  type BrokenReference,
} from "./bindingActions";
import { isNotConnected, saidName } from "../shared/notConnected";
import { SUBPAGE_CONTAINER } from "../shared/pageType";
import { isPlainObject } from "./authoredValues";
import { BINDING_CAPABILITIES, sentFrom, type ShownSlot } from "./bindingCapabilities";
import { sendsAColor } from "./colorLights";
import type { ElementDefaults } from "./controlMinimums";
import {
  reviewMasterElement,
  reviewPage,
  type ReviewOptions,
} from "./pageReview";
import { liveNameKey, namedRows } from "./liveName";
import { pageFrames } from "./pageFrame";
import { showOf } from "./reviewFinding";
import { matrixEntryName } from "./reviewMatrix";
import { subpageShows, type SubpageShows } from "./subpageShows";
import type { ThemeDefaultsOn } from "./themeReferences";

export interface ValidationIssue {
  severity: "error" | "warning";
  message: string;
  location: string;
  pageId?: string;
  elementId?: string;
}

/** What to do with a sub-page a page move was pointed at. */
const SHOW_IT_INSTEAD = "Show it in a Sub-page Container with a Show Sub-page action";

/** Validate's words for a reference that is not there. Where the badge says
 *  `Page "x" not found`, this says the navigate goes to a deleted page; a page
 *  of the wrong type (a sub-page moved to, another page switched to) is said
 *  as that. */
function validateSays({ kind, id, wrongPageType }: BrokenReference): string {
  if (isNotConnected(id)) return `${REFERENCE_NOUNS[kind]}: ${saidName(id)}`;
  if (wrongPageType) {
    return kind === "page"
      ? `Navigate to "${id}", which is a sub-page. ${SHOW_IT_INSTEAD}`
      : `Show Sub-page names "${id}", which is not a sub-page`;
  }
  return kind === "page" ? `Navigate to deleted page "${id}"` : `${REFERENCE_NOUNS[kind]} "${id}" not found`;
}

/** The device a `device.<id>.<property>` state key reads, or null for a key
 *  that is not a device's. Validate and the binding card's badge both ask it
 *  before saying a key reads a device that is not in the project. */
export function stateKeyDevice(key: string | undefined): string | null {
  return key?.startsWith("device.") ? key.split(".")[1] : null;
}

/** What a project's references resolve against, and what the platform said
 *  about the commands it was asked about (`validateProject`'s second argument). */
interface ProjectRefs extends BindingRefIds {
  /** The device groups a macro step may name; no control action names one. */
  groupIds: ReadonlySet<string>;
  /** The project's variables, which a condition's value may name (`$var.<id>`). */
  variableIds: ReadonlySet<string>;
  commandIssues?: Map<Record<string, unknown>, string[]>;
  /** How a sub-page comes to be drawn around a container (subpageShows.ts). */
  around?: SubpageShows["chainAround"];
}

/** One thing Validate says about a control. `where` follows the control in the
 *  location it is reported at (` > press`, ` > change > "hdmi"`). */
interface ControlIssue {
  severity: ValidationIssue["severity"];
  message: string;
  where?: string;
}

type ControlCheck = (el: UIElement, refs: ProjectRefs) => ControlIssue[];

function doMapOf(el: UIElement): Record<string, unknown> {
  return (((el.bindings || {}) as Record<string, unknown>).do || {}) as Record<string, unknown>;
}

/** The binding a show slot holds, when it holds one. */
function shownBinding(el: UIElement, slot: string): Record<string, unknown> | undefined {
  return showOf(el)?.[slot] as Record<string, unknown> | undefined;
}

/** A page nav aimed at a page that is not there, or at a sub-page, which no
 *  page move lands on. */
function targetPageIssues(el: UIElement, refs: ProjectRefs): ControlIssue[] {
  const target = el.type === "page_nav" ? el.target_page : undefined;
  if (!target) return [];
  if (refs.subpageIds.has(target)) {
    return [{ severity: "error", message: `Target page "${target}" is a sub-page. ${SHOW_IT_INSTEAD}` }];
  }
  if (pageExists(target, refs.pageIds)) return [];
  if (isNotConnected(target)) return [{ severity: "error", message: `Target page: ${saidName(target)}` }];
  return [{ severity: "error", message: `Target page "${target}" does not exist` }];
}

/** Why a sub-page shown in a container it is drawn around shows nothing. */
const NOT_INSIDE_ITSELF = "A sub-page is not drawn inside itself";

/** The chain from sub-page `target` in to a container, link by link. */
function linksSaid(target: string, chain: [string, string][], container: string): string {
  let outer = target;
  const links = chain.map(([holder, shown]) => {
    const link = `"${outer}" can show "${shown}" in "${holder}"`;
    outer = shown;
    return link;
  });
  return `${links.join(", ")}, and ${container} is on "${outer}"`;
}

/** A Sub-page Container that opens with a sub-page it is drawn inside, which
 *  the panel never draws: it opens empty. */
function opensInsideItself(el: UIElement, named: string, refs: ProjectRefs): ControlIssue[] {
  const chain = refs.around?.(el.id, named) ?? null;
  if (chain === null) return [];
  const message = chain.length
    ? `Default sub-page "${named}" can be drawn around this container: ` +
      `${linksSaid(named, chain, "this container")}. ${NOT_INSIDE_ITSELF}, so the container opens empty there`
    : `Default sub-page "${named}" is the sub-page this container is on. ` +
      `${NOT_INSIDE_ITSELF}, so the container opens empty`;
  return [{ severity: "error", message }];
}

/** A Sub-page Container whose default is not one of the project's sub-pages,
 *  or is a sub-page it is drawn inside: either way it opens empty. */
function defaultSubpageIssues(el: UIElement, refs: ProjectRefs): ControlIssue[] {
  const named = el.type === SUBPAGE_CONTAINER ? el.default_page : undefined;
  if (!named) return [];
  if (refs.subpageIds.has(named)) return opensInsideItself(el, named, refs);
  const message = refs.pageIds.has(named)
    ? `Default sub-page "${named}" is not a sub-page`
    : `Default sub-page "${named}" does not exist`;
  return [{ severity: "error", message }];
}

/** The container and the sub-page a Show Sub-page names, when it names both. */
function switchNamed(a: Record<string, unknown>): [string, string] | null {
  if (a.action !== "ui.subpage") return null;
  const { container, page } = a;
  return typeof container === "string" && typeof page === "string" ? [container, page] : null;
}

/** A Show Sub-page that shows a sub-page in a container that sub-page is drawn
 *  around, which the panel never draws: the switch does nothing. */
function switchInsideItself(a: Record<string, unknown>, where: string, refs: ProjectRefs): ControlIssue[] {
  const named = switchNamed(a);
  if (named === null) return [];
  const [container, page] = named;
  const chain = refs.around?.(container, page) ?? null;
  if (chain === null) return [];
  const message = chain.length
    ? `Show Sub-page shows "${page}" in "${container}", which can be drawn inside "${page}": ` +
      `${linksSaid(page, chain, `"${container}"`)}. ${NOT_INSIDE_ITSELF}, so the switch does nothing there`
    : `Show Sub-page shows "${page}" in "${container}", which is on "${page}". ` +
      `${NOT_INSIDE_ITSELF}, so the switch does nothing`;
  return [{ severity: "error", message, where }];
}

/** A grant naming a device that is gone matches nothing at runtime, and a
 *  grant that matches nothing looks exactly like a grant nobody set: the
 *  control just sits there seeing no state. */
function grantIssues(el: UIElement, refs: ProjectRefs): ControlIssue[] {
  const issues: ControlIssue[] = [];
  for (const granted of el.grant?.devices ?? []) {
    if (!refs.deviceIds.has(granted)) {
      issues.push({ severity: "error", message: `Granted device "${granted}" not found, so this control cannot read or control it` });
    }
  }
  return issues;
}

/** What Validate calls each field a press action holds another action in
 *  (`PRESS_HELD_ACTIONS`). */
const HELD_ACTION_SAID: Record<string, string> = {
  off_action: "Off Action",
  hold_action: "Long Press Action",
};

/** Where an action sits, as Validate words it after the control: the
 *  interaction it runs on, then each place inside the action holding it (a
 *  value_map's option by its value, an Off Action, a Long Press Action), or a
 *  matrix row's own route by the row's name. */
function placeSaid(slot: ActionSlot): string {
  if (slot.kind === "do") return ` > ${slot.interaction}`;
  if (slot.kind === DESTINATION_ROUTE) return ` > route for "${matrixEntryName(slot.destination ?? { value: "" })}"`;
  const holder = slot.heldBy ? placeSaid(slot.heldBy[0]) : "";
  return slot.kind === VALUE_MAP_ENTRIES ? `${holder} > "${slot.key}"` : `${holder} > ${HELD_ACTION_SAID[slot.kind]}`;
}

/**
 * One action: what it names that is not there, then what the platform said
 * about it. A value_map's option is read as one action, as the runtime runs
 * it (`optionAction` in bindingActions.ts); an option that holds none is the
 * platform's to say, among what the pages hold that they may not.
 */
function actionIssuesAt(a: Record<string, unknown>, where: string, refs: ProjectRefs): ControlIssue[] {
  const broken = brokenReference(a, refs);
  const issues: ControlIssue[] = broken ? [{ severity: "error", message: validateSays(broken), where }] : [];
  issues.push(...switchInsideItself(a, where, refs));
  // The device is here and the command is one it has, and the driver will
  // still refuse it: a parameter it declares required was never filled in.
  // The sentence is the platform's, so this warning and the refusal on the
  // wall are the same words.
  for (const message of refs.commandIssues?.get(a) ?? []) issues.push({ severity: "error", message, where });
  return issues;
}

/** Every action a press of the control can run, where the press itself finds
 *  it (`actionsInPlace`): each `do` list in the walk's order, each action
 *  followed by the actions it holds, then each matrix row's own route. An
 *  action written where nothing runs it is not asked about. */
function actionIssues(el: UIElement, refs: ProjectRefs): ControlIssue[] {
  return actionsInPlace(el).flatMap(([slot, , action]) => actionIssuesAt(action, placeSaid(slot), refs));
}

/** The value, the appearance or a live name reads a device that is not in the project. */
function shownDeviceIssues(el: UIElement, refs: ProjectRefs): ControlIssue[] {
  const issues: ControlIssue[] = [];
  const reads: [string, string | undefined][] = [
    ["value", shownBinding(el, "value")?.key as string | undefined],
    ["appearance", shownBinding(el, "look")?.key as string | undefined],
    ["live name", liveNameKey(el)],
    ...namedRows(el).map(([list, key]): [string, string] => [`live name in its ${list}`, key]),
  ];
  for (const [label, key] of reads) {
    const deviceId = stateKeyDevice(key);
    if (deviceId !== null && !refs.deviceIds.has(deviceId)) {
      issues.push({ severity: "warning", message: `State key references unknown device "${deviceId}"`, where: ` > ${label}` });
    }
  }
  return issues;
}

/**
 * A control whose Value reads a device key but never sends a command can't
 * actually drive that device — the drag/selection updates only the local
 * mirror, overwritten on the next poll. Two-way to a device must go through
 * a command (do.<interaction> device.command with $value), never a state
 * write. Display-only controls reading device state are fine.
 */
function deviceValueIssues(el: UIElement): ControlIssue[] {
  const cap = BINDING_CAPABILITIES[el.type];
  if (!cap) return [];
  const doMap = doMapOf(el);
  return (Object.keys(NOT_COMMANDED) as ShownSlot[]).filter((slot) => {
    const key = shownBinding(el, slot)?.key as string | undefined;
    if (!cap[slot]?.link || !key?.startsWith("device.")) return false;
    return !sentFrom(cap, slot).some((d) => actionsCommandDevice(slotActions(doMap, d.interaction)));
  }).map((slot) => ({ severity: "warning", message: NOT_COMMANDED[slot], where: ` > ${slot}` }));
}

/** What to say of a device's value nothing sends back, for each slot that shows one. */
const NOT_COMMANDED: Record<ShownSlot, string> = {
  value: "This control shows a device value but has no command to change it. Add a command so touching it reaches the device",
  brightness: "This control's brightness bar shows a device value but has no command to change it. Add the command that dims the light",
};

/** One condition as Validate reads it: its key, operator and value. */
type ConditionRead = { key?: string; operator?: unknown; value?: unknown };

/**
 * What a condition's value names that is not in the project, in Validate's
 * words: a variable the project does not define or a device it does not have
 * (`$var.wanted`, `$device.proj.power`; `referencedKey`). Null for a value
 * written as itself, one the operator does not read, and a key of any other
 * kind, which Validate cannot check.
 */
function unknownNamed(condition: ConditionRead, refs: ProjectRefs, where?: "state_trigger"): string | null {
  if (readsNoValue(condition.operator ?? "eq", where)) return null;
  const named = referencedKey(condition.value);
  if (named === null) return null;
  if (named.startsWith("var.")) {
    const id = named.slice("var.".length);
    return refs.variableIds.has(id) ? null : `unknown variable "${id}"`;
  }
  const deviceId = stateKeyDevice(named);
  return deviceId !== null && !refs.deviceIds.has(deviceId) ? `unknown device "${deviceId}"` : null;
}

/** What one visibility condition reads that is not there: a device the
 *  project does not have, or a key its value names that it does not define. */
function visibilityReferenceIssues(c: ConditionRead, refs: ProjectRefs): ControlIssue[] {
  const issues: ControlIssue[] = [];
  const deviceId = stateKeyDevice(c.key);
  if (deviceId !== null && !refs.deviceIds.has(deviceId)) {
    issues.push({ severity: "warning", message: `Visibility condition references unknown device "${deviceId}"`, where: " > visible_when" });
  }
  const unknown = unknownNamed(c, refs);
  if (unknown) {
    issues.push({ severity: "warning", message: `Visibility condition compares with ${unknown}`, where: " > visible_when" });
  }
  return issues;
}

/** A visibility condition reads a device that is not in the project, or its
 *  value names a key the project does not define. Every condition the panel
 *  reads is checked (`blockConditions`: a key beside a group, then each in
 *  `all`, then each in `any`), and a single condition stands on its own. An
 *  operator nobody knows is the platform's to say (`api/pageIssues.ts`). */
function visibilityIssues(el: UIElement, refs: ProjectRefs): ControlIssue[] {
  const vw = shownBinding(el, "visible_when");
  if (!vw) return [];
  const conditions = blockConditions(vw as BlockCondition) as ConditionRead[];
  return conditions.flatMap((c) => visibilityReferenceIssues(c, refs));
}

/** The conditions whose value names a key the project does not define, each
 *  said at `location`. */
function conditionValueIssues(
  conditions: ConditionRead[], location: string, refs: ProjectRefs, where?: "state_trigger",
): ValidationIssue[] {
  return conditions.flatMap((c): ValidationIssue[] => {
    const unknown = unknownNamed(c, refs, where);
    return unknown ? [{ severity: "warning", message: `Condition compares with ${unknown}`, location }] : [];
  });
}

/** The types a touch is meant to do something on. */
const INTERACTIVE_TYPES = ["button", "slider", "fader", "color_picker", "select", "text_input", "keypad", "matrix", "list"];

/** An interactive control with no action anywhere a touch runs one (a matrix
 *  row's own route among them) and no two-way value does nothing when touched.
 *  A Color Picker that only dims its light still picks a color for nothing. */
function noActionIssues(el: UIElement): ControlIssue[] {
  if (!INTERACTIVE_TYPES.includes(el.type)) return [];
  if (actionsInPlace(el).length > 0) {
    const picksForNothing = el.type === "color_picker" && !sendsAColor(el);
    return picksForNothing ? [{ severity: "warning", message: "Picking a color has no action" }] : [];
  }
  const writesBack = !!shownBinding(el, "value")?.write_back;
  return writesBack ? [] : [{ severity: "warning", message: "Interactive element has no action" }];
}

/** Validate's checks of one control, reported in this order. A new check is one
 *  function and one entry here; pages and master elements both run the list. */
const CONTROL_CHECKS: readonly ControlCheck[] = [
  targetPageIssues,
  defaultSubpageIssues,
  grantIssues,
  actionIssues,
  shownDeviceIssues,
  deviceValueIssues,
  visibilityIssues,
  noActionIssues,
];

/** What Validate says about one control, placed under its page (a master's
 *  page is the empty string). */
function controlIssues(el: UIElement, pageId: string, pageName: string, refs: ProjectRefs): ValidationIssue[] {
  const location = `${pageName} > ${el.id}`;
  return CONTROL_CHECKS.flatMap((check) => check(el, refs)).map((issue) => ({
    severity: issue.severity,
    message: issue.message,
    location: location + (issue.where ?? ""),
    pageId,
    elementId: el.id,
  }));
}

/** A custom page carries the same grant an iframe element does, and can name a
 *  device that has since left the project in exactly the same invisible way: it
 *  matches nothing, which looks like a grant nobody set. */
function pageGrantIssues(page: UIPage, refs: ProjectRefs): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  for (const granted of page.grant?.devices ?? []) {
    if (!refs.deviceIds.has(granted)) {
      issues.push({ severity: "error", message: `Granted device "${granted}" not found, so the page shown here cannot read or control it`, location: `${page.name} > page`, pageId: page.id });
    }
  }
  return issues;
}

/** The ids an arrangement positions or hides that are not on the page: the
 *  residue a bad rename or hand edit leaves. What an arrangement inherits is
 *  the platform's to judge (`api/pageIssues.ts`). */
function arrangementIssues(page: UIPage, onPage: ReadonlySet<string>): ValidationIssue[] {
  return (page.layouts ?? []).flatMap((layout) => layoutIssues(layout, page, onPage));
}

function layoutIssues(layout: Layout, page: UIPage, onPage: ReadonlySet<string>): ValidationIssue[] {
  const at = { location: `${page.name} > ${layout.id}`, pageId: page.id };
  const strays = (ids: Iterable<string>, says: (elId: string) => string): ValidationIssue[] =>
    [...ids].filter((elId) => !onPage.has(elId)).map((elId) => ({ severity: "warning", message: says(elId), ...at }));
  return [
    ...strays(Object.keys(layout.placements ?? {}), (elId) => `Arrangement "${layout.id}" positions "${elId}", which is not an element on this page`),
    ...strays(layout.hidden ?? [], (elId) => `Arrangement "${layout.id}" hides "${elId}", which is not an element on this page`),
  ];
}

/** Where Validate places one issue the platform found in the pages: under its
 *  page and control (or arrangement), or among the master elements. */
function heldIssue(issue: PageIssue, page?: UIPage): ValidationIssue {
  const said: ValidationIssue = { severity: "error", message: issue.message, location: "" };
  if (!page) {
    return { ...said, location: `Master Elements > ${issue.element ?? ""}`, ...(issue.element ? { elementId: issue.element } : {}) };
  }
  const where = issue.element ?? issue.layout ?? "page";
  return { ...said, location: `${page.name} > ${where}`, pageId: page.id, ...(issue.element ? { elementId: issue.element } : {}) };
}

/**
 * Everything Validate says about one page: what the platform found it holds
 * that it may not, its grant, its arrangements, each control in turn, then
 * what the page review says.
 *
 * Geometry and binding reach come back from the shared review -- the same code,
 * the same numbers and the same sentences the AI write path answers with, so
 * the two surfaces cannot reach different verdicts about the same file.
 * Geometry is per-arrangement: a portrait variant can push a control off-screen
 * or starve it while the primary is fine, so every layout is checked, and an
 * issue is reported once per element naming the arrangement only when it isn't
 * the primary's fault.
 */
function pageIssues(
  page: UIPage,
  refs: ProjectRefs,
  review: Pick<ReviewOptions, "theme" | "masters" | "frame">,
  held: readonly PageIssue[],
): ValidationIssue[] {
  const onPage = new Set(page.elements.map((e) => e.id));
  return [
    ...held.map((issue) => heldIssue(issue, page)),
    ...pageGrantIssues(page, refs),
    ...arrangementIssues(page, onPage),
    ...page.elements.flatMap((el) => controlIssues(el, page.id, page.name, refs)),
    ...reviewPage(page, review).map((finding): ValidationIssue => ({
      severity: "warning",
      message: finding.message,
      location: `${page.name} > ${finding.elementId}`,
      pageId: page.id,
      elementId: finding.elementId,
    })),
  ];
}

/** A master element: the control checks with no page, its own review, then
 *  each page it names that the platform says is not in the project. */
function masterIssues(mel: MasterElement, refs: ProjectRefs, theme: ElementDefaults, missing: MissingByPlace): ValidationIssue[] {
  return [
    ...controlIssues(mel, "", "Master Elements", refs),
    ...reviewMasterElement(mel, theme).map((finding): ValidationIssue => ({
      severity: "warning",
      message: finding.message,
      location: `Master Elements > ${finding.elementId}`,
      elementId: finding.elementId,
    })),
    ...said(missing.masters, mel.id, `Master Elements > ${mel.id}`),
  ];
}

/** What a finding calls a step with no description, by the kind of thing the
 *  step names. A step's page move and its sub-page switch are the platform's
 *  to judge (`MissingByPlace`), so a page, a sub-page and a container have no
 *  entry; such a step is called by its action. */
const UNNAMED_STEP: Partial<Record<BrokenReference["kind"], string>> = {
  device: "device.command",
  macro: "call macro",
};

/** The platform's missing pages (`api/pageIssues.ts`), by where each is
 *  named: a master's under its id, a macro step's under its macro's id and
 *  the step's path, the idle page's in `settings`. */
interface MissingByPlace {
  masters: Map<string, MissingPage[]>;
  steps: Map<string, MissingPage[]>;
  settings: MissingPage[];
}

function stepKey(macro: string, path: string): string {
  return `${macro}\n${path}`;
}

function missingByPlace(missing: readonly MissingPage[]): MissingByPlace {
  const byPlace: MissingByPlace = { masters: new Map(), steps: new Map(), settings: [] };
  const add = (map: Map<string, MissingPage[]>, key: string, one: MissingPage) =>
    map.set(key, [...(map.get(key) ?? []), one]);
  for (const one of missing) {
    if (one.element !== null) add(byPlace.masters, one.element, one);
    else if (one.macro !== null) add(byPlace.steps, stepKey(one.macro, one.step ?? ""), one);
    else byPlace.settings.push(one);
  }
  return byPlace;
}

/** The missing pages kept under `key`, said at `location` and taken, so two
 *  masters or macros with one id say them once, under the first. */
function said(map: Map<string, MissingPage[]>, key: string, location: string): ValidationIssue[] {
  const here = map.get(key) ?? [];
  map.delete(key);
  return here.map((one) => ({ severity: "error", message: one.message, location }));
}

/** The device group a group command names that is not in the project. */
function missingGroup(step: MacroStep, refs: ProjectRefs): string | null {
  if (step.action !== "group.command" || !step.group) return null;
  return refs.groupIds.has(step.group) ? null : step.group;
}

/** The device or macro a step names that is not in the project: the field an
 *  action names, read as a control's action is (`brokenReference`), in the
 *  same words; and a group command's device group, which no control action
 *  names. A page, a sub-page and a container are the platform's
 *  (`stepIssues`). `at` places a finding, given what to call a step with no
 *  description. */
function stepReferenceIssues(step: MacroStep, at: (unnamed: string) => string, refs: ProjectRefs): ValidationIssue[] {
  const group = missingGroup(step, refs);
  if (group) return [{ severity: "error", message: `Device group "${group}" not found`, location: at("group.command") }];
  const broken = brokenReference(step as unknown as Record<string, unknown>, refs);
  const unnamed = broken ? UNNAMED_STEP[broken.kind] : undefined;
  if (!broken || !unnamed) return [];
  return [{ severity: "error", message: validateSays(broken), location: at(unnamed) }];
}

/** Where a step is in the project: its macro's label and id, and its path. */
interface StepPlace {
  prefix: string;
  macro: string;
  path: string;
}

/** One macro step: what it names that is not there, the page it moves to or
 *  the sub-page switch the platform says cannot work, then what the platform said about its
 *  command, then what its Skip If, or a Conditional's or Wait Until's
 *  condition, compares with that the project does not define. */
function stepIssues(step: MacroStep, place: StepPlace, refs: ProjectRefs, missing: MissingByPlace): ValidationIssue[] {
  const at = (unnamed: string) => `${place.prefix} > ${step.description || unnamed}`;
  const commandSaid = refs.commandIssues?.get(step as unknown as Record<string, unknown>) ?? [];
  const conditions = [step.skip_if, step.condition].filter(isPlainObject) as ConditionRead[];
  return [
    ...stepReferenceIssues(step, at, refs),
    ...said(missing.steps, stepKey(place.macro, place.path), at(step.action)),
    ...commandSaid.map((message): ValidationIssue => ({ severity: "error", message, location: at(step.action) })),
    ...conditionValueIssues(conditions, at(step.action), refs),
  ];
}

/** A trigger's guards, then a State Change trigger's own value, that compare
 *  with a key the project does not define. */
function triggerIssues(trigger: TriggerConfig, prefix: string, refs: ProjectRefs): ValidationIssue[] {
  const location = `${prefix} > Trigger "${trigger.id}"`;
  const own = trigger.type === "state_change"
    ? conditionValueIssues([{ operator: trigger.state_operator, value: trigger.state_value }], location, refs, "state_trigger")
    : [];
  return [...conditionValueIssues((trigger.conditions ?? []) as ConditionRead[], location, refs), ...own];
}

/** Every step of every macro, nested branches included, in the order the
 *  macro holds them, then its triggers. */
function macroIssues(macros: MacroConfig[], refs: ProjectRefs, missing: MissingByPlace): ValidationIssue[] {
  const issues: ValidationIssue[] = [];
  for (const macro of macros) {
    const prefix = `Macro "${macro.name}"`;
    for (const [path, step] of placedSteps(macro.steps)) {
      issues.push(...stepIssues(step, { prefix, macro: macro.id, path }, refs, missing));
    }
    for (const trigger of macro.triggers ?? []) issues.push(...triggerIssues(trigger, prefix, refs));
  }
  return issues;
}

/** The idle page, when the platform says it names a page that is not there. */
function idlePageIssues(missing: MissingByPlace): ValidationIssue[] {
  return missing.settings.map((one) => ({ severity: "error", message: one.message, location: "Settings > Idle Page" }));
}

/** The platform's page issues by the page they are on, in its order; a
 *  master's under null. Two pages with one id share one list, said once,
 *  under the first. */
function heldByPage(held: readonly PageIssue[]): Map<string | null, PageIssue[]> {
  const byPage = new Map<string | null, PageIssue[]>();
  for (const issue of held) byPage.set(issue.page, [...(byPage.get(issue.page) ?? []), issue]);
  return byPage;
}

/** What the platform was asked about a project. Anything left out was not
 *  asked or could not be reached, and nothing is claimed about it either way. */
export interface PlatformAnswers {
  /** What it says about each `device.command` in the project, keyed by the
   *  action object (`api/commandIssues.ts`). This file cannot see the drivers,
   *  and guessing is how Validate came to answer "No Issues" for a control the
   *  device refuses. */
  commandSaid?: Map<Record<string, unknown>, string[]>;
  /** What the pages and master elements hold that they may not (`api/pageIssues.ts`). */
  held?: readonly PageIssue[];
  /** Each page the idle page, a master or a macro step names that is not there
   *  (`api/pageIssues.ts`). */
  missing?: readonly MissingPage[];
  /** What the theme a page is drawn in gives each control type
   *  (`projectElementDefaults`, views/ui-builder/builderTheme.ts). Left out, a
   *  slider is measured with the panel's own thumb. */
  themeDefaults?: ThemeDefaultsOn;
}

export function validateProject(project: ProjectConfig, answers: PlatformAnswers = {}): ValidationIssue[] {
  const { commandSaid: commandIssues, held = [], missing = [], themeDefaults } = answers;
  const refs: ProjectRefs = {
    ...bindingRefIds(project),
    groupIds: new Set([...(project.device_groups ?? []).map((g) => g.id), ...elsewhere(project, "group")]),
    variableIds: new Set((project.variables ?? []).map((v) => v.id)),
    commandIssues,
    around: subpageShows(project.ui, project.macros).chainAround,
  };
  const thumbOn = (page: UIPage | null) => themeDefaults?.(page).slider;
  const masters = project.ui.master_elements ?? [];
  // A dialog, a sidebar and a sub-page are measured in the box each is drawn in.
  const frames = pageFrames(project.ui, project.macros, themeDefaults);
  const byPage = heldByPage(held);
  const byPlace = missingByPlace(missing);
  const onPages = project.ui.pages.flatMap((page) => {
    const here = byPage.get(page.id) ?? [];
    byPage.delete(page.id);
    return pageIssues(page, refs, { theme: thumbOn(page), masters, frame: frames.of(page) }, here);
  });
  return [
    ...onPages,
    ...(byPage.get(null) ?? []).map((issue) => heldIssue(issue)),
    ...masters.flatMap((mel) => masterIssues(mel, refs, thumbOn(null), byPlace)),
    ...macroIssues(project.macros, refs, byPlace),
    ...idlePageIssues(byPlace),
  ];
}
