/**
 * One row of the Commands & Responses editor (InlineProtocolEditor): a
 * command or a reply rule as the form edits it, each the server's reasons
 * the device cannot use it under it; a row the form cannot show (a reply
 * written in the driver format, a row the server cannot read) is shown as
 * written, kept by Save, and can be removed.
 */
import { AlertCircle, Trash2 } from "lucide-react";
import { CopyButton } from "../../components/shared/CopyButton";
import { type CommandRow, type RespMode, type ResponseRow, slugify } from "./ownProtocolRows";

const HTTP_METHODS = ["GET", "POST", "PUT", "DELETE"];
const VALUE_TYPES = ["string", "integer", "number", "boolean"];

export const inputStyle: React.CSSProperties = {
  padding: "var(--space-xs) var(--space-sm)",
  fontSize: "var(--font-size-sm)",
  width: "100%",
  boxSizing: "border-box",
};
export const cellLabel: React.CSSProperties = {
  fontSize: 11,
  color: "var(--text-muted)",
  marginBottom: 2,
};
export const iconBtn: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: 4,
  padding: "var(--space-xs) var(--space-sm)",
  background: "var(--bg-hover)",
  color: "var(--text-secondary)",
  border: "1px solid var(--border-color)",
  borderRadius: "var(--border-radius)",
  cursor: "pointer",
  fontSize: "var(--font-size-sm)",
};

/** A reply's new mode; text after a prefix is always read as text. */
function modeChange(mode: RespMode): Partial<ResponseRow> {
  return mode === "prefix_text" ? { mode, type: "string" } : { mode };
}

/** Each reason the server gives that the device cannot use the row. */
export function RowProblems({ problems }: { problems: string[] }) {
  if (!problems.length) return null;
  return (
    <div data-testid="own-protocol-row-problems" style={{ color: "var(--danger, #d9534f)", fontSize: 11, marginTop: 4 }}>
      {problems.map((p) => (
        <div key={p} style={{ display: "flex", gap: 4, alignItems: "flex-start" }}>
          <AlertCircle size={12} style={{ flexShrink: 0, marginTop: 1 }} /> {p}
        </div>
      ))}
    </div>
  );
}

/** A row the form cannot show, as written; Save keeps it. */
function KeptRow({ title, written, onRemove }: { title: string; written: unknown; onRemove: () => void }) {
  const shown = typeof written === "string" ? written : JSON.stringify(written);
  return (
    <div data-testid="own-protocol-kept-row" style={{ display: "flex", gap: "var(--space-sm)", alignItems: "end" }}>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={cellLabel}>{title}</div>
        <code
          title={shown}
          style={{ display: "block", fontSize: 12, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
        >
          {shown}
        </code>
      </div>
      <button
        onClick={onRemove}
        style={{ ...iconBtn, background: "transparent", border: "none", color: "var(--text-muted)" }}
        title="Remove"
      >
        <Trash2 size={14} />
      </button>
    </div>
  );
}

export function CommandRowEditor({
  row: r,
  isHttp,
  onChange,
  onRemove,
}: {
  row: CommandRow;
  isHttp: boolean;
  onChange: (patch: Partial<CommandRow>) => void;
  onRemove: () => void;
}) {
  const kept = r.source !== null && r.source.form === null;
  return (
    <div>
      {kept ? (
        <KeptRow
          title={`${r.name}: written by hand. Save keeps it as it is.`}
          written={r.source?.written}
          onRemove={onRemove}
        />
      ) : (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: isHttp
                  ? "1.2fr 0.8fr 1.5fr 1.5fr auto auto"
                  : "1fr 1.4fr 1.6fr auto auto",
                gap: "var(--space-sm)",
                alignItems: "end",
              }}
            >
              <div>
                <div style={cellLabel}>Label</div>
                <input
                  value={r.label}
                  onChange={(e) => onChange({ label: e.target.value })}
                  onBlur={() => {
                    if (!r.name && r.label) onChange({ name: slugify(r.label) });
                  }}
                  placeholder="Power On"
                  style={inputStyle}
                />
              </div>
              {isHttp ? (
                <>
                  <div>
                    <div style={cellLabel}>Method</div>
                    <select
                      value={r.method}
                      onChange={(e) => onChange({ method: e.target.value })}
                      style={inputStyle}
                    >
                      {HTTP_METHODS.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <div style={cellLabel}>Path</div>
                    <input
                      value={r.path}
                      onChange={(e) => onChange({ path: e.target.value })}
                      placeholder="/api/power"
                      style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                    />
                  </div>
                  <div>
                    <div style={cellLabel}>Body (optional)</div>
                    <input
                      value={r.body}
                      onChange={(e) => onChange({ body: e.target.value })}
                      placeholder={'{"power":"on"}'}
                      style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                    />
                  </div>
                </>
              ) : (
                <>
                  <div>
                    <div style={cellLabel}>
                      ID{" "}
                      {r.name && (
                        <CopyButton value={r.name} size={10} title="Copy command id (for macros / scripts)" />
                      )}
                    </div>
                    <input
                      value={r.name}
                      onChange={(e) => onChange({ name: slugify(e.target.value) })}
                      placeholder="power_on"
                      style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                    />
                  </div>
                  <div>
                    <div style={cellLabel}>Send</div>
                    <input
                      value={r.send}
                      onChange={(e) => onChange({ send: e.target.value })}
                      placeholder="PWR ON   (use {level} for a value)"
                      title={
                        "Sent as text; the line ending is added automatically. " +
                        "Use {name} for a value to fill in when sending. For a raw " +
                        "byte use \\xHH (e.g. \\x1B for ESC); \\r \\n \\t also work."
                      }
                      style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                    />
                  </div>
                </>
              )}
              <div style={{ textAlign: "center" }}>
                <div style={cellLabel}>Poll</div>
                <input
                  type="checkbox"
                  checked={r.poll}
                  onChange={(e) => onChange({ poll: e.target.checked })}
                  title="Send this command repeatedly on the device's poll interval (for status queries)"
                  style={{ marginBottom: 8 }}
                />
              </div>
              <button
                onClick={() => onRemove()}
                style={{ ...iconBtn, background: "transparent", border: "none", color: "var(--text-muted)" }}
                title="Remove command"
              >
                <Trash2 size={14} />
              </button>
            </div>
      )}
      <RowProblems problems={r.problems} />
    </div>
  );
}

export function ResponseRowEditor({
  row: r,
  onChange,
  onRemove,
}: {
  row: ResponseRow;
  onChange: (patch: Partial<ResponseRow>) => void;
  onRemove: () => void;
}) {
  return (
    <div>
      {r.mode === null ? (
        <KeptRow title="Written by hand. Save keeps it as it is." written={r.source?.written} onRemove={onRemove} />
      ) : (
            <div
              style={{
                display: "flex",
                flexWrap: "wrap",
                gap: "var(--space-sm)",
                alignItems: "end",
                paddingBottom: "var(--space-sm)",
                borderBottom: "1px solid var(--border-color)",
              }}
            >
              <div style={{ minWidth: 150 }}>
                <div style={cellLabel}>When a reply…</div>
                <select
                  value={r.mode ?? "contains"}
                  onChange={(e) => onChange(modeChange(e.target.value as RespMode))}
                  style={inputStyle}
                >
                  <option value="contains">contains text</option>
                  <option value="prefix_number">has a number after</option>
                  <option value="prefix_text">has text after</option>
                  <option value="json">has a JSON field</option>
                  <option value="regex">matches (advanced)</option>
                </select>
              </div>

              {r.mode === "contains" && (
                <div style={{ flex: "1 1 140px" }}>
                  <div style={cellLabel}>this text</div>
                  <input
                    value={r.text}
                    onChange={(e) => onChange({ text: e.target.value })}
                    placeholder="PWR ON"
                    style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                  />
                </div>
              )}
              {(r.mode === "prefix_number" || r.mode === "prefix_text") && (
                <div style={{ flex: "1 1 140px" }}>
                  <div style={cellLabel}>after this prefix</div>
                  <input
                    value={r.prefix}
                    onChange={(e) => onChange({ prefix: e.target.value })}
                    placeholder="VOL="
                    style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                  />
                </div>
              )}
              {r.mode === "regex" && (
                <>
                  <div style={{ flex: "1 1 160px" }}>
                    <div style={cellLabel}>this pattern (regex)</div>
                    <input
                      value={r.pattern}
                      onChange={(e) => onChange({ pattern: e.target.value })}
                      placeholder="PWR (ON|OFF)"
                      style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                    />
                  </div>
                  <div style={{ width: 64 }}>
                    <div style={cellLabel}>group</div>
                    <input
                      type="number"
                      min={0}
                      value={String(r.group ?? "")}
                      onChange={(e) => onChange({ group: Number(e.target.value) })}
                      style={inputStyle}
                    />
                  </div>
                </>
              )}
              {r.mode === "json" && (
                <div style={{ flex: "1 1 160px" }}>
                  <div style={cellLabel}>JSON field</div>
                  <input
                    value={r.field}
                    onChange={(e) => onChange({ field: e.target.value })}
                    placeholder="status.power"
                    style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                  />
                </div>
              )}

              <div style={{ width: 16, textAlign: "center", color: "var(--text-muted)", paddingBottom: 6 }}>
                →
              </div>
              <div style={{ flex: "1 1 120px" }}>
                <div style={cellLabel}>set variable</div>
                <input
                  value={r.state}
                  onChange={(e) => onChange({ state: e.target.value })}
                  placeholder="power"
                  style={{ ...inputStyle, fontFamily: "var(--font-mono)" }}
                />
              </div>
              {r.mode === "contains" && (
                <div style={{ flex: "1 1 100px" }}>
                  <div style={cellLabel}>to value</div>
                  <input
                    value={String(r.value ?? "")}
                    onChange={(e) => onChange({ value: e.target.value })}
                    placeholder="on"
                    style={inputStyle}
                  />
                </div>
              )}
              {r.mode !== "prefix_text" && (
                <div style={{ width: 110 }}>
                  <div style={cellLabel}>type</div>
                  <select
                    value={r.type}
                    onChange={(e) => onChange({ type: e.target.value })}
                    style={inputStyle}
                  >
                    {VALUE_TYPES.map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <button
                onClick={() => onRemove()}
                style={{ ...iconBtn, background: "transparent", border: "none", color: "var(--text-muted)" }}
                title="Remove response"
              >
                <Trash2 size={14} />
              </button>
            </div>
      )}
      <RowProblems problems={r.problems} />
    </div>
  );
}
