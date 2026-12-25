/** The choice of whether a parameter or a state variable holds a color, and
 *  how the device writes it. The UI Builder reads it: a Color Picker's command
 *  is filled in for the programmer, and its reading is offered as a color. */

import type { ColorChoice, ColorForm } from "./colorFormChoices";

interface ColorFormSelectProps {
  value: string | undefined;
  choices: ColorChoice[];
  onChange: (form: ColorForm | undefined) => void;
  title: string;
  testId: string;
}

export function ColorFormSelect({ value, choices, onChange, title, testId }: ColorFormSelectProps) {
  return (
    <select
      value={value ?? ""}
      onChange={(e) => onChange((e.target.value || undefined) as ColorForm | undefined)}
      title={title}
      aria-label="Color"
      data-testid={testId}
      style={{ width: "100%", fontSize: "var(--font-size-sm)" }}
    >
      <option value="">Not a color</option>
      {choices.map((choice) => (
        <option key={choice.value} value={choice.value}>{choice.label}</option>
      ))}
    </select>
  );
}
