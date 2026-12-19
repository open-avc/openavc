/**
 * THE mark for a field that must be filled in, after its label, in every
 * Programmer form: a red star. One mark rather than a style per form, so a
 * required field reads the same in Add Device, a macro step, a button's
 * action, a command and a plugin's settings. The star is drawn only: it is
 * hidden from screen readers, so a form that must be heard says "required" on
 * the field itself (`aria-required`), as Add Device does.
 */
export function RequiredMark() {
  return (
    <span aria-hidden="true" title="Required" style={{ color: "var(--color-error)", marginLeft: 2 }}>
      *
    </span>
  );
}
