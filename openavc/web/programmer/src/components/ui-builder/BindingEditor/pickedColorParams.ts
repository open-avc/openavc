/**
 * Which of a command's parameters take the color a Color Picker picked, and in
 * which form.
 *
 * A light may want the color as a code, as red, green and blue in 0 to 255 or 0
 * to 1, as three numbers in one text, or as a place on the CIE chart. The
 * command's own parameters say which: their names, their ranges and the format
 * they declare. So choosing a command fills those parameters in, and nobody has
 * to work out the form. A parameter this cannot read is left empty, never
 * guessed, and every choice can be changed.
 */

import type { DriverParamDef } from "../../../api/types";
import { matchesWhole } from "../../shared/declaredText";
import { commandOptions } from "../../shared/pickerOptions";
import type { SelectGroup } from "../../shared/SearchableSelect";
import { isNumericType } from "../../shared/valueTypeTraits";
import { COLOR_TOKENS, type EventToken } from "./eventTokens";

type Param = Partial<DriverParamDef>;
type Params = Record<string, Param>;

interface Command {
  label?: string;
  params?: Params;
}

const COLOR_WORD = /colou?r|rgb/i;
/** A parameter that holds a color, not one about colors ("color_order"). */
const HOLDS_A_COLOR = /(^|_)(colou?r|rgb)$/i;
/** Levels written one after another, as a lighting protocol's channels are. */
const LEVEL_LIST = /comma/i;
/** A code written with no `#`. Longer than six digits it holds more than a color. */
const BARE_CODE = /^[0-9a-f]+$/i;
const BYTE_RANGE = /\b0\s*(\.\.|-|to)\s*255\b/i;

/** Text forms, the likeliest first, each with the color it is written as. */
const TEXT_FORMS = ["value", "hex", "rgb"].map((key) => {
  const token = COLOR_TOKENS.find((t) => t.key === key) as EventToken;
  return { key, written: String(token.example) };
});

/** Numbers that make a color together: their names, and the form at each top of range. */
const NUMBER_SETS: { names: string[]; about: RegExp; forms: Record<number, string[]> }[] = [
  {
    names: ["red", "green", "blue"],
    about: COLOR_WORD,
    forms: { 255: ["red", "green", "blue"], 1: ["red_fraction", "green_fraction", "blue_fraction"] },
  },
  { names: ["x", "y"], about: COLOR_WORD, forms: { 1: ["cie_x", "cie_y"] } },
];

function isText(def: Param): boolean {
  return (def.type ?? "string") === "string" && !def.values && !def.options_state && !def.options_from;
}

/** Whether the parameter says it is a row of levels, 0 to 255, with commas between them. */
function isLevelRow(def: Param): boolean {
  const words = `${def.label ?? ""} ${def.help ?? ""}`;
  return LEVEL_LIST.test(words) && BYTE_RANGE.test(words);
}

/** The form a color parameter's own default or format is written in, or null for one that is no form here. */
function writtenForm({ default: usual = "", pattern = "" }: Param): string | null {
  const code = String(usual);
  if (BARE_CODE.test(code)) return code.length === 6 ? "hex" : null;
  return TEXT_FORMS.find((form) => !pattern || matchesWhole(pattern, form.written))?.key ?? null;
}

/** The form of a color this text parameter takes, or null when it holds none. */
function textForm(name: string, def: Param): string | null {
  if (!isText(def)) return null;
  if (isLevelRow(def)) return "rgb";
  return HOLDS_A_COLOR.test(name) ? writtenForm(def) : null;
}

/** The first text parameter that holds a color. A second is another color, like a background. */
function fromText(params: Params): Record<string, string> | null {
  for (const [name, def] of Object.entries(params)) {
    const form = textForm(name, def);
    if (form) return { [name]: `$${form}` };
  }
  return null;
}

/** The set's form when every one of its numbers is here with the same range, 0 to `top`. */
function numbersForm({ names, forms }: (typeof NUMBER_SETS)[number], params: Params): string[] | null {
  const defs = names.map((name) => params[name]);
  const top = defs[0]?.max;
  const whole = defs.every((def) => def && isNumericType(def.type) && def.min === 0 && def.max === top);
  return whole && typeof top === "number" ? forms[top] ?? null : null;
}

function fromNumbers(about: string, params: Params): Record<string, string> | null {
  for (const set of NUMBER_SETS) {
    const form = set.about.test(about) ? numbersForm(set, params) : null;
    if (form) return Object.fromEntries(set.names.map((name, i) => [name, `$${form[i]}`]));
  }
  return null;
}

/** The parameters of `command` a picked color fills, each with its `$` value; empty for none. */
export function pickedColorParams(id: string, command: unknown): Record<string, string> {
  const { label = "", params = {} } = (command ?? {}) as Command;
  return fromText(params) ?? fromNumbers(`${id} ${label}`, params) ?? {};
}

/** Whether these are the values a Color Picker's pick hands over. */
export function handsOverAColor(tokens: readonly EventToken[] | undefined): boolean {
  return !!tokens?.some((token) => token.key === "cie_x");
}

/** A device's commands with the ones that take a color first, or undefined when none does. */
export function colorCommandGroups(commands: Record<string, unknown>): SelectGroup[] | undefined {
  const options = commandOptions(commands);
  const takesColor = (id: string) => Object.keys(pickedColorParams(id, commands[id])).length > 0;
  const first = options.filter((option) => takesColor(option.value));
  if (first.length === 0) return undefined;
  return [
    { label: "Commands that take a color", options: first },
    { label: "Other commands", options: options.filter((option) => !first.includes(option)) },
  ];
}

const startingWith = new Map<string, EventToken[]>();

/** How an action's command form is filled in for the control it is on. */
export interface CommandFilling {
  /** The parameters to start `command` with. */
  start: (command: string) => Record<string, string>;
  /** The commands in groups, or undefined for a plain list. */
  groups: SelectGroup[] | undefined;
  /** What `$` offers for one parameter of `command`. */
  tokens: (command: string, param: string) => EventToken[] | undefined;
}

/** A Color Picker's form fills the color in; every other control's starts empty. */
export function commandFilling(commands: Record<string, unknown>, tokens: EventToken[] | undefined): CommandFilling {
  if (!handsOverAColor(tokens)) return { start: () => ({}), groups: undefined, tokens: () => tokens };
  const start = (command: string) => pickedColorParams(command, commands[command]);
  return {
    start,
    groups: colorCommandGroups(commands),
    tokens: (command, param) => tokensFirstFor(start(command)[param], tokens),
  };
}

/**
 * The `$` list for one parameter, the form it takes first: the first is what
 * pressing `$` puts in. The same array each time for the same form.
 */
export function tokensFirstFor(form: string | undefined, tokens: EventToken[] | undefined): EventToken[] | undefined {
  if (!form || !handsOverAColor(tokens)) return tokens;
  const key = form.slice(1);
  let ordered = startingWith.get(key);
  if (!ordered) {
    ordered = [...COLOR_TOKENS].sort((a, b) => Number(b.key === key) - Number(a.key === key));
    startingWith.set(key, ordered);
  }
  return ordered;
}
