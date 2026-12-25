/** Whether a state variable's value reads *** outside the system because of its
 *  name: in OpenAVC Cloud, the AI assistant's view, a problem report and the
 *  log. `secret: false` on the variable shows it. Mirrors `named_secret_state`
 *  in openavc/utils/secret_exits.py, whose name lists are generated into
 *  types.gen.ts; both run tests/fixtures/masked_state_name_cases.json. */

import { MASKED_STATE_NAMES, MASKED_STATE_NAME_PARTS } from "../../api/types.gen";

export function maskedByName(name: string): boolean {
  const lower = name.toLowerCase();
  return MASKED_STATE_NAMES.has(lower) || MASKED_STATE_NAME_PARTS.some((part) => lower.includes(part));
}

/** Whether the Driver Builder offers the mark on a variable: its name is
 *  masked and its type holds text or a number (a yes/no always shows), or the
 *  driver already says it, so it can be taken off. */
export function offersNotSecret(name: string, variable: { type?: string; secret?: boolean }): boolean {
  if (variable.secret !== undefined) return true;
  return maskedByName(name) && variable.type !== "boolean";
}
