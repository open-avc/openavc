/**
 * What a Color Picker's command form starts with and offers.
 *
 * A driver says which of a command's parameters are a color (`color_form` in
 * the driver contract), and the server puts the picked color in the form each
 * one takes. So choosing such a command fills `$value` into them, and there is
 * no form to work out. A command whose driver says nothing starts empty, and
 * its `$` list offers the picked color in every form there is.
 */

import type { DriverParamDef } from "../../../api/types";
import { holdsWholeColor } from "../../shared/colorForms";
import { commandOptions } from "../../shared/pickerOptions";
import type { SelectGroup } from "../../shared/SearchableSelect";
import { COLOR_TOKENS, type EventToken } from "./eventTokens";

type Params = Record<string, Partial<DriverParamDef>>;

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

const takesAColor = (command: unknown) => Object.keys(pickedColorParams(command)).length > 0;

/** Whether these are the values a Color Picker's pick hands over. */
export function handsOverAColor(tokens: readonly EventToken[] | undefined): boolean {
  return !!tokens?.some((token) => token.key === "cie_x");
}

/** A device's commands with the ones that take a color first, or undefined when none says it does. */
export function colorCommandGroups(commands: Record<string, unknown>): SelectGroup[] | undefined {
  const options = commandOptions(commands);
  const first = options.filter((option) => takesAColor(commands[option.value]));
  if (first.length === 0) return undefined;
  return [
    { label: "Commands that take a color", options: first },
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
   *  color, while nothing in it is filled from the control. */
  hint: (command: string, params: Record<string, unknown>) => string | undefined;
}

const NOT_DECLARED =
  "This device's driver does not say how this command takes a color. Press $ beside a parameter and choose the picked color in the form it needs.";

const isFilled = (value: unknown) => typeof value === "string" && value.startsWith("$");

/** A Color Picker's form fills the color in; every other control's starts empty. */
export function commandFilling(commands: Record<string, unknown>, tokens: EventToken[] | undefined): CommandFilling {
  if (!handsOverAColor(tokens)) {
    return { start: () => ({}), groups: undefined, tokens: () => tokens, hint: () => undefined };
  }
  return {
    start: (command) => pickedColorParams(commands[command]),
    groups: colorCommandGroups(commands),
    tokens: (command, param) =>
      paramsOf(commands[command])[param]?.color_form === undefined ? tokens : PICKED_COLOR,
    hint: (command, params) => {
      const names = Object.keys(paramsOf(commands[command]));
      const settled = names.length === 0 || takesAColor(commands[command]) || Object.values(params).some(isFilled);
      return settled ? undefined : NOT_DECLARED;
    },
  };
}
