/**
 * Shared button binding editor — used by both the web UI Builder and the
 * Surface Configurator (Stream Deck, etc.).
 *
 * Provides a consistent interface for configuring:
 *   - Button mode (tap, toggle, hold repeat, tap/hold)
 *   - Press action (macro, device command, state set, navigate, script call)
 *   - Visual feedback (state-driven color/label changes)
 *   - Button label (static text)
 *
 * Mode-specific behavior:
 *   - Tap: shows "Press Action"
 *   - Toggle: shows "On Action" + "Off Action", uses feedback state to know current state
 *   - Hold Repeat: shows "Action" + repeat interval
 *   - Tap/Hold: shows "Tap Action" + "Long Press Action" + threshold
 */
import { sameValue } from "../../api/conditionEval";
import { useState } from "react";
import type { ProjectConfig } from "../../api/types";
import { ActionPicker } from "../ui-builder/BindingEditor/ActionPicker";
import { FeedbackBindingEditor } from "../ui-builder/BindingEditor/FeedbackBindingEditor";
import { VariableKeyPicker } from "./VariableKeyPicker";
import { ActionListEditor, ActionTestButton } from "./ActionListEditor";
import { useConnectionStore } from "../../store/connectionStore";
import { pressActionFields, pressAfterActionEdit, pressListWith, pressParts } from "./buttonBindingHelpers";
import { macroLabel } from "../macros/macroHelpers";
import { booleanWord, valueText } from "./booleanWords";
import { commandWords } from "./notConnected";
import { pressTiming } from "../../api/projectValues";
import { reachSummary, type PanelChoice } from "./panelTargets";

export interface ButtonBindings {
  press?: Record<string, unknown>[] | null;
  release?: Record<string, unknown>[] | null;
  hold?: Record<string, unknown>[] | null;
  feedback?: Record<string, unknown> | null;
  // Optional state-driven visibility (single condition or all/any group).
  // Edited via VisibilityProperties; this editor preserves it untouched.
  visible_when?: Record<string, unknown> | null;
}

interface ButtonBindingEditorProps {
  bindings: ButtonBindings;
  label?: string;
  project: ProjectConfig;
  onBindingsChange: (bindings: ButtonBindings) => void;
  onLabelChange?: (label: string) => void;
  showRelease?: boolean;
  showLabel?: boolean;
  showToggleLabels?: boolean;
  // Surfaces without a display (e.g. foot pedals) have nothing for visual
  // feedback to change — hide that section entirely.
  showFeedback?: boolean;
  // Restrict the offered action types (control surfaces support a subset).
  allowedActions?: string[];
  // Navigate targets for control surfaces (deck pages, not panel pages).
  navigateOptions?: { value: string; label: string }[];
  // A control surface sets variables only, never a panel control's override.
  variablesOnly?: boolean;
  // Surface inspectors lead with what the key DOES: action slots first,
  // then label, then the press-style (mode) block, then feedback.
  surfaceOrder?: boolean;
  // A control surface runs a press by its first action object, skipping an
  // entry that is not one; a touch panel by its list's first entry.
  skipNonActions?: boolean;
}

type Action = Record<string, unknown>;

/** A page move as a section's header reads it. Two spellings because this
 *  editor renders two subsystems, not because either is an alias: a panel
 *  binding says "ui.navigate" (matching the macro step and the WS frame), a
 *  control surface says "navigate" for its own deck pages. */
function summarizeNavigate(action: Action): string {
  const p = String(action.page ?? "");
  if (p === "__next_page__") return "Next page";
  if (p === "__prev_page__") return "Previous page";
  if (/^\d+$/.test(p)) return `Go to page ${Number(p) + 1}`;
  return p ? withReach(`Go to ${p}`, action) : "Incomplete";
}

function summarizeSubpage(action: Action): string {
  return action.container && action.page ? withReach(`Show ${action.page} in ${action.container}`, action) : "Incomplete";
}

/** A page move's summary, with the panels it moves when not every one. */
function withReach(summary: string, action: Action): string {
  const reach = reachSummary(action as PanelChoice);
  return reach ? `${summary} (${reach})` : summary;
}

function summarizeScriptCall(action: Action): string {
  if (!action.function) return "Incomplete";
  const params = action.params as Record<string, unknown> | undefined;
  const named = params ? Object.keys(params) : [];
  return named.length ? `Call ${action.function}(${named.join(", ")})` : `Call ${action.function}`;
}

/** The summaries that read only the action. */
const OWN_SUMMARIES = new Map<string, (action: Action) => string>([
  ["ui.navigate", summarizeNavigate],
  ["navigate", summarizeNavigate],
  ["ui.subpage", summarizeSubpage],
  ["script.call", summarizeScriptCall],
]);

export function ButtonBindingEditor({
  bindings,
  label,
  project,
  onBindingsChange,
  onLabelChange,
  showRelease = false,
  showLabel = true,
  showToggleLabels = false,
  showFeedback = true,
  allowedActions,
  navigateOptions,
  variablesOnly,
  surfaceOrder = false,
  skipNonActions = false,
}: ButtonBindingEditorProps) {
  const [expandedSlot, setExpandedSlot] = useState<string | null>(null);

  // Press binding is a list; mode/toggle/hold config lives on its first
  // action, found as the runtime this editor serves finds it.
  const { leading, press, extras: extraActions } = pressParts(bindings.press, skipNonActions);
  const currentMode = String(press.mode || "tap");

  // Extract nested actions for toggle and tap/hold
  const offAction = (press.off_action as Record<string, unknown>) ?? null;
  const holdAction = (press.hold_action as Record<string, unknown>) ?? null;

  // Toggle state tracking
  const toggleKey = String(press.toggle_key || "");
  const toggleValue = press.toggle_value;
  const toggleOnLabel = String(press.on_label || "");
  const toggleOffLabel = String(press.off_label || "");

  // Get live value for toggle state key
  const toggleLiveValue = useConnectionStore((s) => toggleKey ? s.liveState[toggleKey] : undefined);
  // The panel's own comparison (conditionEval.ts mirrors it), so the badge
  // says what the press will do.
  const toggleIsActive = toggleKey && toggleLiveValue !== undefined && toggleValue !== undefined
    ? sameValue(toggleLiveValue, toggleValue)
    : null;

  const updatePress = (patch: Record<string, unknown>) => {
    const updated = { ...press, ...patch };
    onBindingsChange({ ...bindings, press: pressListWith(leading, [updated, ...extraActions]) });
  };

  const updateFeedback = (value: Record<string, unknown> | null) => {
    const next = { ...bindings };
    if (value) {
      next.feedback = value;
    } else {
      delete next.feedback;
    }
    onBindingsChange(next);
  };

  const updateRelease = (value: Record<string, unknown> | null) => {
    const next = { ...bindings };
    if (value) {
      next.release = [value];
    } else {
      delete next.release;
    }
    onBindingsChange(next);
  };

  const handleModeChange = (mode: string) => {
    const updated: Record<string, unknown> = { ...press };
    // Set or clear mode
    if (mode === "tap") {
      delete updated.mode;
    } else {
      updated.mode = mode;
    }
    // Clean mode-specific fields
    if (mode !== "toggle") {
      delete updated.off_action; delete updated.toggle_key;
      delete updated.toggle_value; delete updated.on_label; delete updated.off_label;
    }
    if (mode !== "hold_repeat") delete updated.hold_repeat_ms;
    if (mode !== "tap_hold") { delete updated.hold_action; delete updated.hold_threshold_ms; }
    // When switching away from tap mode, drop extra actions
    const keepExtras = mode === "tap" ? extraActions : [];
    onBindingsChange({ ...bindings, press: pressListWith(leading, [updated, ...keepExtras]) });
  };

  const summarizeAction = (action: Record<string, unknown> | null | undefined): string => {
    if (!action) return "Not configured";
    // A half-built action (type picked, targets not yet chosen) summarizes as
    // "Incomplete" — never interpolate missing parts into "undefined.undefined".
    if (action.action === "macro") {
      // The id is generated and shown nowhere else, so a header reading
      // "Macro: macro_17887078835..." truncated tells the reader nothing.
      return action.macro ? `Macro: ${macroLabel(action.macro, project.macros)}` : "Incomplete";
    }
    if (action.action === "device.command") {
      return action.device && action.command ? commandWords(String(action.device), String(action.command)) : "Incomplete";
    }
    if (action.action === "state.set") {
      if (!action.key) return "Incomplete";
      return String(action.key).startsWith("ui.") && action.value === null
        ? `${action.key} cleared`
        : `Set ${action.key}`;
    }
    const own = OWN_SUMMARIES.get(String(action.action));
    if (own) return own(action);
    if (action.action === "event.emit") return action.event ? `Emit ${action.event}` : "Incomplete";
    return String(action.action || "Configured");
  };

  // Build the list of sections to show based on mode
  type Section = {
    id: string; label: string; type: "action" | "feedback" | "action_nested"; hint?: string;
  };
  const sections: Section[] = [];

  if (currentMode === "tap") {
    sections.push({ id: "press", label: "Press Action", type: "action" });
  } else if (currentMode === "toggle") {
    sections.push({ id: "press", label: "On Action", type: "action" });
    sections.push({ id: "off_action", label: "Off Action", type: "action_nested" });
  } else if (currentMode === "hold_repeat") {
    sections.push({ id: "press", label: "Action", type: "action" });
  } else if (currentMode === "tap_hold") {
    sections.push({ id: "press", label: "Tap Action", type: "action" });
    sections.push({ id: "hold_action", label: "Long Press Action", type: "action_nested" });
  }

  // Every mode: the panel sends ui.release at the end of any press and the
  // runtime runs do.release for it, so a mode that hid the row hid an action
  // that was firing. Hold Repeat is where it earns its keep -- a device driven
  // continuously runs until it is told to stop.
  if (showRelease) {
    sections.push({
      id: "release", label: "Release Action", type: "action",
      hint: "Fires once when the press ends, in any mode. This is where a button that "
        + "drives something continuously sends its stop.",
    });
  }

  sections.push({ id: "feedback", label: "Visual Feedback", type: "feedback" });

  // Get the action value for a section
  const getActionValue = (sectionId: string): Record<string, unknown> | null => {
    if (sectionId === "press") {
      // Return press binding minus mode/config fields (just the action)
      return pressActionFields(press);
    }
    if (sectionId === "off_action") return offAction;
    if (sectionId === "hold_action") return holdAction;
    if (sectionId === "release") {
      const releaseArr = Array.isArray(bindings.release) ? bindings.release : [];
      return releaseArr[0] ?? null;
    }
    return null;
  };

  const setActionValue = (sectionId: string, value: Record<string, unknown> | null) => {
    if (sectionId === "press") {
      // Merge action fields into the first action, keeping mode/config. Removing
      // the action promotes the next additional action instead of
      // discarding the rest of the press list.
      const rebuilt = pressAfterActionEdit(press, extraActions, value);
      onBindingsChange({ ...bindings, press: rebuilt && pressListWith(leading, rebuilt) });
    } else if (sectionId === "off_action") {
      updatePress({ off_action: value ?? undefined });
    } else if (sectionId === "hold_action") {
      updatePress({ hold_action: value ?? undefined });
    } else if (sectionId === "release") {
      updateRelease(value);
    }
  };

  const getSummary = (sectionId: string): string => {
    if (sectionId === "feedback") {
      const fb = bindings.feedback as Record<string, unknown> | undefined;
      return fb?.key ? `State: ${fb.key}` : "Not configured";
    }
    return summarizeAction(getActionValue(sectionId));
  };

  const labelBlock =
    showLabel && onLabelChange ? (
      <div key="label">
        <label style={sectionLabelStyle}>Button Label</label>
        <input
          type="text"
          value={label ?? ""}
          placeholder="Text shown on the button"
          onChange={(e) => onLabelChange(e.target.value)}
          style={inputStyle}
        />
      </div>
    ) : null;

  const modeBlock = (
      <div key="mode">
        <label style={sectionLabelStyle}>{surfaceOrder ? "Press Style" : "Button Mode"}</label>
        <select
          value={currentMode}
          onChange={(e) => handleModeChange(e.target.value)}
          style={inputStyle}
        >
          <option value="tap">Tap: fires once on press</option>
          <option value="toggle">Toggle: on/off based on current state</option>
          <option value="hold_repeat">Hold Repeat: fires repeatedly while held</option>
          <option value="tap_hold">Tap / Long Press: different actions by press duration</option>
        </select>

        {/* Mode-specific settings */}
        {currentMode === "hold_repeat" && (
          <div style={{ marginTop: "var(--space-xs)", display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
            <span style={hintStyle}>Repeat every</span>
            <input
              type="number"
              value={pressTiming(press.hold_repeat_ms, "hold_repeat_ms")}
              min={50} max={2000} step={50}
              onChange={(e) => updatePress({ hold_repeat_ms: pressTiming(parseInt(e.target.value), "hold_repeat_ms") })}
              style={{ ...inputStyle, width: 70 }}
            />
            <span style={hintStyle}>ms</span>
          </div>
        )}
        {currentMode === "tap_hold" && (
          <div style={{ marginTop: "var(--space-xs)", display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
            <span style={hintStyle}>Long press threshold</span>
            <input
              type="number"
              value={pressTiming(press.hold_threshold_ms, "hold_threshold_ms")}
              min={200} max={3000} step={100}
              onChange={(e) => updatePress({ hold_threshold_ms: pressTiming(parseInt(e.target.value), "hold_threshold_ms") })}
              style={{ ...inputStyle, width: 70 }}
            />
            <span style={hintStyle}>ms</span>
          </div>
        )}
        {currentMode === "toggle" && (
          <div style={{
            marginTop: "var(--space-sm)", padding: "var(--space-md)",
            borderRadius: "var(--border-radius)", border: "1px solid var(--border-color)",
            display: "flex", flexDirection: "column", gap: "var(--space-sm)",
          }}>
            <div>
              <label style={hintStyle}>State key to watch</label>
              <VariableKeyPicker
                value={toggleKey}
                onChange={(key) => {
                  // Auto-detect boolean and set toggle_value
                  const live = useConnectionStore.getState().liveState[key];
                  const isBool = live === true || live === false;
                  updatePress({
                    toggle_key: key,
                    toggle_value: isBool ? true : (live !== undefined ? live : ""),
                  });
                }}
                placeholder="Pick a state key..."
              />
            </div>
            {toggleKey && (
              <div>
                <label style={hintStyle}>Value that means "on"</label>
                {(toggleLiveValue === true || toggleLiveValue === false) ? (
                  <div style={{ display: "flex", gap: "var(--space-sm)" }}>
                    {[true, false].map((v) => (
                      <button
                        key={String(v)}
                        onClick={() => updatePress({ toggle_value: v })}
                        style={{
                          flex: 1, padding: "5px 10px", borderRadius: "var(--border-radius)",
                          fontSize: "var(--font-size-sm)", cursor: "pointer",
                          fontWeight: String(toggleValue) === String(v) ? 600 : 400,
                          background: String(toggleValue) === String(v) ? "var(--accent-bg)" : "var(--bg-hover)",
                          color: String(toggleValue) === String(v) ? "var(--text-on-accent, #fff)" : "var(--text-secondary)",
                          border: "1px solid " + (String(toggleValue) === String(v) ? "var(--accent)" : "var(--border-color)"),
                        }}
                      >
                        {booleanWord(v)}
                      </button>
                    ))}
                  </div>
                ) : (
                  <input
                    value={String(toggleValue ?? "")}
                    onChange={(e) => {
                      let parsed: unknown = e.target.value;
                      if (parsed === "true") parsed = true;
                      else if (parsed === "false") parsed = false;
                      updatePress({ toggle_value: parsed });
                    }}
                    placeholder="Value that means on"
                    style={inputStyle}
                  />
                )}
              </div>
            )}
            {toggleKey && showToggleLabels && (
              <div style={{ display: "flex", gap: "var(--space-sm)" }}>
                <div style={{ flex: 1 }}>
                  <label style={hintStyle}>On Label</label>
                  <input
                    value={toggleOnLabel}
                    onChange={(e) => updatePress({ on_label: e.target.value })}
                    placeholder="e.g. Turn Off"
                    style={inputStyle}
                  />
                </div>
                <div style={{ flex: 1 }}>
                  <label style={hintStyle}>Off Label</label>
                  <input
                    value={toggleOffLabel}
                    onChange={(e) => updatePress({ off_label: e.target.value })}
                    placeholder="e.g. Turn On"
                    style={inputStyle}
                  />
                </div>
              </div>
            )}
            {toggleKey && toggleIsActive !== null && (
              <div style={{
                display: "flex", alignItems: "center", gap: "var(--space-sm)",
                padding: "4px 8px", borderRadius: "var(--border-radius)",
                background: "var(--bg-hover)", fontSize: 11,
              }}>
                <span style={{ color: "var(--text-muted)" }}>Current:</span>
                <span style={{ fontWeight: 600 }}>{valueText(toggleLiveValue)}</span>
                <span style={{
                  marginLeft: "auto", fontWeight: 500,
                  color: toggleIsActive ? "var(--color-success, #4caf50)" : "var(--text-muted)",
                }}>
                  {toggleIsActive ? "ON" : "OFF"}
                </span>
              </div>
            )}
            {toggleKey && !surfaceOrder && (
              <div style={{ ...hintStyle, lineHeight: 1.4 }}>
                On the panel the button lights in the accent color while this state is
                on. For your own colors or words, add an <strong>Appearance</strong>
                {" "}binding under Shows.
              </div>
            )}
            {!toggleKey && (
              <div style={{
                fontSize: 11, padding: "6px 8px", borderRadius: "var(--border-radius)",
                background: "var(--color-warning-bg, #fff3e0)", color: "var(--color-warning, #e65100)",
                display: "flex", alignItems: "center", gap: 6,
              }}>
                <span style={{ fontSize: 14 }}>&#9888;</span>
                <span>Toggle requires a state key. Without one, this button will act as a regular tap button.</span>
              </div>
            )}
          </div>
        )}
      </div>
  );

  const renderSection = (section: Section) => {
        const isExpanded = expandedSlot === section.id;
        const summary = getSummary(section.id);
        const isConfigured = summary !== "Not configured";

        return (
          <div
            key={section.id}
            style={{
              border: "1px solid var(--border-color)",
              borderRadius: "var(--border-radius)",
              overflow: "hidden",
            }}
          >
            <button
              onClick={() => setExpandedSlot(isExpanded ? null : section.id)}
              style={{
                display: "flex", alignItems: "center", justifyContent: "space-between",
                width: "100%", padding: "6px 10px", fontSize: "var(--font-size-sm)",
                background: "var(--bg-surface)", textAlign: "left", cursor: "pointer",
              }}
            >
              <span style={{ fontWeight: 500 }}>{section.label}</span>
              <span style={{
                fontSize: 11, maxWidth: 160, overflow: "hidden",
                textOverflow: "ellipsis", whiteSpace: "nowrap",
                color: isConfigured ? "var(--accent)" : "var(--text-muted)",
              }}>
                {summary}
              </span>
            </button>

            {isExpanded && (
              <div style={{
                padding: "var(--space-sm)",
                background: "var(--bg-base, var(--bg-primary))",
                borderTop: "1px solid var(--border-color)",
              }}>
                {section.type === "feedback" ? (
                  <FeedbackBindingEditor
                    value={(bindings.feedback as Record<string, unknown>) ?? null}
                    onChange={(v) => updateFeedback(v)}
                    onClear={() => updateFeedback(null)}
                    showConditionalLabel={true}
                    showImageField={true}
                  />
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
                    {section.hint && (
                      <div style={{ ...hintStyle, lineHeight: 1.4 }}>{section.hint}</div>
                    )}
                    <ActionPicker
                      value={getActionValue(section.id)}
                      project={project}
                      onChange={(v) => setActionValue(section.id, v)}
                      allowedActions={allowedActions}
                      navigateOptions={navigateOptions}
                      variablesOnly={variablesOnly}
                    />
                    <div style={{ display: "flex", gap: "var(--space-sm)", alignSelf: "flex-start" }}>
                      <ActionTestButton action={getActionValue(section.id)} size="md" />
                      {getActionValue(section.id) && (
                        <button
                          onClick={() => setActionValue(section.id, null)}
                          style={{
                            padding: "4px 8px", borderRadius: "var(--border-radius)",
                            fontSize: "var(--font-size-sm)", color: "var(--color-error)",
                            background: "transparent", border: "1px solid var(--border-color)",
                            cursor: "pointer",
                          }}
                        >
                          Remove
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        );
  };

  // Extra actions (tap mode only). The list mechanic — a picker per action,
  // add, remove, reorder, Test — is the shared one, so this and the slider-side
  // editor cannot drift into offering different affordances again.
  const extrasBlock = currentMode === "tap" ? (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      {extraActions.length > 0 && (
        <label style={{ ...sectionLabelStyle, marginBottom: 0 }}>Additional Actions</label>
      )}
      <ActionListEditor
        actions={extraActions}
        project={project}
        onChange={(next) => onBindingsChange({ ...bindings, press: pressListWith(leading, [press, ...next]) })}
        // The primary action is Action 1 and lives in its own section above.
        numberFrom={1}
        numberSingle
        boxed
        removeSingle
        canAdd={!!getActionValue("press")}
        allowedActions={allowedActions}
        navigateOptions={navigateOptions}
        variablesOnly={variablesOnly}
      />
    </div>
  ) : null;

  const actionSections = sections.filter((s) => s.type !== "feedback");
  const feedbackSections = sections.filter((s) => s.type === "feedback");

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-md)" }}>
      {surfaceOrder ? (
        <>
          {actionSections.map(renderSection)}
          {extrasBlock}
          {labelBlock}
          {modeBlock}
          {showFeedback && feedbackSections.map(renderSection)}
        </>
      ) : (
        <>
          {labelBlock}
          {modeBlock}
          {(showFeedback ? sections : actionSections).map(renderSection)}
          {extrasBlock}
        </>
      )}
    </div>
  );
}

const sectionLabelStyle: React.CSSProperties = {
  fontSize: 12, fontWeight: 600,
  color: "var(--text-secondary)",
  marginBottom: "var(--space-xs)", display: "block",
};

const inputStyle: React.CSSProperties = {
  width: "100%",
  padding: "var(--space-sm) var(--space-md)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-surface)",
  color: "var(--text-primary)",
  fontSize: "var(--font-size-sm)",
};

const hintStyle: React.CSSProperties = {
  fontSize: 11, color: "var(--text-muted)",
};
