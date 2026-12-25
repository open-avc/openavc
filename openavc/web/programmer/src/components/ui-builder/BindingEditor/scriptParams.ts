/** A script function's parameters in an action's form: how each is drawn, and
 *  what its box stores. No React. */

import type { ScriptFunction, ScriptFunctionParam } from "../../../api/restClient";
import type { DriverParamDef } from "../../../api/types";
import type { SelectGroup } from "../../shared/SearchableSelect";

type Values = Record<string, unknown>;

const BY_ANNOTATION: Record<string, string> = { int: "integer", float: "number", bool: "boolean", str: "string" };

/** A script parameter's declared type, in the vocabulary ParamInput draws.
 *  Only what the script itself said: an annotation, or the type of a default.
 *  Anything else is a text box, which is what "we were not told" looks like. */
export function scriptParamDef(param: ScriptFunctionParam): Partial<DriverParamDef> {
  const def: Values = { required: param.required };
  const type = param.type ? BY_ANNOTATION[param.type] : undefined;
  if (type) def.type = type;
  if (param.default !== undefined) def.default = param.default;
  return def as Partial<DriverParamDef>;
}

const numberTyped = (raw: string) => (Number.isNaN(Number(raw)) ? raw : Number(raw));
const flagTyped = (raw: string) => (raw === "true" || raw === "false" ? raw === "true" : raw);
const READ_AS = new Map<string, (raw: string) => unknown>([["int", numberTyped], ["float", numberTyped], ["bool", flagTyped]]);

/** Store what the author typed as the JSON type the parameter asked for.
 *  A function taking a level wants 7, not "7" -- a driver coerces its own
 *  params by declared type and a Python function does not.
 *  A "$" reference is left alone by falling through: it parses as no number
 *  and matches no boolean, and its type comes from whatever it resolves to at
 *  press time. */
export function coerceForParam(raw: string, param: ScriptFunctionParam): unknown {
  const read = raw === "" ? undefined : READ_AS.get(param.type ?? "");
  return read ? read(raw) : raw;
}

export const qualifiedName = (fn: ScriptFunction) => `${fn.script}.${fn.function}`;

/** The functions a control may call, under the script each is in. Two scripts
 *  may define one name, which is why the value carries both and why the row
 *  has to say which one it is. */
export function functionGroups(functions: ScriptFunction[]): SelectGroup[] {
  const byScript = new Map<string, ScriptFunction[]>();
  for (const fn of functions) byScript.set(fn.script, [...(byScript.get(fn.script) ?? []), fn]);
  return [...byScript].map(([label, fns]) => ({
    label,
    options: fns.map((fn) => ({
      value: qualifiedName(fn),
      label: fn.doc ? `${fn.function}: ${fn.doc}` : fn.function,
      hint: qualifiedName(fn),
    })),
  }));
}

/** The function an action calls. The script id is written beside the name so
 *  two scripts defining one name stay apart; matching on it first is what
 *  makes that work. */
export function functionCalled(functions: ScriptFunction[], name: string, script: string): ScriptFunction | undefined {
  const named = functions.filter((fn) => fn.function === name);
  return named.find((fn) => fn.script === script) ?? named[0];
}

/** The values apart: those the function declares, and the ones the author named. */
export function splitValues(values: Values, declared: ScriptFunctionParam[]): { own: Values; extra: Values } {
  const names = new Set(declared.map((param) => param.name));
  const own: Values = {};
  for (const { name } of declared) if (name in values) own[name] = values[name];
  return { own, extra: Object.fromEntries(Object.entries(values).filter(([name]) => !names.has(name))) };
}
