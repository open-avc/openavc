/**
 * Rows of a label and a value, added to and removed from: a Dropdown's options,
 * a List's items, each with a live name of its own where it is given one.
 */
import { Plus, X } from "lucide-react";
import type { NameChoice } from "../../../api/liveNames";
import type { ProjectConfig, UIElement, UIElementOption } from "../../../api/types";
import { withRowName } from "../liveName";
import { LiveNamePicker, nameWords } from "./LiveNameRow";
import { useRowKeys } from "./rowKeys";
import { eachOnce, notTheOne, useNameChoices } from "./useNameChoices";

interface LabelValueRowsProps {
  element: UIElement;
  project: ProjectConfig;
  rows: UIElementOption[];
  onChange: (rows: UIElementOption[]) => void;
  title: string;
  /** A new row is named `<noun> N`, its value `<noun>_N`. */
  noun: string;
  emptyText: string;
}

const LINK: React.CSSProperties = {
  display: "flex", alignItems: "center", gap: 2, padding: "2px 6px", borderRadius: "var(--border-radius)", fontSize: 11, color: "var(--accent)",
};
const BOX: React.CSSProperties = { flex: 1, minWidth: 0, padding: "3px 6px", fontSize: 11 };
const NOTE: React.CSSProperties = { fontSize: 10, color: "var(--text-muted)", padding: "1px 0 2px 7px" };

export function LabelValueRows({ element, project, rows, onChange, title, noun, emptyText }: LabelValueRowsProps) {
  const rowKeys = useRowKeys(rows.length);
  const names = useNameChoices(element);
  const addRow = () => {
    onChange([...rows, { label: `${noun} ${rows.length + 1}`, value: `${noun.toLowerCase()}_${rows.length + 1}` }]);
  };
  const removeRow = (index: number) => {
    rowKeys.removeAt(index);
    onChange(rows.filter((_, i) => i !== index));
  };
  const setRow = (index: number, next: UIElementOption) => onChange(rows.map((row, i) => (i === index ? next : row)));
  const nameEach = () => onChange(rows.map((row, i) => withRowName(row, names.rows[i]?.key ?? row.label_key ?? "")));
  const canName = rows.some((row, i) => names.rows[i] && names.rows[i].key !== row.label_key);

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", marginBottom: "var(--space-xs)" }}>
        <label style={{ flex: 1, fontSize: "var(--font-size-sm)", color: "var(--text-secondary)" }}>{title}</label>
        {canName && <button onClick={nameEach} style={LINK}>Use live names</button>}
        <button onClick={addRow} style={LINK}>
          <Plus size={12} /> Add
        </button>
      </div>
      {rows.length === 0 && (
        <div style={{ fontSize: 11, color: "var(--text-muted)", padding: "var(--space-xs)" }}>
          {emptyText}
        </div>
      )}
      <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        {rows.map((row, i) => (
          <LabelValueRow
            key={rowKeys.keys[i]}
            row={row}
            project={project}
            own={names.rows[i] ?? null}
            offered={eachOnce([names.rows[i] ?? null, ...names.rows])}
            every={names.every}
            chosen={names.chosen[row.label_key ?? ""]}
            onChange={(next) => setRow(i, next)}
            onRemove={() => removeRow(i)}
          />
        ))}
      </div>
    </div>
  );
}

/** One row, and under it the live name it has. */
function LabelValueRow({ row, project, own, offered, every, chosen, onChange, onRemove }: {
  row: UIElementOption;
  project: ProjectConfig;
  /** The name of what this row sends. */
  own: NameChoice | null;
  offered: NameChoice[];
  every: NameChoice[];
  chosen: NameChoice | null | undefined;
  onChange: (row: UIElementOption) => void;
  onRemove: () => void;
}) {
  const key = row.label_key ?? "";
  const words = nameWords(key, chosen, project);
  const instead = notTheOne(key, eachOnce([own]));
  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
        <input value={row.label} onChange={(e) => onChange({ ...row, label: e.target.value })} placeholder="Label" style={BOX} />
        <LiveNamePicker
          value={key}
          words={words}
          offered={offered}
          every={every}
          off={`Off: always show \u201c${row.label || row.value}\u201d`}
          onChange={(next) => onChange(withRowName(row, next))}
          inRow
        />
        <input value={row.value} onChange={(e) => onChange({ ...row, value: e.target.value })} placeholder="Value" style={BOX} />
        <button onClick={onRemove} style={{ display: "flex", padding: 2, color: "var(--text-muted)" }}>
          <X size={12} />
        </button>
      </div>
      {key && <div style={NOTE}>Live name: {words}</div>}
      {instead && <div style={{ ...NOTE, color: "var(--color-warning)" }}>This row is {instead.words}.</div>}
    </div>
  );
}
