/** The rows of the state key picker (`VariableKeyPicker.tsx`) that a control's
 *  own values take, and what the closed picker says. No React. */

import { saidName } from "./notConnected";
import type { EventToken } from "../ui-builder/BindingEditor/eventTokens";

export interface KeyEntry {
  key: string;
  label: string;
  type?: string;
  group: string;
  groupDesc: string;
  deviceName?: string;
  description?: string;
  /** What the value would be for one real use of the control. */
  example?: string | number;
}

const CONTROL_DESC = "The value the user just touched on this control.";
const CONTROL_EXAMPLE_DESC = "What the user just set on this control, with an example of each.";

/** What a closed picker says for the key it holds: a control's value that comes
 *  with an example has a name worth reading, and one of something that is not
 *  connected says so. Every other key is its own name. */
export function closedText(value: string, listed: KeyEntry[], placeholder: string): string {
  const entry = listed.find((e) => e.key === value);
  return entry?.example === undefined ? saidName(value) || placeholder : entry.label;
}

/** The row for a value the control itself hands over. */
export function controlRow({ key, label, example }: EventToken): KeyEntry {
  return { key, label, example, group: "control", groupDesc: example === undefined ? CONTROL_DESC : CONTROL_EXAMPLE_DESC };
}
