/**
 * The box a device setting's value is entered in, on the device page's
 * Device Settings and in the Device Setup dialog: Yes / No for a switch, the
 * declared choices for a choice, else a text, number or password box. A
 * number box carries the setting's range (its placeholder says it) and whole
 * steps for an integer, a text box the setting's format, and a login is a
 * password box the browser does not fill. On the device page the box is
 * edited in place: focused, Enter saves and Escape cancels.
 */
import type { CSSProperties, ReactNode } from "react";
import { BooleanOptions } from "./BooleanOptions";
import { normalizeOptionList } from "./paramOptions";
import type { SettingRule } from "./settingValue";
import { isNumericType } from "./valueTypeTraits";

export type SettingBoxProps = {
  def: SettingRule | undefined;
  /** A login: a password box the browser does not fill. */
  secret: boolean;
  value: string;
  onChange: (value: string) => void;
  /** Each box's style; a text box also takes `textWidth`. */
  style: CSSProperties;
  textWidth?: number | string;
  /** Edited in place: focused, Enter saves and Escape cancels. */
  inPlace?: { onSave: () => void; onCancel: () => void };
};

export function SettingBox(props: SettingBoxProps) {
  const fieldType = String(props.def?.type ?? "string");
  const values = props.def?.values;
  if (fieldType === "boolean") return <SettingSelect {...props}><BooleanOptions /></SettingSelect>;
  if (fieldType === "enum" && Array.isArray(values)) {
    return (
      <SettingSelect {...props}>
        {normalizeOptionList(values).map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </SettingSelect>
    );
  }
  return <SettingTextBox {...props} fieldType={fieldType} />;
}

function SettingSelect({ value, onChange, style, children }: SettingBoxProps & { children: ReactNode }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} style={style}>
      {children}
    </select>
  );
}

/** What a text box carries for the setting's type: a number box its range
 *  and steps, a text box its format, a login the password box's. */
function boxAttributes(def: SettingRule | undefined, fieldType: string, secret: boolean) {
  return {
    type: secret ? "password" : isNumericType(fieldType) ? "number" : "text",
    autoComplete: secret ? "new-password" : "off",
    pattern: fieldType === "string" && typeof def?.regex === "string" ? def.regex : undefined,
    ...(isNumericType(fieldType) ? numberAttributes(def, fieldType) : {}),
  };
}

/** A number box's range (its placeholder says it), and whole steps for an
 *  integer. */
function numberAttributes(def: SettingRule | undefined, fieldType: string) {
  const min = def?.min as number | undefined;
  const max = def?.max as number | undefined;
  return {
    min,
    max,
    step: fieldType === "integer" ? 1 : undefined,
    placeholder: min !== undefined && max !== undefined ? `${min}-${max}` : undefined,
  };
}

function SettingTextBox({ def, secret, value, onChange, style, textWidth, inPlace, fieldType }: SettingBoxProps & { fieldType: string }) {
  return (
    <input
      value={value}
      onChange={(e) => onChange(e.target.value)}
      {...boxAttributes(def, fieldType, secret)}
      style={{ ...style, width: textWidth ?? style.width }}
      autoFocus={inPlace !== undefined}
      onKeyDown={inPlace && ((e) => {
        if (e.key === "Enter") inPlace.onSave();
        if (e.key === "Escape") inPlace.onCancel();
      })}
    />
  );
}
