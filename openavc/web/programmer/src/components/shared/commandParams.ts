/**
 * A command's parameters as a form holds them: what it starts with, what it
 * sends, and when it cannot send yet. Shared by every form that sends a
 * command (the device page, the Driver Builder's Test tab, the device audit)
 * through `CommandParamForm`.
 *
 * A form holds each value as a string, the way the inputs give it; the
 * declared type is applied when it is sent.
 */
import type { DriverParamDef } from "../../api/types";
import { takesAsColor } from "./colorForms";
import { normalizeOptionList } from "./paramOptions";
import { hasInvalidParams, hasMissingRequiredParams } from "./paramValidation";
import { valueText } from "./booleanWords";
import { usableNumber } from "./usableNumber";
import { isNumericType } from "./valueTypeTraits";

export type CommandParamDefs = Record<string, Partial<DriverParamDef>>;

/**
 * What the form starts with when a command is chosen.
 *
 * By default a parameter starts at the value its driver declares, and
 * otherwise EMPTY: a form that sends to real hardware over a connection it
 * opened itself (the Driver Builder's Test tab, a device audit) must not put a
 * value in the form nobody picked. An unchosen required parameter is supposed
 * to stop the send.
 *
 * `fillChoices` is the device page's form, which fills in the choices: an
 * enum starts on its declared default, else on its first option, and a flag
 * on its default, else off. A required enum with no default still starts
 * empty, so a choice the driver left to the person is never made for them.
 * Anything else starts empty.
 */
export function seedCommandParams(
  params: CommandParamDefs,
  opts: { fillChoices?: boolean } = {},
): Record<string, string> {
  const seeded: Record<string, string> = {};
  for (const [name, def] of Object.entries(params)) {
    const declared = def.default !== undefined && def.default !== null ? String(def.default) : "";
    if (opts.fillChoices) {
      const options = Array.isArray(def.values) ? normalizeOptionList(def.values) : [];
      if (def.type === "enum") {
        if (options.some((o) => o.value === declared)) seeded[name] = declared;
        else if (def.required || options.length === 0) seeded[name] = "";
        else seeded[name] = options[0].value;
      } else if (def.type === "boolean") {
        seeded[name] = declared === "true" ? "true" : "false";
      } else {
        seeded[name] = "";
      }
    } else {
      seeded[name] = declared;
    }
  }
  return seeded;
}

/** One box's text as the value sent for it; undefined when nothing is. */
function postedValue(def: Partial<DriverParamDef>, text: string): unknown {
  // A file goes up on its own (api/commandFileClient.ts); the form holds only
  // its name.
  if (def.type === "file") return undefined;
  if (def.type === "boolean") return text === "true";
  if (!isNumericType(def.type) || takesAsColor(def, text.trim())) return text;
  return usableNumber(text) ?? undefined;
}

/**
 * The values to send, each as its declared type: a whole number, a number, a
 * flag. An empty field is left out, and so is a number that does not parse
 * (the form's own check has already said so). A number is read by
 * `usableNumber`, as the form's check (`validateParam`) and the server read
 * it, so what passed is what is sent: `1e3` is a thousand, not 1, and `0x10`
 * is not a number. A value with no declaration is sent as typed, and so is a
 * color code for a parameter that declares a color: the server converts it.
 */
export function coerceCommandParams(
  params: CommandParamDefs,
  values: Record<string, string>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [name, val] of Object.entries(values)) {
    const posted = val === "" ? undefined : postedValue(params[name] ?? {}, val);
    if (posted !== undefined) out[name] = posted;
  }
  return out;
}

/** True while the form cannot send: a value is out of range or the wrong
 *  shape, or a required one is empty. Each field says which. */
export function commandParamsBlocked(
  params: CommandParamDefs,
  values: Record<string, string>,
): boolean {
  return hasInvalidParams(params, values) || hasMissingRequiredParams(params, values);
}

/** What the device page says once a command has gone out: that it was sent,
 *  and the device's answer when the driver hands one back. A short answer is
 *  in the line; a structured one comes back as `detail`, shown below it. */
export function commandResultText(
  label: string,
  response: { result?: unknown } | null | undefined,
): { text: string; detail?: string } {
  const result = response?.result;
  if (result === true || result === null || result === undefined) {
    return { text: `${label} sent.` };
  }
  if (typeof result === "object") {
    return {
      text: `${label} sent. The device answered:`,
      detail: JSON.stringify(result, null, 2),
    };
  }
  return { text: `${label} sent. The device answered: ${valueText(result)}` };
}
