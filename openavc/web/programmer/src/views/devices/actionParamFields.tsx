import type { ActionParam, DriverParamDef } from "../../api/types";
import { ParamInput } from "../../components/shared/ParamInput";
import { normalizeOptionList } from "../../components/shared/paramOptions";
import { paramLabel } from "../../components/shared/paramLabel";
import { paramLeftBlank } from "../../components/shared/paramValidation";
import { isSecretSetting } from "../../components/shared/secretSetting";
import { usableNumber } from "../../components/shared/usableNumber";
import { isNumericType } from "../../components/shared/valueTypeTraits";
import { RequiredMark } from "../../components/shared/RequiredMark";

/** Default string value to seed param `name`'s field with. */
export function defaultFor(def: ActionParam, name: string): string {
  // Never pre-fill a password/secret field — it must always start blank.
  if (isSecretSetting(name, def)) return "";
  if (def.default !== undefined && def.default !== null) return String(def.default);
  if (def.type === "enum" && def.values && def.values.length > 0 && def.required) {
    // Seed the wire value of the first option (values may be {value, label}).
    return normalizeOptionList(def.values)[0]?.value ?? "";
  }
  if (def.type === "boolean") return "false";
  return "";
}

/** Seed a values map (name -> string) from a param schema. */
export function seedParamValues(
  params: Record<string, ActionParam>,
): Record<string, string> {
  const seed: Record<string, string> = {};
  for (const [name, def] of Object.entries(params)) seed[name] = defaultFor(def, name);
  return seed;
}

/** Coerce a string field value to the param's declared type. A number is
 *  read as the Send Command form and the server read it (`usableNumber`),
 *  and text that is not one is sent as typed for the server to refuse. */
export function coerceParam(value: string, type?: string): unknown {
  if (isNumericType(type)) {
    const n = usableNumber(value);
    return n === null ? value : n;
  }
  if (type === "boolean") return value === "true";
  return value;
}

/** Build the params object to send: coerce by type, drop empty optionals. */
export function buildParams(
  params: Record<string, ActionParam>,
  values: Record<string, string>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [name, def] of Object.entries(params)) {
    if (def.type === "file") continue;
    const raw = values[name] ?? "";
    if (raw === "" && !def.required) continue;
    out[name] = coerceParam(raw, def.type);
  }
  return out;
}

/** True when a required field is still blank (`paramLeftBlank`: spaces
 *  count under `trim: false`). A file is its picker's to hold. */
export function hasMissingRequired(
  params: Record<string, ActionParam>,
  values: Record<string, string>,
): boolean {
  return Object.keys(params).some(
    (k) => params[k].type !== "file" && params[k].required && paramLeftBlank(params[k], values[k] ?? ""),
  );
}

/** Renders the input fields for an action's params (enum / boolean / number /
 *  text / password), mirroring the Send Command param form. */
export function ActionParamFields({
  params,
  values,
  onChange,
  deviceId,
  files = {},
  onFileChange,
}: {
  params: Record<string, ActionParam>;
  values: Record<string, string>;
  onChange: (name: string, value: string) => void;
  /** Enables child_id dropdowns for action params that reference a child type. */
  deviceId?: string;
  files?: Record<string, File | null>;
  onFileChange?: (name: string, file: File | null) => void;
}) {
  return (
    <>
      {Object.keys(params).map((name) => {
        const def = params[name];
        const label = paramLabel(name, def as Partial<DriverParamDef>);
        const current = values[name] ?? "";
        return (
          <div key={name} style={{ marginBottom: "var(--space-md)" }}>
            <label
              style={{
                display: "block",
                fontSize: "var(--font-size-sm)",
                color: "var(--text-secondary)",
                marginBottom: 4,
              }}
            >
              {label}
              {def.required && <RequiredMark />}
            </label>
            <ParamInput
              name={name}
              def={def as Partial<DriverParamDef>}
              value={current}
              onChange={(val) => onChange(name, val)}
              deviceId={deviceId}
              values={values}
              params={params as Record<string, Partial<DriverParamDef>>}
              placeholder={label}
              style={{ width: "100%" }}
              file={files[name] ?? null}
              onFile={onFileChange ? (file) => onFileChange(name, file) : undefined}
            />
            {def.help && (
              <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 2 }}>
                {def.help}
              </div>
            )}
          </div>
        );
      })}
    </>
  );
}
