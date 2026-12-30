/** A state variable's color row, on the driver's own variables and on a child
 *  type's: a whole color on a text variable, the light's brightness on a
 *  number, and nothing on a type that holds neither. */

import type { DriverStateVarDef } from "../../api/types";
import { isNumericType } from "../shared/valueTypeTraits";
import { ColorFormSelect } from "./ColorFormSelect";
import { VariableMeaningRow } from "./VariableMeaningRow";
import { colorRangeNeeded, readingColorChoices, type ColorForm } from "./colorFormChoices";

interface VariableColorFieldProps {
  name: string;
  variable: Pick<DriverStateVarDef, "type" | "color_form" | "min" | "max">;
  onChange: (form: ColorForm | undefined) => void;
}

const HELP = {
  text: "If the device reports a color here, choose how it writes one. A Color Picker on a panel can then show it.",
  number: "If this is how bright a light is, choose Brightness. A Color Picker's brightness bar can then follow it.",
};

export function VariableColorField({ name, variable, onChange }: VariableColorFieldProps) {
  const type = variable.type ?? "string";
  const choices = readingColorChoices(type);
  if (choices.length === 0) return null;
  const needed = colorRangeNeeded(variable);
  return (
    <VariableMeaningRow
      control={
        <ColorFormSelect
          value={variable.color_form}
          choices={choices}
          onChange={onChange}
          title="Whether this variable holds a color, or a light's brightness"
          testId={`variable-color-${name}`}
        />
      }
      help={needed ?? HELP[isNumericType(type) ? "number" : "text"]}
      warning={Boolean(needed)}
    />
  );
}
