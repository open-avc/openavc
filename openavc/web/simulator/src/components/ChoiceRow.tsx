/** An enum property: a select of the values the driver declared, each shown
 *  by its label when it has one; a value the device holds outside them is
 *  kept as the first option. */
export function ChoiceRow({ label, values, labels, value, onChange }: {
  label: string;
  values: string[];
  labels?: Record<string, string>;
  value: unknown;
  onChange: (value: unknown) => void;
}) {
  const current = String(value ?? "");
  return (
    <div className="state-row">
      <span className="state-key" style={{ paddingLeft: 10 }} title={label}>{label}</span>
      <select value={current} onChange={(e) => onChange(e.target.value)} aria-label={label}>
        {!values.includes(current) && <option value={current}>{current}</option>}
        {values.map((v) => <option key={v} value={v}>{labels?.[v] ?? v}</option>)}
      </select>
    </div>
  );
}
