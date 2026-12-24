/**
 * Rows that edit one field of an element's `style`.
 *
 * A style edit is a new style object with that one field changed, the rest
 * kept as they were; a colour cleared is the field removed, so the theme's
 * colour shows again.
 */
import type { ComponentProps } from "react";
import { FollowsMark } from "../../shared/FollowsMark";
import { InlineColorPicker } from "../../shared/InlineColorPicker";
import { CheckboxRow, FieldRow, FieldUnit, type FieldProps } from "./FieldRow";
import { numOrUndefined } from "./numericField";
import { useThemeColour } from "./themeDrawn";

interface StyleRowProps extends FieldProps {
  field: string;
  label: string;
}

/** One colour in the element's style, cleared back to the theme's, which it
 *  shows while unset. */
export function StyleColorRow({ element, onChange, field, label }: StyleRowProps) {
  return (
    <FieldRow label={label}>
      <ThemeColorPicker field={field} size="md" clearable
        value={String(element.style?.[field] || "")}
        onChange={(v) => onChange({ style: { ...element.style, [field]: v || undefined } })}
      />
    </FieldRow>
  );
}

/**
 * A colour picker for one key of a control's style, showing the theme's colour
 * for it while the control has none of its own (`placeholder`, else the
 * theme's from `ThemeDrawnContext`) and, when that colour follows one of the
 * theme's colours, saying so.
 */
export function ThemeColorPicker({ field, ...picker }: ComponentProps<typeof InlineColorPicker> & { field: string }) {
  const theme = useThemeColour(field);
  const placeholder = picker.placeholder || theme.placeholder;
  const follows = !picker.value && placeholder ? theme.follows : undefined;
  return (
    <>
      <InlineColorPicker {...picker} placeholder={placeholder} />
      {follows && <FollowsMark label={follows} />}
    </>
  );
}

/**
 * One on/off setting in the element's style. `fallback` is what the panel does
 * while the field is unset, so the box shows what is drawn.
 */
export function StyleToggle({
  element,
  onChange,
  field,
  label,
  fallback,
  children,
}: StyleRowProps & { fallback: boolean; children: React.ReactNode }) {
  return (
    <CheckboxRow
      label={label}
      checked={(element.style?.[field] as boolean) ?? fallback}
      onToggle={(on) => onChange({ style: { ...element.style, [field]: on } })}
    >
      {children}
    </CheckboxRow>
  );
}

/**
 * One number in the element's style. Emptied, the field is removed and the
 * panel's own value applies, which the empty box shows greyed.
 */
export function StyleNumberRow({
  element,
  onChange,
  field,
  label,
  fallback,
  limits,
  unit,
}: StyleRowProps & {
  fallback: number;
  limits: { min: number; max: number; step?: number };
  unit?: string;
}) {
  return (
    <FieldRow label={label}>
      <input
        type="number"
        value={(element.style?.[field] as number) ?? ""}
        onChange={(e) => onChange({ style: { ...element.style, [field]: numOrUndefined(e.target.value) } })}
        placeholder={String(fallback)}
        min={limits.min} max={limits.max} step={limits.step} style={{ flex: 1 }}
      />
      {unit && <FieldUnit>{unit}</FieldUnit>}
    </FieldRow>
  );
}
