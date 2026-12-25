/** A command's (or an action's) parameters in the Driver Builder: the list's
 *  edits, what a parameter's type decides, and how each box reads what is
 *  typed. No React.
 *
 *  Some fields belong to some types only (`TYPE_FIELDS`): a type change drops
 *  the ones the new type has no use for, and the row shows each only on a type
 *  it belongs to, so the two cannot disagree. A unit and the free-text aids
 *  are shown by type as well, but also wherever one is already set, and a
 *  type change keeps them: a value written by hand stays visible and
 *  editable rather than silently kept. */

import { PARAM_TYPES, type DriverParamDef } from "../../api/types";
import { isNumericType, isRealType } from "../shared/valueTypeTraits";
import { colorFormFor, paramColorChoices } from "./colorFormChoices";

export type Params = Record<string, DriverParamDef>;

/** A field's write to one parameter: undefined removes the field. */
export type ParamUpdate = (partial: Partial<DriverParamDef>) => void;

/** The first free paramN, counting on from the number there are. */
export function newParamName(params: Params): string {
  let counter = Object.keys(params).length + 1;
  let name = `param${counter}`;
  while (name in params) {
    counter++;
    name = `param${counter}`;
  }
  return name;
}

/** A rename's answer. A refusal says why; an accepted rename with something
 *  to write carries the new name and the list renamed in place, a sibling
 *  that follows the renamed parameter (Choices Come From, Input Type Follows)
 *  following it under the new name; a blank name or the same one carries
 *  neither. */
export interface ParamRename {
  ok: boolean;
  reason?: string;
  name?: string;
  params?: Params;
}

export function paramsRenamed(params: Params, oldName: string, newName: string): ParamRename {
  const trimmed = newName.trim();
  if (!trimmed || trimmed === oldName) return { ok: true };
  if (trimmed in params) {
    return { ok: false, reason: `A parameter named "${trimmed}" already exists.` };
  }
  if (!/^[a-zA-Z_][a-zA-Z0-9_]*$/.test(trimmed)) {
    return {
      ok: false,
      reason: "Use letters, digits, and underscores only. Must start with a letter or underscore.",
    };
  }
  const rename: Rename = { from: oldName, to: trimmed };
  const next: Params = {};
  for (const [k, v] of Object.entries(params)) {
    next[k === oldName ? trimmed : k] = followingRenamed(v, rename);
  }
  return { ok: true, name: trimmed, params: next };
}

/** A parameter renamed: its name before and after. */
interface Rename {
  from: string;
  to: string;
}

/** A reference to a sibling parameter, pointed at its new name when it
 *  named the renamed one. */
function renamedRef<R extends { param: string }>(ref: R | undefined, rename: Rename): R | undefined {
  return ref?.param === rename.from ? { ...ref, param: rename.to } : ref;
}

/** A parameter whose choices come from, or whose input type follows, the
 *  renamed one, pointed at its new name; any other unchanged. */
function followingRenamed(def: DriverParamDef, rename: Rename): DriverParamDef {
  const optionsFrom = renamedRef(def.options_from, rename);
  const typeFrom = renamedRef(def.type_from, rename);
  if (optionsFrom === def.options_from && typeFrom === def.type_from) return def;
  const next = { ...def };
  if (optionsFrom !== def.options_from) next.options_from = optionsFrom;
  if (typeFrom !== def.type_from) next.type_from = typeFrom;
  return next;
}

/** The parameter with `partial` written over it; a field written as
 *  undefined is removed, so nothing is saved as null. */
export function paramMerged(def: DriverParamDef, partial: Partial<DriverParamDef>): DriverParamDef {
  const merged = { ...def, ...partial } as Record<string, unknown>;
  for (const k of Object.keys(merged)) {
    if (merged[k] === undefined) delete merged[k];
  }
  return merged as unknown as DriverParamDef;
}

const NUMERIC: readonly string[] = PARAM_TYPES.filter((type) => isNumericType(type));
const REAL: readonly string[] = PARAM_TYPES.filter((type) => isRealType(type));

/** The fields that belong to some parameter types only. */
const TYPE_FIELDS = {
  min: NUMERIC,
  max: NUMERIC,
  scale: NUMERIC,
  offset: NUMERIC,
  decimals: REAL,
  values: ["enum"],
  child_type: ["child_id"],
} as const satisfies Partial<Record<keyof DriverParamDef, readonly string[]>>;

export type TypeField = keyof typeof TYPE_FIELDS;

function belongs(field: TypeField, type: string): boolean {
  return (TYPE_FIELDS[field] as readonly string[]).includes(type);
}

/** The parameter's type as the driver reads it: a parameter that names none
 *  is a string. */
export function paramType(def: DriverParamDef): string {
  return def.type ?? "string";
}

/** Whether the parameter's type has `field`. */
export function typeHas(def: DriverParamDef, field: TypeField): boolean {
  return belongs(field, paramType(def));
}

/** The Type select's word for each type the driver contract lets a parameter
 *  declare (`PARAM_TYPES`, generated from it), in the contract's order. */
const PARAM_TYPE_LABELS: Record<(typeof PARAM_TYPES)[number], string> = {
  string: "String",
  integer: "Integer",
  number: "Number",
  boolean: "Boolean",
  enum: "Enum",
  child_id: "Child ID",
};

export const PARAM_TYPE_OPTIONS = PARAM_TYPES.map((value) => ({
  value,
  label: PARAM_TYPE_LABELS[value],
}));

/** The write for a change to `type`: every field it has no use for cleared, a
 *  color form it cannot hold with them, and a Child ID started on the child type it already names, else the first
 *  declared, so it is valid the moment it is switched. */
export function retyped(
  def: DriverParamDef,
  type: string,
  childTypes: string[],
): Partial<DriverParamDef> {
  const partial: Partial<DriverParamDef> = { type };
  for (const field of Object.keys(TYPE_FIELDS) as TypeField[]) {
    if (!belongs(field, type)) partial[field] = undefined;
  }
  partial.color_form = colorFormFor(def.color_form, type);
  if (belongs("child_type", type)) partial.child_type = def.child_type ?? childTypes[0];
  return partial;
}

/** The boxes a parameter's value row can draw, in order. */
const VALUE_BOX_ORDER = ["help", "default", "color", "min", "max", "decimals", "unit"] as const;

export type ValueBox = (typeof VALUE_BOX_ORDER)[number];

const isTypeField = (box: ValueBox): box is ValueBox & TypeField => box in TYPE_FIELDS;

/** The value row's boxes, in order: a box for a field only some types have
 *  (min, max, decimals) where the type has it, by `TYPE_FIELDS`; the color on a
 *  type that can hold one; the unit on a numeric type, where it is the usual
 *  need, and wherever one is already set; the others always. */
export function valueBoxes(def: DriverParamDef): ValueBox[] {
  return VALUE_BOX_ORDER.filter((box) => {
    if (box === "unit") return NUMERIC.includes(paramType(def)) || def.unit !== undefined;
    if (box === "color") return paramColorChoices(paramType(def)).length > 0;
    return !isTypeField(box) || typeHas(def, box);
  });
}

/** Whether the free-text aids (pattern, trim, masked) show: on a string,
 *  where the runtime applies them, and on any parameter already carrying one. */
export function showsTextAids(def: DriverParamDef): boolean {
  if (paramType(def) === "string") return true;
  return def.pattern !== undefined || def.trim !== undefined || def.secret !== undefined;
}

/** Which value conversions a parameter's row shows. */
export interface Conversions {
  number: boolean;
  map: boolean;
}

/** The conversions a command's parameter may have, by its type. */
export function conversionsOffered(def: DriverParamDef): Conversions {
  return { number: typeHas(def, "scale"), map: true };
}

/** The conversions a parameter already holds: all an action's row shows, to
 *  be removed, since an action's parameter is sent to its command as picked. */
export function conversionsHeld(def: DriverParamDef): Conversions {
  const scaled = def.scale !== undefined || def.offset !== undefined;
  return { number: typeHas(def, "scale") && scaled, map: def.map !== undefined };
}

const numberOrText = (n: number, raw: string) => (Number.isFinite(n) ? n : raw);

/** How a typed default reads for each type; the others keep the text. */
const DEFAULT_READERS = new Map<string, (raw: string) => unknown>([
  ["integer", (raw) => numberOrText(parseInt(raw, 10), raw)],
  ["number", (raw) => numberOrText(parseFloat(raw), raw)],
  ["boolean", (raw) => raw === "true"],
]);

/** A default as typed: blank removes it; an integer or number reads as one
 *  where the text starts with one (else it is kept as typed); a boolean is
 *  true only for "true". */
export function defaultFromText(def: DriverParamDef, raw: string): unknown {
  if (!raw) return undefined;
  const read = DEFAULT_READERS.get(paramType(def));
  return read ? read(raw) : raw;
}

/** A min or max as typed: blank removes it; an integer's drops any fraction. */
export function boundFromText(def: { type?: string }, raw: string): number | undefined {
  if (raw === "") return undefined;
  return def.type === "integer" ? parseInt(raw, 10) : parseFloat(raw);
}

/** Decimals as typed: blank removes it. */
export function decimalsFromText(raw: string): number | undefined {
  return raw === "" ? undefined : parseInt(raw, 10);
}

/** What the default box says it takes. */
const DEFAULT_HINTS = new Map([
  ["boolean", "true / false"],
  ["enum", "must be one of values"],
]);

export function defaultHint(def: DriverParamDef): string {
  return DEFAULT_HINTS.get(paramType(def)) ?? "";
}
