/** Key/value rows the author names themselves.
 *  Used where nothing declares the names: an emitted event's payload, and a
 *  function that takes **kwargs. */

import { Plus, X } from "lucide-react";
import { ParamInput } from "../../shared/ParamInput";
import type { EventToken } from "./eventTokens";

interface NamedValueRowsProps {
  values: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  eventTokens?: EventToken[];
  keyPlaceholder: string;
  addLabel: string;
}

export function NamedValueRows({ values, onChange, eventTokens, keyPlaceholder, addLabel }: NamedValueRowsProps) {
  const entries = Object.entries(values);

  const rename = (from: string, to: string) => {
    // Rebuilt in order so a rename doesn't reshuffle the rows under the cursor.
    const next: Record<string, unknown> = {};
    for (const [k, v] of entries) next[k === from ? to : k] = v;
    onChange(next);
  };

  return (
    <div>
      {entries.map(([key, val]) => (
        <div key={key} style={{ display: "flex", alignItems: "center", gap: 3, marginBottom: 4 }}>
          <input
            value={key}
            onChange={(e) => rename(key, e.target.value)}
            placeholder={keyPlaceholder}
            style={{ width: 110, padding: "4px 6px", fontSize: "var(--font-size-sm)" }}
          />
          <ParamInput
            def={{}}
            value={String(val ?? "")}
            onChange={(v) => onChange({ ...values, [key]: v })}
            allowDynamic
            eventContext={eventTokens}
            placeholder="Value"
            style={{ flex: 1 }}
          />
          <button
            type="button"
            onClick={() => {
              const next = { ...values };
              delete next[key];
              onChange(next);
            }}
            title="Remove"
            style={{
              padding: "3px 6px", fontSize: 11, lineHeight: 1,
              background: "transparent", color: "var(--text-muted)",
              border: "1px solid var(--border-color)", borderRadius: "var(--border-radius)",
              cursor: "pointer", flexShrink: 0,
            }}
          >
            <X size={12} />
          </button>
        </div>
      ))}
      <button
        type="button"
        onClick={() => {
          let name = "value";
          let n = 2;
          while (name in values) name = `value${n++}`;
          onChange({ ...values, [name]: "" });
        }}
        style={{
          display: "flex", alignItems: "center", gap: 4, padding: "3px 8px",
          fontSize: 11, background: "transparent", color: "var(--text-secondary)",
          border: "1px dashed var(--border-color)", borderRadius: "var(--border-radius)",
          cursor: "pointer",
        }}
      >
        <Plus size={12} /> {addLabel}
      </button>
    </div>
  );
}
