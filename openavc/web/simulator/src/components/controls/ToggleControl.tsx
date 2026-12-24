import type { ToggleControlDef } from "../../store/controls.gen";

interface Props {
  control: ToggleControlDef;
  state: Record<string, unknown>;
  onStateChange: (key: string, value: unknown) => void;
}

/** Whether the key holds the toggle's on value, compared as text the way a
 *  select's options are. With no on value declared, any value but an empty
 *  one, zero, false or the declared off value is on. */
function isOn({ on_value, off_value }: ToggleControlDef, value: unknown): boolean {
  if (on_value !== undefined) return String(value) === String(on_value);
  if (off_value !== undefined && String(value) === String(off_value)) return false;
  return Boolean(value);
}

export function ToggleControl({ control, state, onStateChange }: Props) {
  const active = isOn(control, state[control.key]);
  const { on_value = true, off_value = false } = control;

  return (
    <button
      className={`ctrl-btn ${active ? "active" : ""}`}
      onClick={() => onStateChange(control.key, active ? off_value : on_value)}
    >
      {active ? `${control.label}: ON` : `${control.label}: OFF`}
    </button>
  );
}
