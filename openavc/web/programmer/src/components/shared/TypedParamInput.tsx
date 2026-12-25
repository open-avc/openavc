/** The box for a parameter with nothing to choose from: a color to pick where
 *  its driver declares one, else a number or text to type. */

import type { DriverParamDef } from "../../api/types";
import { InlineColorPicker } from "./InlineColorPicker";
import { valueText } from "./booleanWords";
import { holdsWholeColor, takesAsColor } from "./colorForms";
import { maskedInputType } from "./secretSetting";
import { isNumericType } from "./valueTypeTraits";

interface TypedParamInputProps {
  def: Partial<DriverParamDef>;
  /** The parameter's key, which can say it is a password. */
  name?: string;
  /** Its type and range, which a sibling's choice may supply. */
  type: string;
  min?: number;
  max?: number;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}

export function TypedParamInput({ def, name, type, min, max, value, onChange, placeholder }: TypedParamInputProps) {
  // One part of a color is a number to type, until it holds a whole color.
  if (holdsWholeColor(def) || takesAsColor(def, value)) {
    return <InlineColorPicker value={value} onChange={onChange} placeholder={valueText(def.default)} size="md" wide />;
  }
  const range = min !== undefined && max !== undefined ? `${min}-${max}` : undefined;
  return (
    <input
      type={maskedInputType(name, def, isNumericType(type) ? "number" : "text")}
      autoComplete="new-password"
      value={value}
      min={min}
      max={max}
      onChange={(e) => onChange(e.target.value)}
      placeholder={range ?? placeholder ?? ""}
      style={{ flex: 1 }}
    />
  );
}
