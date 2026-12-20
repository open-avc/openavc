/** The code-set an IR code-set driver ships (`default_config.ir_codes`): each
 *  code a command every device of the driver gets, which a device's own code
 *  of the same name replaces. The edits the Builder's IR Codes list makes,
 *  each returning the draft's next `default_config`; a code keeps every key
 *  the list does not show. */

import type { DriverDefinition } from "../../api/types";
import { checkSettingRename, sanitizeSettingKey } from "./deviceSettingsHelpers";
import type { RenameResult } from "./IdRenameInput";

type DefaultConfig = NonNullable<DriverDefinition["default_config"]>;
export type ShippedIrCodes = NonNullable<DefaultConfig["ir_codes"]>;
export type ShippedIrCode = ShippedIrCodes[string];

export function shippedIrCodes(draft: DriverDefinition): ShippedIrCodes {
  return draft.default_config?.ir_codes ?? {};
}

/** `default_config` holding `codes`, or without `ir_codes` when there are none. */
export function withShippedIrCodes(draft: DriverDefinition, codes: ShippedIrCodes): DefaultConfig {
  const { ir_codes: _old, ...rest } = draft.default_config ?? {};
  return Object.keys(codes).length ? { ...rest, ir_codes: codes } : rest;
}

/** The name a new code takes: `code_1`, else the next number free. */
export function nextIrCodeName(codes: ShippedIrCodes): string {
  let n = Object.keys(codes).length + 1;
  while (`code_${n}` in codes) n += 1;
  return `code_${n}`;
}

export function addIrCode(draft: DriverDefinition): DefaultConfig {
  const codes = shippedIrCodes(draft);
  return withShippedIrCodes(draft, { ...codes, [nextIrCodeName(codes)]: { pronto: "" } });
}

export function removeIrCode(draft: DriverDefinition, name: string): DefaultConfig {
  const { [name]: _gone, ...rest } = shippedIrCodes(draft);
  return withShippedIrCodes(draft, rest);
}

export function updateIrCode(draft: DriverDefinition, name: string, code: ShippedIrCode): DefaultConfig {
  return withShippedIrCodes(draft, { ...shippedIrCodes(draft), [name]: code });
}

/** A code renamed in place, keeping the list's order; refused when the name
 *  is empty or another code has it. */
export function renameIrCode(
  draft: DriverDefinition,
  oldName: string,
  raw: string,
): { result: RenameResult; defaultConfig?: DefaultConfig } {
  const codes = shippedIrCodes(draft);
  const cleaned = sanitizeIrCodeName(raw);
  const result = checkSettingRename(cleaned, oldName, Object.keys(codes));
  if (!result.ok || cleaned === oldName) return { result };
  const next: ShippedIrCodes = {};
  for (const [name, code] of Object.entries(codes)) next[name === oldName ? cleaned : name] = code;
  return { result, defaultConfig: withShippedIrCodes(draft, next) };
}

/** A code's name is a command's: lower case letters, digits and underscores. */
export function sanitizeIrCodeName(raw: string): string {
  return sanitizeSettingKey(raw);
}
