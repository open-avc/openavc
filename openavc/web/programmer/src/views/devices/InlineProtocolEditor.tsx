import { useState, useEffect, useMemo, useCallback } from "react";
import {
  Plus,
  Send,
  Save,
  Check,
  AlertCircle,
  ClipboardPaste,
} from "lucide-react";
import { useProjectStore, syncDeviceConfig } from "../../store/projectStore";
import * as api from "../../api/restClient";
import { parseApiError } from "../../api/errors";
import type { OwnProtocolRows } from "../../api/types";
import { CommandRowEditor, ResponseRowEditor, iconBtn, inputStyle } from "./OwnProtocolRowEditors";
import {
  type CommandRow,
  type ResponseRow,
  buildProtocol,
  newCommandRow,
  newResponseRow,
  rowsFromServer,
  slugify,
  withProblems,
} from "./ownProtocolRows";
import { useGuardedRead } from "./useGuardedRead";

/**
 * The Commands & Responses editor: a device's own commands and reply rules,
 * on a driver that takes them (`inline_protocol: true`, the Generic drivers).
 * The server reads the rows (ownProtocolRows.ts says how they are written
 * back, losing nothing), marks each the device cannot use, and refuses a
 * save that adds one; the editor shows that in place.
 */

// ── Shared styles ────────────────────────────────────────────────────────────

const card: React.CSSProperties = {
  background: "var(--bg-surface)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  padding: "var(--space-md)",
  marginBottom: "var(--space-md)",
};

export function InlineProtocolEditor({
  deviceId,
  driverInfo,
  connected,
  onSaved,
}: {
  deviceId: string;
  driverInfo: Record<string, unknown> | undefined;
  connected: boolean;
  onSaved: () => void;
}) {
  const devices = useProjectStore((s) => s.project?.devices);
  const deviceConfig = devices?.find((d) => d.id === deviceId);
  const savedConfig = useMemo(
    () => (deviceConfig?.config ?? {}) as Record<string, unknown>,
    [deviceConfig]
  );

  const transport = String(driverInfo?.transport ?? "").toLowerCase();
  const isHttp = transport === "http";

  const [commandRows, setCommandRows] = useState<CommandRow[]>([]);
  const [responseRows, setResponseRows] = useState<ResponseRow[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const reads = useGuardedRead();
  const { read } = reads;
  const [delimiter, setDelimiter] = useState<string>("\r\n");
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const [showPaste, setShowPaste] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [rawText, setRawText] = useState("");
  const [rawSending, setRawSending] = useState(false);
  const [rawResult, setRawResult] = useState<string | null>(null);

  /** The rows the server reads from `config` (the saved settings when the
   *  project has not loaded here yet), in place of the editor's unless the
   *  person edited since `since` (useGuardedRead); true when they were put in. */
  const loadRows = useCallback(
    async (config?: Record<string, unknown>, since?: number) => {
      const put = (served: OwnProtocolRows) => {
        const rows = rowsFromServer(served);
        setCommandRows(rows.commands);
        setResponseRows(rows.responses);
      };
      try {
        const done = await read(() => api.readOwnProtocol(deviceId, config), put, since);
        setLoadError(null);
        return done;
      } catch (e) {
        setLoadError(parseApiError(e));
        return false;
      }
    },
    [deviceId, read]
  );

  // (Re)load editable rows from saved config when the device changes. Keyed on
  // deviceId only so live-state updates elsewhere never clobber in-progress edits.
  useEffect(() => {
    const held = deviceConfig?.config as Record<string, unknown> | undefined;
    const cfg = held ?? {};
    setCommandRows([]);
    setResponseRows([]);
    void loadRows(held);
    // Default the displayed line ending to the transport's convention (CR for
    // serial, CRLF otherwise) until the device has a saved delimiter.
    setDelimiter(
      typeof cfg.delimiter === "string"
        ? cfg.delimiter
        : transport === "serial"
          ? "\r"
          : "\r\n"
    );
    setDirty(false);
    setSaveError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceId]);

  const touch = useCallback(() => {
    reads.edited();
    setDirty(true);
    setSaved(false);
  }, [reads]);

  // ── Command row ops ────────────────────────────────────────────────────────
  const addCommand = () => {
    setCommandRows((r) => [...r, newCommandRow()]);
    touch();
  };
  const setCommand = (key: string, patch: Partial<CommandRow>) => {
    setCommandRows((rows) =>
      rows.map((r) => (r.key === key ? { ...r, ...patch, edited: true } : r))
    );
    touch();
  };
  const removeCommand = (key: string) => {
    setCommandRows((rows) => rows.filter((r) => r.key !== key));
    touch();
  };

  // ── Response row ops ───────────────────────────────────────────────────────
  const addResponse = () => {
    setResponseRows((r) => [...r, newResponseRow()]);
    touch();
  };
  const setResponse = (key: string, patch: Partial<ResponseRow>) => {
    setResponseRows((rows) =>
      rows.map((r) => (r.key === key ? { ...r, ...patch, edited: true } : r))
    );
    touch();
  };
  const removeResponse = (key: string) => {
    setResponseRows((rows) => rows.filter((r) => r.key !== key));
    touch();
  };

  // ── Paste import: "Label = send" lines (or "Label, send" CSV) ───────────────
  const importPaste = () => {
    const added: CommandRow[] = [];
    for (const line of pasteText.split(/\r?\n/)) {
      const t = line.trim();
      if (!t) continue;
      const sep = t.includes("=") ? "=" : t.includes(",") ? "," : null;
      if (!sep) continue;
      const idx = t.indexOf(sep);
      const label = t.slice(0, idx).trim();
      const send = t.slice(idx + 1).trim();
      if (!label || !send) continue;
      added.push(newCommandRow({ name: slugify(label), label, send }));
    }
    if (added.length) {
      setCommandRows((r) => [...r, ...added]);
      touch();
    }
    setPasteText("");
    setShowPaste(false);
  };

  // ── Send raw (one-off) ─────────────────────────────────────────────────────
  const sendRaw = async () => {
    if (!rawText.trim()) return;
    setRawSending(true);
    setRawResult(null);
    try {
      await api.sendRaw(deviceId, rawText);
      setRawResult("Sent");
    } catch (e) {
      setRawResult(parseApiError(e));
    } finally {
      setRawSending(false);
      setTimeout(() => setRawResult(null), 2500);
    }
  };

  /** Each row marked with what the server says of it as `config` holds it,
   *  `built` saying where each row sits there. */
  const markRows = async (config: Record<string, unknown>, built: ReturnType<typeof buildProtocol>) => {
    try {
      const read = await api.readOwnProtocol(deviceId, config);
      setCommandRows((rows) => withProblems(rows, read.commands, built.commandNames));
      setResponseRows((rows) => withProblems(rows, read.responses, built.responsePlaces));
    } catch {
      // The save's own message already says what went wrong.
    }
  };

  // ── Save ───────────────────────────────────────────────────────────────────
  const handleSave = async () => {
    const built = buildProtocol(commandRows, responseRows, isHttp);
    const newConfig: Record<string, unknown> = {
      ...savedConfig,
      commands: built.commands,
      responses: built.responses,
    };
    if (!isHttp) newConfig.delimiter = delimiter;

    setSaving(true);
    setSaveError(null);
    const since = reads.editsNow();
    try {
      await api.updateDevice(deviceId, { config: newConfig });
      // The endpoint persisted + bumped the revision — re-sync the store
      // (fresh ETag when clean, mirror when unsaved edits are in flight).
      // Never update() alone here: that marks the store dirty with nothing
      // armed to save it, which permanently kills the WS-driven refresh.
      await syncDeviceConfig(deviceId, newConfig);
      // An edit made while saving stays, unsaved.
      if (await loadRows(newConfig, since)) {
        setDirty(false);
        setSaved(true);
        setTimeout(() => setSaved(false), 2500);
      }
      onSaved(); // refetch device info → Send Command card + Live State update
    } catch (e) {
      setSaveError(parseApiError(e));
      await markRows(newConfig, built);
    } finally {
      setSaving(false);
    }
  };

  const sectionTitleStyle: React.CSSProperties = {
    fontSize: "var(--font-size-sm)",
    color: "var(--text-secondary)",
    textTransform: "uppercase",
    letterSpacing: "0.5px",
    marginBottom: "var(--space-md)",
    fontWeight: 600,
  };

  return (
    <div style={{ marginBottom: "var(--space-xl)" }}>
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          marginBottom: "var(--space-md)",
        }}
      >
        <h3 style={{ ...sectionTitleStyle, marginBottom: 0 }}>
          Commands &amp; Responses
        </h3>
        <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
          {saveError && (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                color: "var(--danger, #d9534f)",
                fontSize: 12,
              }}
            >
              <AlertCircle size={13} /> {saveError}
            </span>
          )}
          {saved && !dirty && (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 4,
                color: "var(--success, #5cb85c)",
                fontSize: 12,
              }}
            >
              <Check size={13} /> Saved
            </span>
          )}
          <button
            onClick={handleSave}
            disabled={!dirty || saving}
            style={{
              ...iconBtn,
              background: dirty ? "var(--accent-bg)" : "var(--bg-hover)",
              color: dirty ? "var(--text-on-accent)" : "var(--text-muted)",
              opacity: saving ? 0.6 : 1,
            }}
            data-testid="inline-protocol-save"
          >
            <Save size={14} /> {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </div>

      <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 0, marginBottom: "var(--space-md)" }}>
        Define this device's commands and how its replies map to state, with no driver
        file needed. {isHttp
          ? "Commands are HTTP requests (method, path, body)."
          : "The line ending below is added to every command, so you don't type it on each row."}
      </p>

      {loadError && (
        <p data-testid="inline-protocol-load-error" style={{ fontSize: 12, color: "var(--danger, #d9534f)" }}>
          Could not read this device's commands and responses: {loadError}
        </p>
      )}

      {/* Commands */}
      <div style={card}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: "var(--space-sm)",
          }}
        >
          <strong style={{ fontSize: "var(--font-size-sm)" }}>Commands</strong>
          <div style={{ display: "flex", gap: "var(--space-sm)" }}>
            {!isHttp && (
              <button
                onClick={() => setShowPaste((s) => !s)}
                disabled={reads.loading}
                style={iconBtn}
                title="Paste a list of commands"
              >
                <ClipboardPaste size={13} /> Paste
              </button>
            )}
            <button onClick={addCommand} disabled={reads.loading} style={iconBtn}>
              <Plus size={13} /> Add command
            </button>
          </div>
        </div>

        {!isHttp && showPaste && (
          <div style={{ marginBottom: "var(--space-sm)" }}>
            <textarea
              value={pasteText}
              onChange={(e) => setPasteText(e.target.value)}
              placeholder={"Power On = PWR ON\nPower Off = PWR OFF\nMute = MUTE 1"}
              rows={4}
              style={{ ...inputStyle, fontFamily: "var(--font-mono)", resize: "vertical" }}
            />
            <div style={{ display: "flex", gap: "var(--space-sm)", marginTop: 4 }}>
              <button onClick={importPaste} style={{ ...iconBtn, background: "var(--accent-bg)", color: "var(--text-on-accent)" }}>
                Add to table
              </button>
              <span style={{ fontSize: 11, color: "var(--text-muted)", alignSelf: "center" }}>
                One per line: <code>Label = string to send</code>
              </span>
            </div>
          </div>
        )}

        {commandRows.length === 0 ? (
          <div style={{ color: "var(--text-muted)", fontSize: "var(--font-size-sm)", padding: "var(--space-sm) 0" }}>
            No commands yet. Add one, or paste a list.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
            {commandRows.map((r) => (
              <CommandRowEditor
                key={r.key}
                row={r}
                isHttp={isHttp}
                onChange={(patch) => setCommand(r.key, patch)}
                onRemove={() => removeCommand(r.key)}
              />
            ))}
          </div>
        )}

        {commandRows.some((r) => r.poll) && (
          <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: "var(--space-sm)" }}>
            Polled commands send on the device's <strong>Poll Interval</strong>. Set it
            when you add or edit the device (next to the connection settings). If it's 0,
            polling is off.
          </div>
        )}

        {!isHttp && (
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", marginTop: "var(--space-md)" }}>
            <span style={{ fontSize: 12, color: "var(--text-muted)" }}>Line ending</span>
            <select
              value={delimiter}
              onChange={(e) => {
                setDelimiter(e.target.value);
                touch();
              }}
              style={{ ...inputStyle, width: "auto" }}
            >
              <option value={"\r\n"}>CRLF (\r\n)</option>
              <option value={"\r"}>CR (\r)</option>
              <option value={"\n"}>LF (\n)</option>
              <option value={""}>None</option>
            </select>
            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
              added to each command and used to split replies
            </span>
          </div>
        )}

        {!isHttp && (
          <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: "var(--space-sm)" }}>
            Commands are sent as text. To include a raw byte, use{" "}
            <code>{"\\xHH"}</code> (e.g. <code>{"\\x1B"}</code> for ESC, <code>{"\\xFF"}</code>{" "}
            for 0xFF); <code>{"\\r \\n \\t"}</code> also work. (For protocols that need a
            computed checksum or CRC, build a driver instead.)
          </div>
        )}
      </div>

      {/* Responses */}
      <div style={card}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: "var(--space-sm)",
          }}
        >
          <strong style={{ fontSize: "var(--font-size-sm)" }}>Responses</strong>
          <button onClick={addResponse} disabled={reads.loading} style={iconBtn}>
            <Plus size={13} /> Add response
          </button>
        </div>
        <p style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 0, marginBottom: "var(--space-sm)" }}>
          Turn a reply into a live value. The variable appears on this device and
          is usable in bindings, macros, and triggers as{" "}
          <code>$device.{deviceId}.&lt;name&gt;</code>.
        </p>

        {responseRows.length === 0 ? (
          <div style={{ color: "var(--text-muted)", fontSize: "var(--font-size-sm)", padding: "var(--space-sm) 0" }}>
            No responses yet.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
            {responseRows.map((r) => (
              <ResponseRowEditor
                key={r.key}
                row={r}
                onChange={(patch) => setResponse(r.key, patch)}
                onRemove={() => removeResponse(r.key)}
              />
            ))}
          </div>
        )}
      </div>

      {/* Send raw (byte-stream only) */}
      {!isHttp && (
        <div style={card}>
          <strong style={{ fontSize: "var(--font-size-sm)", display: "block", marginBottom: "var(--space-sm)" }}>
            Send raw
          </strong>
          <div style={{ display: "flex", gap: "var(--space-sm)", alignItems: "center" }}>
            <input
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") sendRaw();
              }}
              placeholder="Type a string to send right now (diagnostics)"
              disabled={!connected}
              style={{ ...inputStyle, fontFamily: "var(--font-mono)", flex: 1 }}
            />
            <button
              onClick={sendRaw}
              disabled={!connected || rawSending || !rawText.trim()}
              style={{
                ...iconBtn,
                background: connected ? "var(--accent-bg)" : "var(--bg-hover)",
                color: connected ? "var(--text-on-accent)" : "var(--text-muted)",
              }}
            >
              <Send size={13} /> Send
            </button>
          </div>
          <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
            {!connected
              ? "Connect the device to send."
              : rawResult ?? "The line ending is appended automatically."}
          </div>
        </div>
      )}
    </div>
  );
}
