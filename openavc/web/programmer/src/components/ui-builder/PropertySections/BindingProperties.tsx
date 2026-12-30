import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle } from "lucide-react";
import type { UIElement, ProjectConfig } from "../../../api/types";
import { slotActions, actionsCommandDevice, bindingRefIds, elementCommandActions } from "../bindingActions";
import { BINDING_CAPABILITIES, sentFrom, type BindingCapability, type ShownSlot, type ValueCapability } from "../bindingCapabilities";
import { holdsDimmer, sendsAColor } from "../colorLights";
import { commandIssues, type CommandIssues } from "../../../api/commandIssues";
import { ButtonBindingEditor, type ButtonBindings } from "../../shared/ButtonBindingEditor";
import { MacroLookRow } from "./AutomaticProperties";
import { PressBindingEditor } from "../BindingEditor/PressBindingEditor";
import { TextBindingEditor } from "../BindingEditor/TextBindingEditor";
import { FeedbackBindingEditor } from "../BindingEditor/FeedbackBindingEditor";
import { ColorBindingEditor } from "../BindingEditor/ColorBindingEditor";
import { eventTokensFor, interactionHelp } from "../BindingEditor/eventTokens";
import { actionsStatus, keyStatus, type CardStatus } from "./cardStatus";
import { ReadOnlyValueHint } from "./ReadOnlyValueHint";
import { SelectChangeEditor } from "../BindingEditor/SelectChangeEditor";
import { SelectFeedbackEditor } from "../BindingEditor/SelectFeedbackEditor";
import { VariableKeyPicker } from "../../shared/VariableKeyPicker";
import { DeviceValuePicker, PlatformRangePrompt } from "../BindingEditor/DeviceValuePicker";
import { ConditionGroupEditor, type ConditionGroup } from "../../shared/ConditionGroupEditor";
import { useConnectionStore } from "../../../store/connectionStore";
import { STATE_ICON_TYPES, STATE_IMAGE_TYPES, STATE_LABEL_TYPES } from "../../../api/uiBindingReach.gen";
import { hasReading } from "../../../api/stateClient";
import { valueText } from "../../shared/booleanWords";

interface BindingPropertiesProps {
  element: UIElement;
  project: ProjectConfig;
  onChange: (patch: Partial<UIElement>) => void;
}

/**
 * What the platform says each chosen command still needs. Only the platform
 * knows, so it is asked: until it was, a card's badge cleared the moment a
 * command was picked and said the action was finished while the required fields
 * two inches below it were still empty and red.
 *
 * Keyed on the commands themselves, not on the element: renaming a control or
 * dragging it cannot change the answer, and this is on the path of somebody
 * typing. Debounced for the case it CAN change -- typing a parameter value.
 */
function useUnrunnable(element: UIElement): CommandIssues {
  const [unrunnable, setUnrunnable] = useState<CommandIssues>(new Map());
  const commandActions = elementCommandActions(element);
  const commandSignature = JSON.stringify(
    commandActions.map((a) => [a.device, a.command, a.params ?? null]),
  );
  useEffect(() => {
    if (!commandActions.length) {
      setUnrunnable(new Map());
      return;
    }
    let cancelled = false;
    const timer = setTimeout(() => {
      commandIssues(commandActions).then((found) => {
        if (!cancelled) setUnrunnable(found);
      });
    }, 400);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [commandSignature]);
  return unrunnable;
}

export function BindingProperties({ element, project, onChange }: BindingPropertiesProps) {
  const bindings = (element.bindings || {}) as Record<string, unknown>;
  const show = (bindings.show || {}) as Record<string, unknown>;
  const doMap = (bindings.do || {}) as Record<string, unknown>;
  const cap = drawnCapability(element);

  const refIds = bindingRefIds(project);

  const commit = (nextShow: Record<string, unknown>, nextDo: Record<string, unknown>) => {
    const next: Record<string, unknown> = { ...bindings };
    if (Object.keys(nextShow).length > 0) next.show = nextShow;
    else delete next.show;
    if (Object.keys(nextDo).length > 0) next.do = nextDo;
    else delete next.do;
    onChange({ bindings: next as UIElement["bindings"] });
  };

  const setShowKey = (key: string, value: unknown) => {
    const nextShow = { ...show };
    if (value === null || value === undefined) delete nextShow[key];
    else nextShow[key] = value;
    commit(nextShow, doMap);
  };

  const setDoKey = (interaction: string, actions: Record<string, unknown>[] | null) => {
    const nextDo = { ...doMap };
    if (!actions || actions.length === 0) delete nextDo[interaction];
    else nextDo[interaction] = actions;
    commit(show, nextDo);
  };

  const unrunnable = useUnrunnable(element);

  // --- SHOWS cards ---
  const showCards: ReactNode[] = [];

  /** A command for the device a reading is from, to be chosen on the card of `interaction`. */
  const addDeviceCommand = (interaction: string, binding: Record<string, unknown> | null) => {
    const deviceId = String(binding?.key || "").split(".")[1] || "";
    setDoKey(interaction, [...slotActions(doMap, interaction), { action: "device.command", device: deviceId, command: "", params: {} }]);
  };

  // The card for what the control reads into one slot, whose number or choice
  // goes back out through that slot's own interaction.
  const readingCard = (slot: ShownSlot, reads: ValueCapability): ReactNode => {
    const binding = (show[slot] as Record<string, unknown> | undefined) ?? null;
    const [sends] = sentFrom(cap, slot);
    const actions = sends ? slotActions(doMap, sends.interaction) : [];
    return (
      <Card key={slot} title={reads.label ?? "Value"} status={keyStatus(binding, refIds)}>
        <ValueSourceEditor
          key={element.id}
          binding={binding}
          project={project}
          element={element}
          slot={slot}
          link={!!reads.link}
          hasDeviceCommand={actionsCommandDevice(actions)}
          // A select drives its device through the per-option value_map in its
          // "On change" editor, not a single appended command — so for it we
          // point at that editor instead of offering an "add a command" button
          // (which the value_map editor would overwrite).
          valueMapDriven={sends?.editor === "select_change"}
          onChange={(v) => setShowKey(slot, v)}
          onAddCommand={() => sends && addDeviceCommand(sends.interaction, binding)}
          onElementPatch={onChange}
        />
      </Card>
    );
  };

  if (cap.value?.editor === "text") {
    const valueBinding = (show.value as Record<string, unknown>) || null;
    showCards.push(
      <Card key="value" title={cap.value.label || "Text"} status={keyStatus(valueBinding, refIds)}>
        <TextBindingEditor
          value={valueBinding}
          project={project}
          onChange={(v) => setShowKey("value", v)}
          onClear={() => setShowKey("value", null)}
        />
      </Card>,
    );
  } else if (cap.value) {
    showCards.push(readingCard("value", cap.value));
  }
  if (cap.brightness) showCards.push(readingCard("brightness", cap.brightness));

  if (cap.items) {
    const itemsBinding = (show.items as Record<string, unknown>) || undefined;
    showCards.push(
      <Card key="items" title="Items" help="Populate list rows dynamically from a state key pattern (use * as a wildcard).">
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <input
            value={String(itemsBinding?.key_pattern || "")}
            onChange={(e) => setShowKey("items", e.target.value ? { source: "state", key_pattern: e.target.value } : null)}
            placeholder="device.matrix.input_*_name"
            style={inputStyle}
          />
          <div style={hintStyle}>Leave blank to use the static items configured under Basic.</div>
        </div>
      </Card>,
    );
  }

  if (cap.look) {
    const lookBinding = (show.look as Record<string, unknown>) || null;
    let body: ReactNode;
    if (cap.look === "color") {
      body = (
        <ColorBindingEditor value={lookBinding} onChange={(v) => setShowKey("look", v)} onClear={() => setShowKey("look", null)} />
      );
    } else if (cap.look === "select_feedback") {
      body = (
        <SelectFeedbackEditor
          value={lookBinding}
          options={element.options ?? []}
          onChange={(v) => setShowKey("look", v)}
          onClear={() => setShowKey("look", null)}
        />
      );
    } else {
      body = (
        // Keyed by element so nothing inside it -- a half-typed state key, the
        // category last picked -- outlives the element it was chosen for. The
        // three gates come from the panel's own tables rather than a type name:
        // per-state TEXT, ICON and PICTURE are each drawn by their own set of
        // types, and spelling any of them as `=== "button"` is what hid the
        // label field from a label while offering it an icon nothing draws.
        <FeedbackBindingEditor
          key={element.id}
          value={lookBinding}
          onChange={(v) => setShowKey("look", v)}
          onClear={() => setShowKey("look", null)}
          showImageField={STATE_IMAGE_TYPES.includes(element.type)}
          showConditionalLabel={STATE_LABEL_TYPES.includes(element.type)}
          showIconField={STATE_ICON_TYPES.includes(element.type)}
          showTextColor={!cap.lookWithoutText}
        />
      );
    }
    showCards.push(
      <Card key="look" title="Appearance" help="Change the element's look based on a state value." status={keyStatus(lookBinding, refIds)}>
        {body}
      </Card>,
    );
  }

  // Visible-when is universal — every element gets the card.
  const visibleWhen = (show.visible_when as ConditionGroup) || undefined;
  showCards.push(
    <Card key="visible_when" title="Visible when…">
      <VisibleWhenEditor value={visibleWhen} onChange={(g) => setShowKey("visible_when", g)} />
    </Card>,
  );

  // --- DOES cards ---
  const doesCards: ReactNode[] = [];

  if (cap.buttonStyle) {
    const btnBindings: ButtonBindings = {
      press: doMap.press as Record<string, unknown>[] | undefined,
      release: doMap.release as Record<string, unknown>[] | undefined,
      hold: doMap.hold as Record<string, unknown>[] | undefined,
    };
    doesCards.push(
      <ButtonBindingEditor
        key="button"
        bindings={btnBindings}
        project={project}
        showRelease
        showLabel={false}
        showFeedback={false}
        // The panel honors On Label / Off Label, and the project format and
        // the UI Builder guide both say so — they were only ever offered to
        // control surfaces, so the fields the docs describe could not be set
        // on the button they describe.
        showToggleLabels
        onBindingsChange={(nb) => {
          const nextDo = { ...doMap };
          for (const slot of ["press", "release", "hold"] as const) {
            if (nb[slot]) nextDo[slot] = nb[slot] as Record<string, unknown>[];
            else delete nextDo[slot];
          }
          commit(show, nextDo);
        }}
      />,
    );
  } else {
    for (const interaction of cap.does ?? []) {
      const actions = (doMap[interaction.interaction] as Record<string, unknown>[] | undefined) ?? [];
      const tokens = eventTokensFor(element, interaction.interaction);
      let body: ReactNode;
      if (interaction.editor === "select_change") {
        const single = (doMap[interaction.interaction] as Record<string, unknown> | undefined) ?? null;
        body = (
          <SelectChangeEditor
            value={Array.isArray(single) ? (single[0] as Record<string, unknown>) ?? null : single}
            project={project}
            options={element.options ?? []}
            onChange={(v) => setDoKey(interaction.interaction, v ? [v] : null)}
            onClear={() => setDoKey(interaction.interaction, null)}
            eventTokens={tokens}
          />
        );
      } else {
        body = (
          <PressBindingEditor
            value={actions}
            project={project}
            onChange={(v) => setDoKey(interaction.interaction, v)}
            onClear={() => setDoKey(interaction.interaction, null)}
            forChangeBinding={interaction.interaction === "change" || interaction.interaction === "brightness"}
            eventTokens={tokens}
          />
        );
      }
      doesCards.push(
        <Card
          key={interaction.interaction}
          title={interaction.label}
          help={interactionHelp(element.type, interaction.interaction)}
          status={actionsStatus(doMap, interaction.interaction, refIds, unrunnable)}
        >
          {body}
        </Card>,
      );
    }
  }

  const unbound = nothingHappens(element, cap);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-md)" }}>
      <Bucket label="Shows" hint="What this control reflects from live state.">
        {showCards}
      </Bucket>

      {(cap.buttonStyle || (cap.does?.length ?? 0) > 0) && (
        <Bucket label="Does" hint="What happens when the user touches this control.">
          {unbound && (
            <div style={warnBoxStyle}>
              <AlertTriangle size={14} style={{ flexShrink: 0 }} />
              <span>{unbound}</span>
            </div>
          )}
          {doesCards}
          <MacroLookRow element={element} onChange={onChange} />
        </Bucket>
      )}
    </div>
  );
}

/** What to say about an interactive control with nothing wired, or undefined for one that does something. */
function nothingHappens(element: UIElement, cap: BindingCapability): string | undefined {
  if (element.type === "color_picker") {
    return sendsAColor(element) ? undefined : "Picking a color does nothing yet. Choose a device under Basic, or add an action below.";
  }
  const interactions = cap.buttonStyle ? ["press", "release", "hold"] : (cap.does ?? []).map((one) => one.interaction);
  if (!interactions.length || touchDoesSomething(element, interactions)) return undefined;
  return `This ${element.type.replace(/_/g, " ")} has no action yet, so touching it does nothing.`;
}

/** Whether one of the interactions runs an action, or moves a two-way value. */
function touchDoesSomething(element: UIElement, interactions: string[]): boolean {
  const { show, do: does } = (element.bindings ?? {}) as Record<string, Record<string, unknown> | undefined>;
  const shown = show?.value as { write_back?: boolean } | undefined;
  return !!shown?.write_back || interactions.some((interaction) => slotActions(does, interaction).length > 0);
}

/** The cards the control draws now: a Color Picker's brightness ones only while
 *  it has a brightness bar, or something is still bound to one. */
function drawnCapability(element: UIElement): BindingCapability {
  const cap: BindingCapability = BINDING_CAPABILITIES[element.type] || {};
  const drawn = element.show_brightness === true || holdsDimmer(element);
  if (drawn || !cap.brightness) return cap;
  return { ...cap, brightness: undefined, does: cap.does?.filter((does) => does.interaction !== "brightness") };
}

// --- Value source picker with the device-aware LINK (two-way) switch ---

function ValueSourceEditor({
  binding,
  project,
  element,
  slot,
  link,
  hasDeviceCommand,
  valueMapDriven,
  onChange,
  onAddCommand,
  onElementPatch,
}: {
  binding: Record<string, unknown> | null;
  project: ProjectConfig;
  element: UIElement;
  slot: ShownSlot;
  link: boolean;
  hasDeviceCommand: boolean;
  valueMapDriven?: boolean;
  onChange: (value: Record<string, unknown> | null) => void;
  onAddCommand: () => void;
  onElementPatch: (patch: Partial<UIElement>) => void;
}) {
  const key = String(binding?.key || "");
  const liveValue = useConnectionStore((s) => (key ? s.liveState[key] : undefined));
  const isVar = key.startsWith("var.");
  const isDevice = key.startsWith("device.");
  const writeBack = !!binding?.write_back;
  const hasDevices = project.devices.length > 0;

  // Lead with the guided Device -> Property cascade when it can represent the
  // binding (or nothing is bound yet). A key it can't — var./system./plugin./
  // ui., or a device no longer in the project — opens in the all-keys picker
  // so existing bindings never look broken. Both modes stay one click apart,
  // and every state key remains pickable through the all-keys picker.
  const boundDeviceInProject =
    isDevice && project.devices.some((d) => d.id === key.split(".")[1]);
  const [pickerMode, setPickerMode] = useState<"device" | "any">(() =>
    key ? (boundDeviceInProject ? "device" : "any") : hasDevices ? "device" : "any",
  );

  const setKey = (newKey: string) => {
    if (!newKey) {
      onChange(null);
      return;
    }
    const v: Record<string, unknown> = { source: "state", key: newKey };
    // write_back (LINK) is only valid for a writable var.* key; a device key
    // drives the hardware through a command instead, so it never carries it.
    if (writeBack && newKey.startsWith("var.")) v.write_back = true;
    onChange(v);
  };

  const setWriteBack = (on: boolean) => {
    const v = { ...(binding || {}) };
    if (on) v.write_back = true;
    else delete v.write_back;
    onChange(v);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      {pickerMode === "device" && hasDevices ? (
        <>
          <DeviceValuePicker
            keyValue={key}
            project={project}
            element={element}
            slot={slot}
            onKeyChange={setKey}
            onElementPatch={onElementPatch}
          />
          <button type="button" onClick={() => setPickerMode("any")} style={modeToggleStyle}>
            Pick any state key instead (variables, system, advanced)…
          </button>
        </>
      ) : (
        <>
          <VariableKeyPicker value={key} onChange={setKey} placeholder="Select state key..." />
          <PlatformRangePrompt keyValue={key} element={element} onElementPatch={onElementPatch} />
          {hasDevices && (
            <button type="button" onClick={() => setPickerMode("device")} style={modeToggleStyle}>
              Pick a device property instead…
            </button>
          )}
        </>
      )}
      {key && hasReading(liveValue) && (
        <div style={{ display: "flex", alignItems: "center", gap: 6, padding: "4px 8px", background: "var(--bg-surface)", borderRadius: 4, fontSize: 11 }}>
          <span style={{ color: "var(--text-muted)" }}>Current value:</span>
          <span style={{ fontWeight: 500 }}>{valueText(liveValue)}</span>
        </div>
      )}

      {link && key && isVar && (
        <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--text-secondary)", cursor: "pointer" }}>
          <input type="checkbox" checked={writeBack} onChange={(e) => setWriteBack(e.target.checked)} />
          Two-way (this control can change it)
        </label>
      )}

      {link && key && isDevice && (
        hasDeviceCommand ? (
          <div style={{ ...hintStyle, color: "var(--accent)", fontStyle: "normal" }}>
            ✓ Touching this control sends a command (configured under Does).
          </div>
        ) : valueMapDriven ? (
          <div style={hintStyle}>
            A device value is read-only here. Choose what each option sends in the
            <strong> On change</strong> card below, where each option can run its own command.
          </div>
        ) : (
          <ReadOnlyValueHint type={element.type} slot={slot} onAddCommand={onAddCommand} />
        )
      )}

      {binding && (
        <button onClick={() => onChange(null)} style={clearBtnStyle}>Remove Binding</button>
      )}
    </div>
  );
}

// --- Visible-when card body (universal conditional visibility) ---

function VisibleWhenEditor({
  value,
  onChange,
}: {
  value: ConditionGroup | undefined;
  onChange: (group: ConditionGroup | undefined) => void;
}) {
  const hasCondition = value != null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12, color: "var(--text-secondary)", cursor: "pointer" }}>
        <input
          type="checkbox"
          checked={hasCondition}
          onChange={(e) => onChange(e.target.checked ? { key: "", operator: "truthy" } : undefined)}
        />
        Show only when…
      </label>
      {hasCondition && (
        <div style={{ marginLeft: 20 }}>
          <ConditionGroupEditor
            value={value}
            onChange={onChange}
            required
            anyHint="Element is visible when any condition is true."
            allHint="Element is visible when all conditions are true."
          />
        </div>
      )}
    </div>
  );
}

// --- Layout primitives ---

function Bucket({ label, hint, children }: { label: string; hint: string; children: ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      <div>
        <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: "0.6px", textTransform: "uppercase", color: "var(--accent)" }}>
          {label}
        </div>
        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>{hint}</div>
      </div>
      {children}
    </div>
  );
}

function Card({ title, help, status, children }: { title: string; help?: string; status?: CardStatus | null; children: ReactNode }) {
  return (
    <div
      style={{
        border: `1px solid ${status?.kind === "broken" ? "var(--color-error)" : "var(--border-color)"}`,
        borderRadius: "var(--border-radius)",
        overflow: "hidden",
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6, padding: "6px 10px", background: "var(--bg-surface)" }}>
        <span style={{ fontSize: "var(--font-size-sm)", fontWeight: 600 }}>{title}</span>
        {status && (
          // The chip is one word; the reason it carries (which device is
          // missing, what is not filled in) was being dropped on the floor.
          <span
            title={status.detail || status.text}
            style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 11, color: status.kind === "broken" ? "var(--color-error)" : "var(--color-warning)" }}
          >
            <AlertTriangle size={12} />
            {status.kind === "broken" ? "Broken" : status.text || "Incomplete"}
          </span>
        )}
      </div>
      <div style={{ padding: "var(--space-sm)", background: "var(--bg-base)", borderTop: "1px solid var(--border-color)" }}>
        {help && <div style={{ ...hintStyle, marginBottom: 6 }}>{help}</div>}
        {children}
      </div>
    </div>
  );
}

const inputStyle: React.CSSProperties = {
  width: "100%",
  padding: "4px 6px",
  fontSize: "var(--font-size-sm)",
};

const hintStyle: React.CSSProperties = {
  fontSize: 11,
  color: "var(--text-muted)",
  lineHeight: 1.4,
  fontStyle: "italic",
};

const clearBtnStyle: React.CSSProperties = {
  padding: "4px 8px",
  borderRadius: "var(--border-radius)",
  fontSize: "var(--font-size-sm)",
  color: "var(--color-error)",
  background: "transparent",
  border: "1px solid var(--border-color)",
  alignSelf: "flex-start",
  cursor: "pointer",
};

const modeToggleStyle: React.CSSProperties = {
  alignSelf: "flex-start",
  padding: 0,
  border: "none",
  background: "transparent",
  color: "var(--text-muted)",
  fontSize: 11,
  textDecoration: "underline",
  cursor: "pointer",
};

const warnBoxStyle: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "var(--space-sm)",
  padding: "var(--space-sm)",
  borderRadius: "var(--border-radius)",
  background: "rgba(245,158,11,0.1)",
  border: "1px solid rgba(245,158,11,0.25)",
  fontSize: 12,
  color: "#d97706",
  lineHeight: 1.4,
};
