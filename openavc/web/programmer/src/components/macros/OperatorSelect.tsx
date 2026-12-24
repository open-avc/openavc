import type { CSSProperties } from "react";
import { CONDITION_WORDS, operatorPicker } from "./operatorChoices";

/** The dropdown that picks a condition's operator, in the words every
 *  condition uses. `operator` is the one stored, shown as operatorPicker
 *  reads it. */
export function OperatorSelect({ operator, onPick, disabled = false, style }: {
  operator: unknown;
  onPick: (operator: string) => void;
  disabled?: boolean;
  style?: CSSProperties;
}) {
  const picker = operatorPicker(operator, CONDITION_WORDS);
  return (
    <select
      aria-label="Operator"
      value={picker.value}
      disabled={disabled}
      onChange={(e) => onPick(e.target.value)}
      style={style}
    >
      {picker.choices.map((op) => (
        <option key={op.value} value={op.value}>{op.label}</option>
      ))}
    </select>
  );
}
