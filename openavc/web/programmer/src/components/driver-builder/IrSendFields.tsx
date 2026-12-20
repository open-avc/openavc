/** A command's `ir:` block in the Driver Builder, or one code of the code-set
 *  an IR driver ships: an IR code sent through the IR bridge port a device of
 *  the driver is bound to, never over a connection of its own. Every key the
 *  fields do not show is kept. The runtime half is `_send_ir_command` in the YAML driver
 *  runtime; the server's checker holds the code to the contract
 *  (drivers/ir_code.py: a code to send, a repeat from IR_REPEAT_MIN to
 *  IR_REPEAT_MAX) and says so in the issue list. A repeat cleared is removed
 *  from the block, which sends the code once. */

import type { DriverCommandDef } from "../../api/types";
import { IR_REPEAT_MAX, IR_REPEAT_MIN } from "../../api/types.gen";
import { FIELD_HINT, FIELD_LABEL } from "./commandFieldParts";

type IrBlock = NonNullable<DriverCommandDef["ir"]>;

/** The repeat box's text as the block carries it: a number, or removed when
 *  cleared. */
function repeatOf(text: string): number | undefined {
  return text.trim() === "" ? undefined : Number(text);
}

export function IrSendFields<T extends IrBlock>({
  ir,
  onChange,
}: {
  ir: T | undefined;
  onChange: (ir: T) => void;
}) {
  const block = ir ?? ({ pronto: "" } as T);
  return (
    <div style={{ marginBottom: "var(--space-md)" }}>
      <label style={FIELD_LABEL}>IR Code</label>
      <textarea
        rows={2}
        value={block.pronto ?? ""}
        onChange={(e) => onChange({ ...block, pronto: e.target.value })}
        placeholder="e.g., 0000 006D 0000 0022 0156 00AB …"
        style={{ width: "100%", fontFamily: "var(--font-mono)", resize: "vertical" }}
      />
      <div style={FIELD_HINT}>
        The code as Pronto hex. A device on this driver sends it through the
        IR bridge port it is bound to.
      </div>
      <label style={{ ...FIELD_LABEL, marginTop: "var(--space-sm)" }}>Repeat</label>
      <input
        type="number"
        min={IR_REPEAT_MIN}
        max={IR_REPEAT_MAX}
        step={1}
        value={block.repeat ?? ""}
        placeholder={String(IR_REPEAT_MIN)}
        onChange={(e) => {
          const { repeat: _old, ...rest } = block;
          const repeat = repeatOf(e.target.value);
          onChange((repeat === undefined ? rest : { ...rest, repeat }) as T);
        }}
        style={{ width: 90 }}
      />
      <div style={FIELD_HINT}>
        How many times the code is sent, a whole number from {IR_REPEAT_MIN} to{" "}
        {IR_REPEAT_MAX}. Leave it empty to send it once.
      </div>
    </div>
  );
}
