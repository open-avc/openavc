/** A state variable's "not a password" box, on the driver's own variables and
 *  on a child type's. Shown for a variable whose name hides its value. */

import type { DriverStateVarDef } from "../../api/types";
import { VariableMeaningRow } from "./VariableMeaningRow";
import { offersNotSecret } from "./maskedReading";

interface VariableSecretFieldProps {
  name: string;
  variable: Pick<DriverStateVarDef, "type" | "secret">;
  onChange: (secret: false | undefined) => void;
}

const HELP = {
  hidden:
    "OpenAVC Cloud, the AI assistant and problem reports show this value as *** because of its name. " +
    "Check this if it is only an ID or a status.",
  shown:
    "OpenAVC Cloud, the AI assistant and problem reports show this value. " +
    "Clear this if it can sign in to something.",
};

export function VariableSecretField({ name, variable, onChange }: VariableSecretFieldProps) {
  if (!offersNotSecret(name, variable)) return null;
  const shown = variable.secret === false;
  return (
    <VariableMeaningRow
      control={
        <label style={{ display: "flex", alignItems: "center", gap: "var(--space-xs)", fontSize: "var(--font-size-sm)" }}>
          <input
            type="checkbox"
            checked={shown}
            onChange={(e) => onChange(e.target.checked ? false : undefined)}
            data-testid={`variable-not-secret-${name}`}
          />
          Not a password or key
        </label>
      }
      help={shown ? HELP.shown : HELP.hidden}
    />
  );
}
