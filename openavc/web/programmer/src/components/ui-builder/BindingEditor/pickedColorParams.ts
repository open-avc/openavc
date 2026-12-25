/**
 * What a Color Picker's command form starts with and offers.
 *
 * A driver says which of a command's parameters are a color, or how bright the
 * light is (`color_form` in the driver contract), and the server puts the
 * picked color in the form each one takes. So choosing such a command fills
 * `$value` into them, and there is no form to work out. A command whose driver
 * says nothing starts empty, and its `$` list offers the picked color in every
 * form there is.
 *
 * `pickedColorParams` has a twin on the server (openavc/ui/color_lights.py
 * `picked_params`), held to one corpus: tests/fixtures/picked_params_cases.json.
 */

import type { DriverParamDef } from "../../../api/types";
import { holdsWholeColor } from "../../shared/colorForms";
import { commandOptions } from "../../shared/pickerOptions";
import type { SelectGroup } from "../../shared/SearchableSelect";
import { COLOR_TOKENS, type EventToken } from "./eventTokens";

type Params = Record<string, Partial<DriverParamDef>>;
type Sets = NonNullable<EventToken["sets"]>;

/** The color itself, all a parameter that declares one needs. */
const PICKED_COLOR: EventToken[] = COLOR_TOKENS.filter((token) => token.key === "value");

const paramsOf = (command: unknown): Params => (command as { params?: Params } | undefined)?.params ?? {};

/**
 * The parameters of `command` the picked color fills, each with `$value`; empty
 * when its driver declares none. A command may take a second color, like a
 * background: the pick fills the first, and the first of each part.
 */
export function pickedColorParams(command: unknown): Record<string, string> {
  const filled = new Map<string, string>();
  for (const [name, def] of Object.entries(paramsOf(command))) {
    if (def.color_form === undefined) continue;
    const part = holdsWholeColor(def) ? "whole" : def.color_form;
    if (!filled.has(part)) filled.set(part, name);
  }
  return Object.fromEntries([...filled.values()].map((name) => [name, "$value"]));
}

const isBrightness = (def: Partial<DriverParamDef> | undefined) => def?.color_form === "brightness";

/** What a command's driver says of it, for each thing the picker sets: whether
 *  it is a command for that, and which parameters start filled in. A command
 *  that takes brightness and no other part of a color is the light's dimmer. */
const FOR: Record<Sets, {
  heading: string;
  isFor: (command: unknown) => boolean;
  start: (command: unknown) => Record<string, string>;
  notDeclared: string;
}> = {
  color: {
    heading: "Commands that take a color",
    isFor: (command) => Object.values(paramsOf(command)).some((def) => def.color_form !== undefined && !isBrightness(def)),
    start: pickedColorParams,
    notDeclared:
      "This device's driver does not say how this command takes a color. Press $ beside a parameter and choose the picked color in the form it needs.",
  },
  brightness: {
    heading: "Commands that set the brightness",
    isFor: (command) => !FOR.color.isFor(command) && Object.values(paramsOf(command)).some(isBrightness),
    start: (command) =>
      Object.fromEntries(Object.entries(paramsOf(command)).filter(([, def]) => isBrightness(def)).map(([name]) => [name, "$value"])),
    notDeclared:
      "This device's driver does not say which parameter sets the brightness. Press $ beside it and choose Brightness.",
  },
};

/** What the control's own value sets, or undefined for one no driver declares. */
export function setsWhat(tokens: readonly EventToken[] | undefined): Sets | undefined {
  return tokens?.find((token) => token.sets)?.sets;
}

/** A device's commands with the ones for this first, or undefined when its driver names none. */
export function commandGroupsFor(sets: Sets, commands: Record<string, unknown>): SelectGroup[] | undefined {
  const options = commandOptions(commands);
  const first = options.filter((option) => FOR[sets].isFor(commands[option.value]));
  if (first.length === 0) return undefined;
  return [
    { label: FOR[sets].heading, options: first },
    { label: "Other commands", options: options.filter((option) => !first.includes(option)) },
  ];
}

/** How an action's command form is filled in for the control it is on. */
export interface CommandFilling {
  /** The parameters to start `command` with. */
  start: (command: string) => Record<string, string>;
  /** The commands in groups, or undefined for a plain list. */
  groups: SelectGroup[] | undefined;
  /** What `$` offers for one parameter of `command`. */
  tokens: (command: string, param: string) => EventToken[] | undefined;
  /** What to do about a command whose driver does not say how it takes the
   *  value, while nothing in it is filled from the control. */
  hint: (command: string, params: Record<string, unknown>) => string | undefined;
}

const isFilled = (value: unknown) => typeof value === "string" && value.startsWith("$");

/** A Color Picker's form fills in the color or the brightness; every other control's starts empty. */
export function commandFilling(commands: Record<string, unknown>, tokens: EventToken[] | undefined): CommandFilling {
  const sets = setsWhat(tokens);
  if (!sets) return { start: () => ({}), groups: undefined, tokens: () => tokens, hint: () => undefined };
  const { start, notDeclared } = FOR[sets];
  const wholeColor = (command: string, param: string) =>
    sets === "color" && paramsOf(commands[command])[param]?.color_form !== undefined;
  return {
    start: (command) => start(commands[command]),
    groups: commandGroupsFor(sets, commands),
    tokens: (command, param) => (wholeColor(command, param) ? PICKED_COLOR : tokens),
    hint: (command, params) => {
      const names = Object.keys(paramsOf(commands[command]));
      const declared = Object.keys(start(commands[command])).length > 0;
      const settled = names.length === 0 || declared || Object.values(params).some(isFilled);
      return settled ? undefined : notDeclared;
    },
  };
}
