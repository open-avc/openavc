/** An action that sets a variable, or a property of a control on the panel: to
 *  a fixed value, to one read when the action runs, or to what the control it
 *  is on was set to. */

import type { CSSProperties } from "react";
import { BooleanOptions } from "../../shared/BooleanOptions";
import { DynamicToggle } from "../../shared/DynamicToggle";
import { isDynamicParamValue } from "../../shared/ParamInput";
import { VariableKeyPicker } from "../../shared/VariableKeyPicker";
import { uiOverrideType } from "../../shared/uiOverrideProperties";
import { labelStyle } from "./actionStyles";
import type { EventToken } from "./eventTokens";

type Action = Record<string, unknown>;

interface StateSetConfigProps {
  value: Action | null;
  onChange: (v: Action) => void;
  forChangeBinding?: boolean;
  eventTokens?: EventToken[];
  variablesOnly?: boolean;
}

const BOX: CSSProperties = { padding: "4px 6px", fontSize: "var(--font-size-sm)" };
const FILLING_BOX: CSSProperties = { ...BOX, flex: 1 };

/** Only a control's property can be cleared: null is "no override" there, so
 *  the panel draws the control as authored. An empty value is not the same
 *  thing; it draws a button with no words. */
const canBeCleared = (key: unknown) => String(key ?? "").startsWith("ui.");

/** Text as the value it reads as: true, false or a number, else the text. */
function valueTyped(text: string): unknown {
  if (text === "true" || text === "false") return text === "true";
  return text !== "" && !isNaN(Number(text)) ? Number(text) : text;
}

interface SetToProps {
  held: unknown;
  onValue: (value: unknown) => void;
}

function SetOrClear({ cleared, onValue }: { cleared: boolean; onValue: SetToProps["onValue"] }) {
  return (
    <select
      value={cleared ? "clear" : "set"}
      onChange={(e) => onValue(e.target.value === "clear" ? null : "")}
      title="Set the control or clear it"
      style={{ ...BOX, flex: "0 0 auto" }}
    >
      <option value="set">Set to</option>
      <option value="clear">Clear</option>
    </select>
  );
}

function FlagValue({ held, onValue }: SetToProps) {
  return (
    <select
      value={typeof held === "boolean" ? String(held) : ""}
      onChange={(e) => onValue(e.target.value === "true")}
      aria-label="Value"
      style={FILLING_BOX}
    >
      <option value="" disabled>Select...</option>
      <BooleanOptions />
    </select>
  );
}

function TypedValue({ held, onValue }: SetToProps) {
  return (
    <input
      value={String(held ?? "")}
      onChange={(e) => onValue(valueTyped(e.target.value))}
      placeholder="Value..."
      style={FILLING_BOX}
    />
  );
}

interface ValueToSetProps extends SetToProps {
  /** The key the value is for, whose property may be a true/false one. */
  target: unknown;
  tokens?: EventToken[];
}

/** A fixed value, or a "$" reference to a variable, a device state or a system
 *  value: the same picker as a command parameter's. */
function ValueToSet({ target, held, tokens, onValue }: ValueToSetProps) {
  const dynamic = isDynamicParamValue(held);
  const Fixed = uiOverrideType(target) === "boolean" ? FlagValue : TypedValue;
  return (
    <>
      {dynamic ? (
        <VariableKeyPicker
          value={held.slice(1)}
          onChange={(key) => onValue(`$${key}`)}
          showDeviceState
          eventContext={tokens}
          placeholder="Select state key..."
          style={{ flex: 1 }}
        />
      ) : (
        <Fixed held={held} onValue={onValue} />
      )}
      <DynamicToggle dynamic={dynamic} tokens={tokens} onChange={onValue} />
    </>
  );
}

function ValueField(props: ValueToSetProps) {
  const clearable = canBeCleared(props.target);
  const cleared = clearable && props.held === null;
  return (
    <div>
      <label style={labelStyle}>Value</label>
      <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
        {clearable && <SetOrClear cleared={cleared} onValue={props.onValue} />}
        {cleared ? (
          <span style={{ flex: 1, fontSize: "var(--font-size-sm)", color: "var(--text-muted)" }}>
            Puts the control back as authored.
          </span>
        ) : (
          <ValueToSet {...props} />
        )}
      </div>
    </div>
  );
}

function FromControl({ checked, onChange }: { checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "var(--font-size-sm)", cursor: "pointer" }}>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      Use element&apos;s selected value
    </label>
  );
}

interface TargetProps {
  target: unknown;
  variablesOnly?: boolean;
  onChange: (key: string) => void;
}

function Target({ target, variablesOnly, onChange }: TargetProps) {
  return (
    <div>
      <label style={labelStyle}>Variable to set</label>
      <VariableKeyPicker
        value={String(target || "")}
        onChange={onChange}
        showDeviceState={false}
        showUiOverrides={!variablesOnly}
        placeholder={variablesOnly ? "Select a variable..." : "Select a variable or control..."}
        style={{ width: "100%" }}
      />
    </div>
  );
}

const FROM_CONTROL = { value_from: "element" };

/** What stays with the action when its key changes: the value, but Clear means
 *  something only on a control. */
const keptFor = (key: string, held: unknown) => (held === null && !canBeCleared(key) ? "" : held);

export function StateSetConfig({ value, onChange, forChangeBinding, eventTokens, variablesOnly }: StateSetConfigProps) {
  const { key: target, value: held, value_from: from } = value ?? {};
  const fromControl = from === FROM_CONTROL.value_from;
  const write = (key: unknown, set: Action) => onChange({ action: "state.set", key, ...set });

  return (
    <>
      <Target
        target={target}
        variablesOnly={variablesOnly}
        onChange={(key) => write(key, fromControl ? FROM_CONTROL : { value: keptFor(key, held) })}
      />
      {forChangeBinding && (
        <FromControl
          checked={fromControl}
          onChange={(on) => write(target, on ? FROM_CONTROL : { value: "" })}
        />
      )}
      {!fromControl && (
        <ValueField
          target={target}
          held={held}
          // A change binding stores the touched value through the choice above,
          // so its "$" stays on state keys. Any other slot that delivers a value
          // (a keypad's digits, a list row's value) offers it here.
          tokens={forChangeBinding ? undefined : eventTokens}
          onValue={(next) => write(target, { value: next })}
        />
      )}
    </>
  );
}
