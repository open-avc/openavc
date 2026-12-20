/** The IR codes an IR code-set driver ships (`default_config.ir_codes`). Each
 *  becomes a command on every device of the driver, sent through the IR
 *  bridge port the device is bound to; a device can replace a code or add its
 *  own on its device page. The server's checker holds each code to the
 *  contract (drivers/ir_code.py) and says so in the issue list. */

import type { CSSProperties } from "react";
import { Plus, Trash2 } from "lucide-react";
import type { DriverDefinition } from "../../api/types";
import { IdRenameInput } from "./IdRenameInput";
import { IrSendFields } from "./IrSendFields";
import { FIELD_HINT, FIELD_LABEL } from "./commandFieldParts";
import {
  addIrCode,
  removeIrCode,
  renameIrCode,
  sanitizeIrCodeName,
  shippedIrCodes,
  updateIrCode,
} from "./shippedIrCodes";

/** The General tab's IR code-set row: the checkbox that marks the driver an
 *  IR code-set device, what that means, and, once it is one (or it already
 *  ships codes), the codes it ships. */
export function IrCodeSetSection({
  draft,
  onUpdate,
  style,
}: {
  draft: DriverDefinition;
  onUpdate: (partial: Partial<DriverDefinition>) => void;
  style?: CSSProperties;
}) {
  const showCodes = draft.ir_codes === true || Object.keys(shippedIrCodes(draft)).length > 0;
  return (
    <div style={style}>
      <label
        style={{
          display: "flex",
          alignItems: "center",
          gap: "var(--space-xs)",
          fontSize: "var(--font-size-sm)",
        }}
      >
        <input
          type="checkbox"
          checked={draft.ir_codes === true}
          onChange={(e) => onUpdate({ ir_codes: e.target.checked || undefined })}
        />
        IR code-set device
      </label>
      <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "var(--space-xs)" }}>
        A device controlled by an infrared remote through an IR bridge. Codes
        are sent through an IR bridge port, and each code becomes a device
        command. Each device's codes are edited on its device page (learn,
        paste Pronto hex, type a sendir string, or search a code database).
        Use the Bridge transport with this.
      </div>
      {showCodes && <ShippedIrCodesEditor draft={draft} onUpdate={onUpdate} />}
    </div>
  );
}

export function ShippedIrCodesEditor({
  draft,
  onUpdate,
}: {
  draft: DriverDefinition;
  onUpdate: (partial: Partial<DriverDefinition>) => void;
}) {
  const codes = shippedIrCodes(draft);
  return (
    <div style={{ marginTop: "var(--space-sm)" }}>
      <label style={FIELD_LABEL}>IR Codes</label>
      <div style={{ ...FIELD_HINT, marginBottom: "var(--space-sm)" }}>
        The codes every device on this driver starts with. Each one becomes a
        command. A device can replace a code or add its own on its device page.
      </div>
      {Object.entries(codes).map(([name, code]) => (
        <div
          key={name}
          data-testid={`ir-code-${name}`}
          style={{
            border: "1px solid var(--border-color)",
            borderRadius: "var(--border-radius)",
            padding: "var(--space-sm)",
            marginBottom: "var(--space-sm)",
          }}
        >
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 1fr auto",
              gap: "var(--space-sm)",
              alignItems: "center",
              marginBottom: "var(--space-sm)",
            }}
          >
            <IdRenameInput
              value={name}
              sanitize={sanitizeIrCodeName}
              onCommit={(next) => {
                const { result, defaultConfig } = renameIrCode(draft, name, next);
                if (defaultConfig) onUpdate({ default_config: defaultConfig });
                return result;
              }}
              placeholder="command name"
              style={{ fontSize: "var(--font-size-sm)", fontFamily: "var(--font-mono)" }}
            />
            <input
              value={code.label ?? ""}
              onChange={(e) => {
                const { label: _old, ...rest } = code;
                const label = e.target.value;
                onUpdate({
                  default_config: updateIrCode(draft, name, label ? { ...rest, label } : rest),
                });
              }}
              placeholder="Label (e.g. Power On)"
              style={{ fontSize: "var(--font-size-sm)" }}
            />
            <button
              type="button"
              title="Remove code"
              onClick={() => onUpdate({ default_config: removeIrCode(draft, name) })}
              style={{ padding: 2, color: "var(--text-muted)" }}
            >
              <Trash2 size={14} />
            </button>
          </div>
          <IrSendFields
            ir={code}
            onChange={(next) => onUpdate({ default_config: updateIrCode(draft, name, next) })}
          />
        </div>
      ))}
      <button
        type="button"
        onClick={() => onUpdate({ default_config: addIrCode(draft) })}
        style={{ display: "flex", alignItems: "center", gap: 4, fontSize: "var(--font-size-sm)" }}
      >
        <Plus size={14} /> Add IR Code
      </button>
    </div>
  );
}
