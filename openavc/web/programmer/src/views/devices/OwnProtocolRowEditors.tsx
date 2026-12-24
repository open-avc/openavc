/**
 * One row of the Commands & Responses editor (InlineProtocolEditor): a
 * command or a reply rule as the form edits it, each the server's reasons
 * the device cannot use it under it; a row the form cannot show (a reply
 * written in the driver format, a row the server cannot read) is shown as
 * written, kept by Save, and can be removed.
 */
import { AlertCircle, Trash2 } from "lucide-react";
import { CopyButton } from "../../components/shared/CopyButton";
import { MAPPING_TYPE_OPTIONS } from "../../components/shared/valueTypeTraits";
import { type CommandRow, type RespMode, type ResponseRow, slugify } from "./ownProtocolRows";

const HTTP_METHODS = ["GET", "POST", "PUT", "DELETE"];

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

const mono: React.CSSProperties = { ...inputStyle, fontFamily: "var(--font-mono)" };

function RemoveButton({ title, onRemove }: { title: string; onRemove: () => void }) {
  return (
    <button
      onClick={onRemove}
      style={{ ...iconBtn, background: "transparent", border: "none", color: "var(--text-muted)" }}
      title={title}
    >
      <Trash2 size={14} />
    </button>
  );
}

/** One labelled cell of a row. */
function Cell({ label, style, children }: { label: React.ReactNode; style?: React.CSSProperties; children: React.ReactNode }) {
  return (
    <div style={style}>
      <div style={cellLabel}>{label}</div>
      {children}
    </div>
  );
}

/** A text box in a cell. */
function TextCell({
  label, value, onChange, placeholder, style, inputStyle: boxStyle = mono, title,
}: {
  label: React.ReactNode;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  style?: React.CSSProperties;
  inputStyle?: React.CSSProperties;
  title?: string;
}) {
  return (
    <Cell label={label} style={style}>
      <input value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} title={title} style={boxStyle} />
    </Cell>
  );
}

/** A row the form cannot show, as written; Save keeps it. */
function KeptRow({ title, written, onRemove }: { title: string; written: unknown; onRemove: () => void }) {
  const shown = typeof written === "string" ? written : JSON.stringify(written);
  return (
    <div data-testid="own-protocol-kept-row" style={{ display: "flex", gap: "var(--space-sm)", alignItems: "end" }}>
      <Cell label={title} style={{ flex: 1, minWidth: 0 }}>
        <code
          title={shown}
          style={{ display: "block", fontSize: 12, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}
        >
          {shown}
        </code>
      </Cell>
      <RemoveButton title="Remove" onRemove={onRemove} />
    </div>
  );
}

type CommandProps = { row: CommandRow; onChange: (patch: Partial<CommandRow>) => void };

/** An HTTP command's method, path and body. */
function RequestCells({ row: r, onChange }: CommandProps) {
  return (
    <>
      <Cell label="Method">
        <select value={r.method} onChange={(e) => onChange({ method: e.target.value })} style={inputStyle}>
          {HTTP_METHODS.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>
      </Cell>
      <TextCell label="Path" value={r.path} onChange={(path) => onChange({ path })} placeholder="/api/power" />
      <TextCell label="Body (optional)" value={r.body} onChange={(body) => onChange({ body })} placeholder={'{"power":"on"}'} />
    </>
  );
}

/** A line-protocol command's id and the text it sends. */
function LineCells({ row: r, onChange }: CommandProps) {
  const idLabel = (
    <>
      ID{" "}
      {r.name && <CopyButton value={r.name} size={10} title="Copy command id (for macros / scripts)" />}
    </>
  );
  return (
    <>
      <TextCell label={idLabel} value={r.name} onChange={(name) => onChange({ name: slugify(name) })} placeholder="power_on" />
      <TextCell
        label="Send"
        value={r.send}
        onChange={(send) => onChange({ send })}
        placeholder="PWR ON   (use {level} for a value)"
        title={
          "Sent as text; the line ending is added automatically. " +
          "Use {name} for a value to fill in when sending. For a raw " +
          "byte use \\xHH (e.g. \\x1B for ESC); \\r \\n \\t also work."
        }
      />
    </>
  );
}

function CommandForm({ row: r, isHttp, onChange, onRemove }: CommandProps & { isHttp: boolean; onRemove: () => void }) {
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: isHttp ? "1.2fr 0.8fr 1.5fr 1.5fr auto auto" : "1fr 1.4fr 1.6fr auto auto",
        gap: "var(--space-sm)",
        alignItems: "end",
      }}
    >
      <Cell label="Label">
        <input
          value={r.label}
          onChange={(e) => onChange({ label: e.target.value })}
          onBlur={() => {
            if (!r.name && r.label) onChange({ name: slugify(r.label) });
          }}
          placeholder="Power On"
          style={inputStyle}
        />
      </Cell>
      {isHttp ? <RequestCells row={r} onChange={onChange} /> : <LineCells row={r} onChange={onChange} />}
      <Cell label="Poll" style={{ textAlign: "center" }}>
        <input
          type="checkbox"
          checked={r.poll}
          onChange={(e) => onChange({ poll: e.target.checked })}
          title="Send this command repeatedly on the device's poll interval (for status queries)"
          style={{ marginBottom: 8 }}
        />
      </Cell>
      <RemoveButton title="Remove command" onRemove={onRemove} />
    </div>
  );
}

export function CommandRowEditor({
  row: r,
  isHttp,
  onChange,
  onRemove,
}: CommandProps & { isHttp: boolean; onRemove: () => void }) {
  const kept = r.source !== null && r.source.form === null;
  return (
    <div>
      {kept ? (
        <KeptRow title={`${r.name}: written by hand. Save keeps it as it is.`} written={r.source?.written} onRemove={onRemove} />
      ) : (
        <CommandForm row={r} isHttp={isHttp} onChange={onChange} onRemove={onRemove} />
      )}
      <RowProblems problems={r.problems} />
    </div>
  );
}

type ResponseProps = { row: ResponseRow; onChange: (patch: Partial<ResponseRow>) => void };

/** What a reply in the row's mode is matched by. */
function MatchCells({ row: r, onChange }: ResponseProps) {
  switch (r.mode) {
    case "contains":
      return <TextCell label="this text" value={r.text} onChange={(text) => onChange({ text })} placeholder="PWR ON" style={{ flex: "1 1 140px" }} />;
    case "prefix_number":
    case "prefix_text":
      return <TextCell label="after this prefix" value={r.prefix} onChange={(prefix) => onChange({ prefix })} placeholder="VOL=" style={{ flex: "1 1 140px" }} />;
    case "regex":
      return (
        <>
          <TextCell label="this pattern (regex)" value={r.pattern} onChange={(pattern) => onChange({ pattern })} placeholder="PWR (ON|OFF)" style={{ flex: "1 1 160px" }} />
          <Cell label="group" style={{ width: 64 }}>
            <input
              type="number"
              min={0}
              value={String(r.group ?? "")}
              onChange={(e) => onChange({ group: Number(e.target.value) })}
              style={inputStyle}
            />
          </Cell>
        </>
      );
    case "json":
      return <TextCell label="JSON field" value={r.field} onChange={(field) => onChange({ field })} placeholder="status.power" style={{ flex: "1 1 160px" }} />;
    default:
      return null;
  }
}

/** The variable the reply sets, and to what. */
function TargetCells({ row: r, onChange }: ResponseProps) {
  return (
    <>
      <TextCell label="set variable" value={r.state} onChange={(state) => onChange({ state })} placeholder="power" style={{ flex: "1 1 120px" }} />
      {r.mode === "contains" && (
        <TextCell label="to value" value={String(r.value ?? "")} onChange={(value) => onChange({ value })} placeholder="on" style={{ flex: "1 1 100px" }} inputStyle={inputStyle} />
      )}
      {r.mode !== "prefix_text" && (
        <Cell label="type" style={{ width: 110 }}>
          <select value={r.type} onChange={(e) => onChange({ type: e.target.value })} style={inputStyle}>
            {MAPPING_TYPE_OPTIONS.map(({ value, label }) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </Cell>
      )}
    </>
  );
}

function ResponseForm({ row: r, onChange, onRemove }: ResponseProps & { onRemove: () => void }) {
  return (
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
      <Cell label="When a reply…" style={{ minWidth: 150 }}>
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
      </Cell>
      <MatchCells row={r} onChange={onChange} />
      <div style={{ width: 16, textAlign: "center", color: "var(--text-muted)", paddingBottom: 6 }}>→</div>
      <TargetCells row={r} onChange={onChange} />
      <RemoveButton title="Remove response" onRemove={onRemove} />
    </div>
  );
}

export function ResponseRowEditor({ row: r, onChange, onRemove }: ResponseProps & { onRemove: () => void }) {
  return (
    <div>
      {r.mode === null ? (
        <KeptRow title="Written by hand. Save keeps it as it is." written={r.source?.written} onRemove={onRemove} />
      ) : (
        <ResponseForm row={r} onChange={onChange} onRemove={onRemove} />
      )}
      <RowProblems problems={r.problems} />
    </div>
  );
}
