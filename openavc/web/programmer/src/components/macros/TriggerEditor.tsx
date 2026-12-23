/**
 * Per-trigger-type editors + conditions + advanced settings.
 *
 * A delay, debounce or cooldown takes the floor and the blank the project
 * schema declares for it (projectValues.gen.ts), so a box never offers a
 * value the save refuses, and shows what a trigger saved without one waits.
 */
import { Fragment, useState } from "react";
import { Trash2, ChevronDown, ChevronRight, Plus, HelpCircle } from "lucide-react";
import { PROJECT_VALUES } from "../../api/projectValues.gen";
import { FIRING_CONTEXTS, type FiringContext } from "../../api/firingContext.gen";
import { SCRIPT_EVENTS } from "../../api/scriptApi.gen";
import type { TriggerConfig, TriggerCondition, VariableConfig } from "../../api/types";
import { useProjectStore } from "../../store/projectStore";
import { useConnectionStore } from "../../store/connectionStore";
import { evalOperator, readValue, readsNoValue, referencedKey } from "../../api/conditionEval";
import { VariableKeyPicker } from "../shared/VariableKeyPicker";
import {
  STATE_OPERATOR_WORDS,
  CONDITION_OPERATOR_WORDS,
  CRON_PRESETS,
  CRON_EXAMPLES,
  describeCron,
  EVENT_CATEGORIES,
  cronFieldInt,
  getCronActiveDays,
  detectCronPreset,
  cronWithDays,
  detectEventCategory,
} from "./triggerHelpers";
import { CRON_FAULT_SENTENCES, cronFault } from "./cronRule";
import { BooleanOptions } from "../shared/BooleanOptions";
import { ComparedWith } from "../shared/ComparedWith";
import { guardVerdict, holdsNow, isFiredField, readsWhatFired, type GuardVerdict } from "./guardReading";
import { quotedValueText } from "../shared/booleanWords";
import { NumericInput } from "../shared/NumericInput";
import { operatorPicker } from "./operatorChoices";
import { ConditionGroupsNote, withoutGroups } from "./ConditionGroupsNote";
import { stepWord } from "../../api/projectValues";

// A trigger's Overlap words and blank are the project schema's, from the
// generated table; only the word a person reads for each is written here.
const OVERLAP = PROJECT_VALUES.TriggerConfig.overlap;
export const TRIGGER_OVERLAP_LABELS: Record<(typeof OVERLAP.words)[number], string> = {
  skip: "Skip (recommended)",
  queue: "Queue",
  allow: "Allow concurrent",
};

interface TriggerEditorProps {
  trigger: TriggerConfig;
  onChange: (updated: TriggerConfig) => void;
}

export function TriggerEditor({ trigger, onChange }: TriggerEditorProps) {
  const [showAdvanced, setShowAdvanced] = useState(false);

  const update = (patch: Partial<TriggerConfig>) => {
    onChange({ ...trigger, ...patch });
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-md)" }}>
      {/* Type-specific editor */}
      {trigger.type === "schedule" && (
        <ScheduleEditor trigger={trigger} onChange={update} />
      )}
      {trigger.type === "state_change" && (
        <StateChangeEditor trigger={trigger} onChange={update} />
      )}
      {trigger.type === "event" && (
        <EventEditor trigger={trigger} onChange={update} />
      )}
      {trigger.type === "startup" && (
        <StartupEditor trigger={trigger} onChange={update} />
      )}
      <MacroCanRead type={trigger.type} event={trigger.event_pattern} />

      {/* Conditions (shared) */}
      <ConditionsEditor
        triggerType={trigger.type}
        conditions={trigger.conditions ?? []}
        onChange={(conditions) => update({ conditions })}
      />

      {/* Advanced */}
      <div>
        <div
          onClick={() => setShowAdvanced(!showAdvanced)}
          style={{
            display: "flex",
            alignItems: "center",
            gap: "var(--space-xs)",
            cursor: "pointer",
            fontSize: "var(--font-size-sm)",
            color: "var(--text-muted)",
            textTransform: "uppercase",
            letterSpacing: "0.5px",
            fontWeight: 600,
          }}
        >
          {showAdvanced ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          Advanced
        </div>
        {showAdvanced && (
          <div style={{ marginTop: "var(--space-sm)", display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
            <div style={rowStyle}>
              <label style={labelStyle}>Overlap</label>
              <select
                value={stepWord(OVERLAP, trigger.overlap)}
                onChange={(e) => update({ overlap: e.target.value })}
                style={inputStyle}
              >
                {Object.entries(TRIGGER_OVERLAP_LABELS).map(([word, label]) => (
                  <option key={word} value={word}>{label}</option>
                ))}
              </select>
            </div>
            <div style={rowStyle}>
              <label style={labelStyle}>Cooldown</label>
              <SecondsBox trigger={trigger} field="cooldown_seconds" onChange={update} />
              <span style={unitStyle}>seconds</span>
            </div>
            <div style={hintStyle}>
              Cooldown prevents the trigger from firing more than once within this window.
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// --- Schedule Editor ---

export function ScheduleEditor({
  trigger,
  onChange,
}: {
  trigger: TriggerConfig;
  onChange: (patch: Partial<TriggerConfig>) => void;
}) {
  const cron = trigger.cron ?? "";
  const fault = cronFault(cron);
  const parts = cron.split(/\s+/);
  const hasValidParts = parts.length === 5;

  // Time shown in the preset editors. Non-simple fields (steps, ranges)
  // fall back to defaults instead of NaN / truncated parses.
  const currentHour = hasValidParts ? cronFieldInt(parts[1], 18) : 18;
  const currentMinute = hasValidParts ? cronFieldInt(parts[0], 0) : 0;

  const [presetIdx, setPresetIdx] = useState(() => detectCronPreset(cron));
  const [showRaw, setShowRaw] = useState(false);
  const [showFieldEditor, setShowFieldEditor] = useState(false);
  const [showExamples, setShowExamples] = useState(false);

  const handlePresetChange = (idx: number) => {
    setPresetIdx(idx);
    if (idx < CRON_PRESETS.length) {
      const newCron = CRON_PRESETS[idx].make(currentHour, currentMinute);
      if (newCron) onChange({ cron: newCron });
    }
  };

  const handleTimeChange = (hour: number, minute: number) => {
    if (presetIdx < CRON_PRESETS.length && presetIdx !== 3 && presetIdx !== 4) {
      onChange({ cron: CRON_PRESETS[presetIdx].make(hour, minute) });
    }
  };

  // Day toggles for weekday view
  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const DAY_VALUES = [1, 2, 3, 4, 5, 6, 0]; // cron day numbers

  const toggleDay = (dayNum: number) => {
    const active = getCronActiveDays(cron);
    if (!active) return;
    if (active.has(dayNum)) active.delete(dayNum);
    else active.add(dayNum);
    if (active.size === 0) return;
    // Swap only the day-of-week field; minute/hour/day/month stay verbatim
    // so stepped or ranged schedules keep their cadence.
    onChange({ cron: cronWithDays(cron, [...active]) });
    setPresetIdx(4); // Switch to custom since user is manually toggling
  };

  // Field-by-field cron editing (8.4)
  // The five boxes rebuild a five-field cron; a longer cron or an alias is
  // edited as written.
  const fieldsReadable = !cron || hasValidParts;
  const cronFields = hasValidParts ? parts : ["*", "*", "*", "*", "*"];
  const updateField = (fieldIdx: number, value: string) => {
    const newParts = [...cronFields];
    newParts[fieldIdx] = value || "*";
    onChange({ cron: newParts.join(" ") });
    setPresetIdx(4);
  };

  const activeDays = getCronActiveDays(cron);

  const FIELD_LABELS = [
    { label: "Minute", hint: "0-59, */5, 0,30", placeholder: "*" },
    { label: "Hour", hint: "0-23, 8-17, */2", placeholder: "*" },
    { label: "Day", hint: "1-31, 1,15", placeholder: "*" },
    { label: "Month", hint: "1-12", placeholder: "*" },
    { label: "Weekday", hint: "0-7 (0,7=Sun), 1-5", placeholder: "*" },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      <div style={rowStyle}>
        <label style={labelStyle}>Preset</label>
        <select
          value={presetIdx}
          onChange={(e) => handlePresetChange(Number(e.target.value))}
          style={inputStyle}
        >
          {CRON_PRESETS.map((p, i) => (
            <option key={i} value={i}>{p.label}</option>
          ))}
        </select>
      </div>

      {/* Day toggles */}
      {presetIdx !== 3 && activeDays && (
        <div style={{ display: "flex", gap: 4, marginLeft: 78 }}>
          {DAYS.map((day, i) => (
            <button
              key={day}
              onClick={() => toggleDay(DAY_VALUES[i])}
              style={{
                padding: "2px 8px",
                borderRadius: 4,
                border: "1px solid var(--border-color)",
                background: activeDays.has(DAY_VALUES[i]) ? "var(--accent-bg)" : "transparent",
                color: activeDays.has(DAY_VALUES[i]) ? "#fff" : "var(--text-secondary)",
                fontSize: 11,
                cursor: "pointer",
                fontWeight: activeDays.has(DAY_VALUES[i]) ? 600 : 400,
              }}
            >
              {day}
            </button>
          ))}
        </div>
      )}

      {/* Time */}
      {presetIdx !== 3 && presetIdx !== 4 && (
        <div style={rowStyle}>
          <label style={labelStyle}>Time</label>
          <input
            type="number"
            min={0}
            max={23}
            value={currentHour}
            onChange={(e) => handleTimeChange(parseInt(e.target.value) || 0, currentMinute)}
            style={{ ...inputStyle, maxWidth: 60, textAlign: "center" }}
          />
          <span style={{ color: "var(--text-secondary)" }}>:</span>
          <input
            type="number"
            min={0}
            max={59}
            value={currentMinute}
            onChange={(e) => handleTimeChange(currentHour, parseInt(e.target.value) || 0)}
            style={{ ...inputStyle, maxWidth: 60, textAlign: "center" }}
          />
        </div>
      )}

      {/* Field-by-field editor (8.4) */}
      <div>
        <div
          onClick={() => setShowFieldEditor(!showFieldEditor)}
          style={{ fontSize: 11, color: "var(--text-muted)", cursor: "pointer" }}
        >
          {showFieldEditor ? "▾" : "▸"} Field-by-field editor
        </div>
        {showFieldEditor && !fieldsReadable && (
          <div style={{ ...hintStyle, marginTop: 6 }}>
            Edit this schedule in the raw cron expression below.
          </div>
        )}
        {showFieldEditor && fieldsReadable && (
          <div style={{ marginTop: 6, display: "flex", flexDirection: "column", gap: 4 }}>
            <div style={{ display: "flex", gap: 4 }}>
              {FIELD_LABELS.map((f, i) => (
                <div key={f.label} style={{ flex: 1, textAlign: "center" }}>
                  <div style={{ fontSize: 10, color: "var(--text-muted)", marginBottom: 2, fontWeight: 600 }}>{f.label}</div>
                  <input
                    type="text"
                    value={cronFields[i]}
                    onChange={(e) => updateField(i, e.target.value)}
                    placeholder={f.placeholder}
                    style={{
                      ...inputStyle,
                      width: "100%",
                      textAlign: "center",
                      fontFamily: "var(--font-mono)",
                      fontSize: 12,
                      padding: "3px 4px",
                    }}
                  />
                  <div style={{ fontSize: 9, color: "var(--text-muted)", marginTop: 1 }}>{f.hint}</div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Raw cron toggle */}
      <div>
        <div
          onClick={() => setShowRaw(!showRaw)}
          style={{ fontSize: 11, color: "var(--text-muted)", cursor: "pointer" }}
        >
          {showRaw ? "▾" : "▸"} Raw cron expression
        </div>
        {showRaw && (
          <input
            type="text"
            value={cron}
            onChange={(e) => {
              onChange({ cron: e.target.value });
              setPresetIdx(detectCronPreset(e.target.value));
            }}
            placeholder="0 18 * * 1-5"
            style={{ ...inputStyle, marginTop: 4, fontFamily: "var(--font-mono)", fontSize: 12 }}
          />
        )}
      </div>

      {/* Examples dropdown (8.5) */}
      <div>
        <div
          onClick={() => setShowExamples(!showExamples)}
          style={{ fontSize: 11, color: "var(--text-muted)", cursor: "pointer" }}
        >
          {showExamples ? "▾" : "▸"} Common examples
        </div>
        {showExamples && (
          <div style={{
            marginTop: 4,
            border: "1px solid var(--border-color)",
            borderRadius: "var(--border-radius)",
            overflow: "hidden",
          }}>
            {CRON_EXAMPLES.map((ex) => (
              <div
                key={ex.cron}
                onClick={() => { onChange({ cron: ex.cron }); setPresetIdx(4); setShowExamples(false); }}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "4px 8px",
                  fontSize: 11,
                  cursor: "pointer",
                  borderBottom: "1px solid var(--border-color)",
                }}
                onMouseEnter={(e) => (e.currentTarget.style.background = "var(--bg-hover)")}
                onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
              >
                <span style={{ color: "var(--text-primary)" }}>{ex.label}</span>
                <code style={{ fontSize: 10, color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>{ex.cron}</code>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Validation + Preview */}
      {cron && fault && (
        <div style={{ fontSize: 12, color: "var(--color-error, #f44336)", fontWeight: 500 }}>
          {CRON_FAULT_SENTENCES[fault]}
        </div>
      )}
      {cron && !fault && (
        <div style={{ fontSize: 12, color: "var(--accent)", fontWeight: 500 }}>
          {describeCron(cron)}
        </div>
      )}
      <ScheduleTimeZone />
    </div>
  );
}

/** The zone a schedule's times are read in: the system's clock, which can
 * differ from this browser's. */
export function ScheduleTimeZone() {
  const zone = useConnectionStore((s) => s.liveState["system.time_zone"]);
  if (typeof zone !== "string" || !zone) return null;
  return (
    <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
      This system's time zone: {zone}
    </div>
  );
}

// --- State Change Editor ---

function StateChangeEditor({
  trigger,
  onChange,
}: {
  trigger: TriggerConfig;
  onChange: (patch: Partial<TriggerConfig>) => void;
}) {
  const variables = useProjectStore((s) => s.project?.variables) ?? [];
  const picker = operatorPicker(trigger.state_operator, STATE_OPERATOR_WORDS, "state_trigger");
  const needsValue = !readsNoValue(picker.value, "state_trigger");

  // Determine variable type for value input
  const selectedVar = variableFor(trigger.state_key, variables);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      <div style={rowStyle}>
        <label style={labelStyle}>When</label>
        <VariableKeyPicker
          value={trigger.state_key ?? ""}
          onChange={(key) => onChange({ state_key: key })}
          showDeviceState
          placeholder="Select state key..."
          style={{ flex: 1 }}
        />
      </div>
      <div style={rowStyle}>
        <label style={labelStyle}>Operator</label>
        <select
          value={picker.value}
          onChange={(e) => onChange({ state_operator: e.target.value })}
          style={inputStyle}
        >
          {picker.choices.map((o) => (
            <option key={o.value} value={o.value}>{o.label}</option>
          ))}
        </select>
      </div>
      {needsValue && <StateValueBox trigger={trigger} variableType={selectedVar?.type} onChange={onChange} />}

      {/* Timing controls with help */}
      <TimingHelp />

      {/* Delay */}
      <div style={rowStyle}>
        <label style={labelStyle}>Delay</label>
        <SecondsBox trigger={trigger} field="delay_seconds" onChange={onChange} />
        <span style={unitStyle}>seconds</span>
      </div>
      <div style={hintStyle}>
        Wait this long, then re-check conditions before executing.
        Example: "Turn off projector 10 minutes after room empties."
      </div>

      {/* Debounce */}
      <div style={rowStyle}>
        <label style={labelStyle}>Debounce</label>
        <SecondsBox trigger={trigger} field="debounce_seconds" onChange={onChange} />
        <span style={unitStyle}>seconds</span>
      </div>
      <div style={hintStyle}>
        Restarts timer each time the value changes. Fires once changes stop.
        Example: "Wait for volume to settle before sending to DSP."
      </div>
    </div>
  );
}

// --- Event Editor ---

function EventEditor({
  trigger,
  onChange,
}: {
  trigger: TriggerConfig;
  onChange: (patch: Partial<TriggerConfig>) => void;
}) {
  const devices = useProjectStore((s) => s.project?.devices) ?? [];
  const macros = useProjectStore((s) => s.project?.macros) ?? [];

  // Open in the category that lists the saved event, so editing an existing
  // trigger shows the right dropdown instead of defaulting to Device Events.
  const [category, setCategory] = useState(() =>
    detectEventCategory(trigger.event_pattern, devices, macros),
  );

  const catDef = EVENT_CATEGORIES[category];
  const options = catDef?.options(devices, macros) ?? [];
  const isCustom = catDef?.label === "Custom";

  // Build all event suggestions for autocomplete (8.8)
  const allSuggestions = EVENT_CATEGORIES
    .filter((c) => c.label !== "Custom")
    .flatMap((c) => c.options(devices, macros));
  // Also add script events from configured scripts
  const scripts = useProjectStore((s) => s.project?.scripts) ?? [];
  for (const s of scripts) {
    allSuggestions.push({ label: `Script: ${s.id}`, pattern: `script.${s.id}` });
  }

  // Filter suggestions when typing custom pattern
  const customPattern = trigger.event_pattern ?? "";
  const filteredSuggestions = isCustom && customPattern
    ? allSuggestions.filter((s) =>
        s.pattern.toLowerCase().includes(customPattern.toLowerCase()) ||
        s.label.toLowerCase().includes(customPattern.toLowerCase())
      )
    : [];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      <div style={rowStyle}>
        <label style={labelStyle}>Category</label>
        <select
          value={category}
          onChange={(e) => setCategory(Number(e.target.value))}
          style={inputStyle}
        >
          {EVENT_CATEGORIES.map((c, i) => (
            <option key={i} value={i}>{c.label}</option>
          ))}
        </select>
      </div>

      {isCustom ? (
        <div style={{ position: "relative" }}>
          <div style={rowStyle}>
            <label style={labelStyle}>Pattern</label>
            <input
              type="text"
              value={trigger.event_pattern ?? ""}
              onChange={(e) => onChange({ event_pattern: e.target.value })}
              placeholder="Type to search all events..."
              list="event-autocomplete"
              style={{ ...inputStyle, fontFamily: "var(--font-mono)", fontSize: 12 }}
            />
          </div>
          <datalist id="event-autocomplete">
            {allSuggestions.map((s) => (
              <option key={s.pattern} value={s.pattern}>{s.label}</option>
            ))}
          </datalist>
          {filteredSuggestions.length > 0 && filteredSuggestions.length <= 10 && (
            <div style={{
              marginTop: 4,
              marginLeft: 78,
              fontSize: 11,
              color: "var(--text-muted)",
              display: "flex",
              flexWrap: "wrap",
              gap: 4,
            }}>
              {filteredSuggestions.slice(0, 8).map((s) => (
                <span
                  key={s.pattern}
                  onClick={() => onChange({ event_pattern: s.pattern })}
                  style={{
                    padding: "1px 6px",
                    borderRadius: 3,
                    background: "var(--bg-hover)",
                    cursor: "pointer",
                    fontFamily: "var(--font-mono)",
                    fontSize: 10,
                  }}
                  title={s.label}
                >
                  {s.pattern}
                </span>
              ))}
            </div>
          )}
        </div>
      ) : options.length > 0 ? (
        <div style={rowStyle}>
          <label style={labelStyle}>Event</label>
          <select
            value={trigger.event_pattern ?? ""}
            onChange={(e) => onChange({ event_pattern: e.target.value })}
            style={inputStyle}
          >
            <option value="">Select event...</option>
            {options.map((o) => (
              <option key={o.pattern} value={o.pattern}>{o.label}</option>
            ))}
          </select>
        </div>
      ) : (
        <div style={hintStyle}>
          No events available in this category. Add devices or macros first.
        </div>
      )}

      {trigger.event_pattern && (
        <div style={{ fontSize: 12, color: "var(--accent)", fontFamily: "var(--font-mono)" }}>
          {trigger.event_pattern}
        </div>
      )}
    </div>
  );
}

// --- Startup Editor ---

function StartupEditor({
  trigger,
  onChange,
}: {
  trigger: TriggerConfig;
  onChange: (patch: Partial<TriggerConfig>) => void;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)" }}>
      <div style={{ fontSize: 12, color: "var(--text-muted)", lineHeight: 1.4 }}>
        Runs when the system starts up. Use the delay to wait for devices to connect.
      </div>
      <div style={rowStyle}>
        <label style={labelStyle}>Delay</label>
        <SecondsBox trigger={trigger} field="delay_seconds" onChange={onChange} />
        <span style={unitStyle}>seconds</span>
      </div>
      <div style={hintStyle}>
        Wait for devices to connect before executing.
      </div>
    </div>
  );
}

// --- What the macro can read ---

/** The firing context each trigger type hands its macro, keyed by the type. */
const CONTEXT_BY_TYPE: Readonly<Record<string, FiringContext>> = FIRING_CONTEXTS;

/** The fields the events a pattern hears carry, where their table names them. */
function eventFields(event: string | null | undefined): { name: string; description: string }[] {
  const family = SCRIPT_EVENTS.find(({ pattern }) => event?.startsWith(pattern.slice(0, -1)));
  return family?.fields ?? [];
}

/** The `$trigger.<field>` values this trigger type hands its macro, from the
 *  firing context's table (value_resolver's FIRING_CONTEXTS, generated), and
 *  the event's own where its family names them. */
export function MacroCanRead({ type, event }: { type: string; event?: string | null }) {
  const context = CONTEXT_BY_TYPE[type];
  if (!context || context.fields.length === 0) return null;
  const carried = context.carries_payload ? eventFields(event) : [];
  const fields = [...context.fields, ...carried];
  const hasMore = context.carries_payload && carried.length === 0;
  return (
    <div style={{ fontSize: 12, color: "var(--text-muted)", lineHeight: 1.4 }}>
      The macro can read{" "}
      {fields.map((field, i) => (
        <span key={field.name}>
          {i > 0 && (i === fields.length - 1 && !hasMore ? " and " : ", ")}
          <code title={field.description}>$trigger.{field.name}</code>
        </span>
      ))}
      {hasMore && (
        <>
          , and every field of the event as <code>$trigger.&lt;name&gt;</code>
        </>
      )}
      .
    </div>
  );
}

// --- Delay, debounce and cooldown ---

/** Each time's floor and blank, as the project schema declares them. */
const SECONDS = PROJECT_VALUES.TriggerConfig;
type SecondsField = "delay_seconds" | "debounce_seconds" | "cooldown_seconds";

/** A time in seconds: a typed value below the floor comes back to it when
 *  the box is left, and a trigger saved without one shows the schema's. */
function SecondsBox({
  trigger,
  field,
  onChange,
}: {
  trigger: TriggerConfig;
  field: SecondsField;
  onChange: (patch: Partial<TriggerConfig>) => void;
}) {
  const rule = SECONDS[field];
  return (
    <NumericInput
      owner={`trigger ${trigger.id} ${field}`}
      min={rule.min}
      value={trigger[field] ?? rule.default}
      onCommit={(v) => {
        if (v !== undefined) onChange({ [field]: v });
      }}
      style={{ ...inputStyle, maxWidth: 100 }}
    />
  );
}

// --- Conditions Editor ---

function ConditionsEditor({
  triggerType,
  conditions,
  onChange,
}: {
  triggerType: string;
  conditions: TriggerCondition[];
  onChange: (conditions: TriggerCondition[]) => void;
}) {
  const addCondition = () => {
    onChange([...conditions, { key: "", operator: "eq", value: "" }]);
  };

  const updateCondition = (index: number, patch: Partial<TriggerCondition>) => {
    const updated = [...conditions];
    updated[index] = { ...updated[index], ...patch };
    onChange(updated);
  };

  const deleteCondition = (index: number) => {
    onChange(conditions.filter((_, i) => i !== index));
  };

  const replaceCondition = (index: number, cond: TriggerCondition) => {
    onChange(conditions.map((c, i) => (i === index ? cond : c)));
  };

  const variables = useProjectStore((s) => s.project?.variables) ?? [];

  return (
    <div>
      <div
        style={{
          fontSize: "var(--font-size-sm)",
          color: "var(--text-muted)",
          textTransform: "uppercase",
          letterSpacing: "0.5px",
          fontWeight: 600,
          marginBottom: "var(--space-sm)",
        }}
      >
        Conditions {conditions.length > 0 && `(${conditions.length})`}
      </div>
      <div style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: "var(--space-sm)" }}>
        Only run if ALL conditions are true
      </div>

      {conditions.map((cond, i) => (
        <Fragment key={i}>
          <GuardRow
            triggerType={triggerType}
            cond={cond}
            variables={variables}
            onUpdate={(patch) => updateCondition(i, patch)}
            onDelete={() => deleteCondition(i)}
          />
          <ConditionGroupsNote
            condition={cond}
            where="trigger"
            onRemove={() => replaceCondition(i, withoutGroups(cond))}
          />
        </Fragment>
      ))}

      <button
        onClick={addCondition}
        style={{
          display: "flex",
          alignItems: "center",
          gap: "var(--space-xs)",
          padding: "2px var(--space-sm)",
          borderRadius: "var(--border-radius)",
          border: "1px dashed var(--border-color)",
          background: "transparent",
          color: "var(--text-muted)",
          fontSize: 11,
          cursor: "pointer",
        }}
      >
        <Plus size={12} /> Add Condition
      </button>

      {/* Condition preview (8.9) */}
      <ConditionPreview conditions={conditions} />
    </div>
  );
}

/** One guard: its key (a state key, or a field of what fired the trigger, which
 *  its type hands over), its operator (the runtime's, operatorChoices.ts), its
 *  value and its remove button. */
function GuardRow({
  triggerType,
  cond,
  variables,
  onUpdate,
  onDelete,
}: {
  triggerType: string;
  cond: TriggerCondition;
  variables: VariableConfig[];
  onUpdate: (patch: Partial<TriggerCondition>) => void;
  onDelete: () => void;
}) {
  const picker = operatorPicker(cond.operator, CONDITION_OPERATOR_WORDS, "guard");
  const needsValue = !readsNoValue(picker.value, "guard");
  const isBoolean = variableFor(cond.key, variables)?.type === "boolean";

  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-xs)",
        marginBottom: "var(--space-xs)",
        padding: "var(--space-xs)",
        background: "var(--bg-surface)",
        border: "1px solid var(--border-color)",
        borderRadius: "var(--border-radius)",
      }}
    >
      <VariableKeyPicker
        value={cond.key}
        onChange={(key) => onUpdate({ key })}
        showDeviceState
        guardOf={triggerType}
        placeholder="Key..."
        style={{ flex: 1 }}
      />
      <select
        value={picker.value}
        onChange={(e) => onUpdate({ operator: e.target.value })}
        style={{ ...inputStyle, flex: "none", width: 100 }}
      >
        {picker.choices.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
      {needsValue && (
        <GuardValue value={cond.value} isBoolean={isBoolean} onChange={(value) => onUpdate({ value })} />
      )}
      <button
        onClick={onDelete}
        style={iconBtnStyle}
        title="Remove condition"
      >
        <Trash2 size={14} />
      </button>
    </div>
  );
}

/** A guard's value: true or false for a boolean variable, else a box whose
 *  text is read as `typedValue` reads it. */
function GuardValue({
  value,
  isBoolean,
  onChange,
}: {
  value: unknown;
  isBoolean: boolean;
  onChange: (value: unknown) => void;
}) {
  const style = { ...inputStyle, flex: "none", width: 80 } as const;
  if (isBoolean && referencedKey(value) === null) {
    return (
      <select value={valueBoxText(value)} onChange={(e) => onChange(e.target.value === "true")} style={style}>
        <option value="">...</option>
        <BooleanOptions />
      </select>
    );
  }
  return (
    <input
      type="text"
      value={valueBoxText(value)}
      onChange={(e) => onChange(typedValue(e.target.value))}
      placeholder="Value"
      style={style}
    />
  );
}

/** The project variable a `var.` key names, if any. */
function variableFor(key: string | undefined, variables: VariableConfig[]): VariableConfig | undefined {
  return key?.startsWith("var.") ? variables.find((v) => `var.${v.id}` === key) : undefined;
}

/** A value as its box shows it: blank for none. */
function valueBoxText(value: unknown): string {
  return value != null ? String(value) : "";
}

/** What a value box's text is saved as: true or false for those words, a
 *  number for a number, else the text. */
function typedValue(text: string): unknown {
  if (text === "true") return true;
  if (text === "false") return false;
  if (text !== "" && !isNaN(Number(text))) return Number(text);
  return text;
}

// --- Condition Preview (8.9) ---

export function ConditionPreview({ conditions }: { conditions: TriggerCondition[] }) {
  const liveState = useConnectionStore((s) => s.liveState);
  const connected = useConnectionStore((s) => s.connected);
  const currentState = liveState;

  if (!connected || conditions.length === 0) return null;

  // The runtime's own rule (conditionEval.ts mirrors condition_eval.py); an
  // operator it does not know does not pass, as the trigger engine treats it,
  // nor does a guard with a group, which it cannot check.
  // A value that names a key ($var.wanted) is read from the state, as a guard
  // reads it. A guard that reads what fired the trigger is judged when it
  // fires (guardReading.ts).
  const read = (key: string) => currentState[key];
  const judgeNow = (cond: TriggerCondition): boolean => {
    try {
      return evalOperator(cond.operator ?? "eq", read(cond.key), readValue(cond.value, read));
    } catch {
      return false;
    }
  };
  const evaluateCondition = (cond: TriggerCondition): boolean => holdsNow(cond, judgeNow);

  const verdict = guardVerdict(conditions, evaluateCondition);
  const look = VERDICT_LOOK[verdict];

  return (
    <div
      style={{
        marginTop: "var(--space-sm)",
        padding: "var(--space-xs) var(--space-sm)",
        borderRadius: "var(--border-radius)",
        border: `1px solid ${look.border}`,
        background: look.background,
        fontSize: 11,
      }}
    >
      <div style={{
        fontWeight: 600,
        color: look.color,
        marginBottom: conditions.length > 1 ? 4 : 0,
      }}>
        Evaluated now: {look.words}
      </div>
      {conditions.map((cond, i) => (
        <PreviewRow key={i} cond={cond} passes={evaluateCondition(cond)} read={read} />
      ))}
    </div>
  );
}

/** How the preview says each verdict: its words and its colours. */
const VERDICT_LOOK: Readonly<Record<GuardVerdict, {
  words: string; color: string; border: string; background: string;
}>> = {
  fires: {
    words: "ALL TRUE, trigger would fire",
    color: "#10b981", border: "rgba(16,185,129,0.3)", background: "rgba(16,185,129,0.06)",
  },
  fails: {
    words: "FALSE, trigger would not fire",
    color: "#ef4444", border: "rgba(239,68,68,0.3)", background: "rgba(239,68,68,0.06)",
  },
  so_far: {
    words: "TRUE so far, the rest is known when the trigger fires",
    color: "var(--text-secondary)", border: "var(--border-color)", background: "transparent",
  },
  when_it_fires: {
    words: "known when the trigger fires",
    color: "var(--text-secondary)", border: "var(--border-color)", background: "transparent",
  },
};

/** A State Change trigger's value: true or false for a boolean variable, else
 *  a text box; a value that names a key ($var.wanted) keeps the text box
 *  whatever the key's type, and says which key it is compared with. */
function StateValueBox({ trigger, variableType, onChange }: {
  trigger: TriggerConfig;
  variableType: string | undefined;
  onChange: (patch: Partial<TriggerConfig>) => void;
}) {
  const named = referencedKey(trigger.state_value);
  const box = variableType === "boolean" && named === null ? (
    <select
      value={valueBoxText(trigger.state_value)}
      onChange={(e) => onChange({ state_value: e.target.value === "true" })}
      style={inputStyle}
    >
      <option value="">Select...</option>
      <BooleanOptions />
    </select>
  ) : (
    <input
      type="text"
      value={valueBoxText(trigger.state_value)}
      onChange={(e) => onChange({ state_value: typedValue(e.target.value) })}
      placeholder="Value"
      style={inputStyle}
    />
  );
  return (
    <>
      <div style={rowStyle}>
        <label style={labelStyle}>Value</label>
        {box}
      </div>
      {named && (
        <div style={{ fontSize: 11, paddingLeft: 2 }}>
          <ComparedWith stateKey={named} />
        </div>
      )}
    </>
  );
}

/** One guard in the preview: whether it passes (? for one that reads what
 *  fired the trigger), its key and what it holds, and the key its value names
 *  with what that holds. */
function PreviewRow({ cond, passes, read }: {
  cond: TriggerCondition;
  passes: boolean;
  read: (key: string) => unknown;
}) {
  const named = referencedKey(cond.value);
  const pending = readsWhatFired(cond);
  return (
    <div style={{
      display: "flex",
      alignItems: "center",
      gap: "var(--space-xs)",
      color: "var(--text-secondary)",
      padding: "1px 0",
    }}>
      <span style={{ color: pending ? "var(--text-muted)" : passes ? "#10b981" : "#ef4444", fontWeight: 600 }}>
        {pending ? "?" : passes ? "T" : "F"}
      </span>
      <KeyReading stateKey={cond.key} read={read} />
      {named && (
        <>
          <span style={{ color: "var(--text-muted)" }}>vs</span>
          <KeyReading stateKey={named} read={read} />
        </>
      )}
    </div>
  );
}

/** A key and what it holds now, or for a field of what fired the trigger,
 *  that it is known when it fires. */
function KeyReading({ stateKey, read }: { stateKey: string; read: (key: string) => unknown }) {
  if (!isFiredField(stateKey)) return <StateReading stateKey={stateKey} value={read(stateKey)} />;
  return (
    <>
      <code style={{ fontFamily: "var(--font-mono)", fontSize: 10 }}>{stateKey}</code>
      <span style={{ color: "var(--text-muted)" }}>known when it fires</span>
    </>
  );
}

/** A key and what it holds now. */
function StateReading({ stateKey, value }: { stateKey: string; value: unknown }) {
  return (
    <>
      <code style={{ fontFamily: "var(--font-mono)", fontSize: 10 }}>{stateKey}</code>
      <span style={{ color: "var(--text-muted)" }}>
        = {value === undefined ? <em>undefined</em> : quotedValueText(value)}
      </span>
    </>
  );
}

// --- Timing Help Component ---

function TimingHelp() {
  const [expanded, setExpanded] = useState(false);
  return (
    <div>
      <div
        onClick={() => setExpanded(!expanded)}
        style={{
          display: "flex", alignItems: "center", gap: 4,
          cursor: "pointer", fontSize: 11, color: "var(--text-muted)",
        }}
      >
        <HelpCircle size={12} />
        <span style={{ textDecoration: "underline" }}>How do delay, debounce, and cooldown work?</span>
      </div>
      {expanded && (
        <div style={{
          marginTop: 6, padding: "var(--space-sm)", borderRadius: 4,
          background: "rgba(138,180,147,0.06)", border: "1px solid rgba(138,180,147,0.15)",
          fontSize: 11, color: "var(--text-secondary)", lineHeight: 1.6,
        }}>
          <div style={{ marginBottom: 6 }}>
            <strong>Debounce</strong> &mdash; Waits for the value to stop changing. Each new change resets the timer. Fires once after the value settles. Use for flickering sensors or rapid adjustments.
          </div>
          <div style={{ marginBottom: 6 }}>
            <strong>Delay</strong> &mdash; Waits a set time after the debounce settles, then re-checks the condition before firing. If the condition is no longer true, the trigger is skipped. Use for "turn off after X minutes of inactivity."
          </div>
          <div style={{ marginBottom: 6 }}>
            <strong>Cooldown</strong> (in Advanced) &mdash; After the trigger fires, prevents it from firing again for this many seconds. Use to avoid rapid re-triggering.
          </div>
          <div style={{ fontStyle: "italic", color: "var(--text-muted)" }}>
            Order: State changes → Debounce → Delay (re-check) → Fire → Cooldown
          </div>
        </div>
      )}
    </div>
  );
}

// --- Shared styles ---

const rowStyle: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "var(--space-sm)",
};

const labelStyle: React.CSSProperties = {
  fontSize: "var(--font-size-sm)",
  color: "var(--text-secondary)",
  minWidth: 70,
  flexShrink: 0,
};

const inputStyle: React.CSSProperties = {
  flex: 1,
  padding: "4px 8px",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  color: "var(--text-primary)",
  fontSize: "var(--font-size-sm)",
};

const unitStyle: React.CSSProperties = {
  fontSize: 11,
  color: "var(--text-muted)",
  flexShrink: 0,
};

const hintStyle: React.CSSProperties = {
  fontSize: 11,
  color: "var(--text-muted)",
  fontStyle: "italic",
  marginTop: -4,
  marginLeft: 78,
};

const iconBtnStyle: React.CSSProperties = {
  display: "flex",
  padding: 2,
  borderRadius: "var(--border-radius)",
  background: "transparent",
  color: "var(--text-muted)",
  border: "none",
  cursor: "pointer",
};
