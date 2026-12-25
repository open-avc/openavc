/** What a state variable's value is, on the driver's own variables and on a
 *  child type's: a color, and not a password. Each row shows only where it can
 *  apply. */

import type { DriverStateVarDef } from "../../api/types";
import { VariableColorField } from "./VariableColorField";
import { VariableSecretField } from "./VariableSecretField";

interface VariableMeaningFieldsProps {
  name: string;
  variable: Pick<DriverStateVarDef, "type" | "color_form" | "secret" | "min" | "max">;
  onChange: (field: "color_form" | "secret", value: unknown) => void;
}

export function VariableMeaningFields({ name, variable, onChange }: VariableMeaningFieldsProps) {
  return (
    <>
      <VariableColorField name={name} variable={variable} onChange={(form) => onChange("color_form", form)} />
      <VariableSecretField name={name} variable={variable} onChange={(secret) => onChange("secret", secret)} />
    </>
  );
}
