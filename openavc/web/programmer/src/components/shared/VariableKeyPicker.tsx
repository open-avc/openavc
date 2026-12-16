/**
 * Searchable state key picker with grouped dropdown, live values, and inline variable creation.
 * Used in macro editors, UI Builder binding editors, and anywhere a state key is selected.
 */
import { useState, useEffect, useMemo } from "react";
import { Plus } from "lucide-react";
import type { VariableConfig } from "../../api/types";
import { useProjectStore } from "../../store/projectStore";
import { useConnectionStore } from "../../store/connectionStore";
import { CopyButton } from "./CopyButton";
import { groupLabel, offeredLiveKeys, peerKeyEntry, triggerFieldRows, typedTriggerFieldRow } from "./variableKeyPickerHelpers";
import { usePeerNames } from "./peerNames";
import { uiOverridesFor } from "./uiOverrideProperties";
import { showError } from "../../store/toastStore";
import { getDevice, listChildEntities } from "../../api/restClient";
import {
  SearchableDropdown,
  dropdownRowStyle,
  dropdownGroupHeaderStyle,
  dropdownTypeBadgeStyle,
  dropdownEmptyHintStyle,
} from "./SearchableDropdown";
import { BooleanOptions } from "./BooleanOptions";
import { valueText } from "./booleanWords";

/** Session cache of device state-variable labels (deviceId -> suffix ->
 *  friendly label), filled lazily the first time a picker opens. Display-only:
 *  a missing or stale entry just means the row shows the raw suffix. Uses the
 *  per-device endpoints because instance-building drivers only populate
 *  state_variables on the live instance, not at class level. Child-entity
 *  keys (input.01.fader_db) resolve to "<child> · <var>" labels from the
 *  children payload's schemas. */
const deviceVarLabelCache = new Map<string, Record<string, string>>();
const labelFetchInflight = new Map<string, Promise<void>>();

function fetchDeviceVarLabels(deviceId: string): Promise<void> {
  if (deviceVarLabelCache.has(deviceId)) return Promise.resolve();
  let p = labelFetchInflight.get(deviceId);
  if (!p) {
    p = Promise.all([
      getDevice(deviceId),
      listChildEntities(deviceId).catch(() => null),
    ])
      .then(([info, kids]) => {
        const vars =
          (info.driver_info as { state_variables?: Record<string, { label?: string }> } | undefined)
            ?.state_variables ?? {};
        const labels: Record<string, string> = {};
        for (const [k, v] of Object.entries(vars)) {
          if (v?.label) labels[k] = v.label;
        }
        if (kids) {
          for (const [ctype, tdef] of Object.entries(kids.child_entity_types ?? {})) {
            for (const child of kids.children?.[ctype] ?? []) {
              const schema = child.schema ?? tdef.state_variables ?? {};
              const childLabel =
                child.label || `${tdef.label || ctype} ${child.local_id}`;
              for (const [prop, def] of Object.entries(schema)) {
                labels[`${ctype}.${child.local_id_padded}.${prop}`] =
                  `${childLabel} · ${def?.label || prop}`;
              }
            }
          }
        }
        deviceVarLabelCache.set(deviceId, labels);
      })
      .catch(() => {
        deviceVarLabelCache.set(deviceId, {});
      })
      .finally(() => {
        labelFetchInflight.delete(deviceId);
      });
    labelFetchInflight.set(deviceId, p);
  }
  return p;
}

interface VariableKeyPickerProps {
  value: string;
  onChange: (key: string) => void;
  /** Show device state keys in addition to project variables */
  showDeviceState?: boolean;
  /** Offer `ui.<element>.<property>` for every control in the project, so a
   *  macro can drive the panel without a script. Off by default: it is only
   *  meaningful where the picked key is written to, and it would otherwise
   *  bury the project's own variables under one row per control per property. */
  showUiOverrides?: boolean;
  /** Also offer $trigger.<field> refs: what the trigger or control that ran
   *  the macro handed over. Only meaningful in macro step/condition editors,
   *  where the runtime reads the run's firing context. */
  showTriggerContext?: boolean;
  /** The type of the trigger whose guard this picker edits: offer the
   *  `trigger.<field>` keys that type hands over, which the trigger engine
   *  reads from what fired the trigger, and a typed one for a type that hands
   *  over its event's fields. */
  guardOf?: string;
  /** UI-event tokens this binding can deliver ($value/$input/$output/$mute),
   *  scoped to the binding slot. When non-empty, they appear as a top "This
   *  control" group. Only meaningful on UI Builder bindings, where a UI press
   *  carries an event value. The stored value is the bare token (e.g. "value"),
   *  resolved against the event context at runtime. */
  eventContext?: { key: string; label: string }[];
  /** Key prefixes the picked key is refused under, where it is written to:
   *  live keys under them are not offered. From the server's table of what
   *  each step takes (STEP_FIELDS), never a copy kept here. */
  refusedPrefixes?: readonly string[];
  /** Placeholder text */
  placeholder?: string;
  /** Style override for the outer container */
  style?: React.CSSProperties;
}

/** Stable empty default for eventContext, so callers that omit it keep a
 *  constant reference (a fresh `[]` per render would defeat the allEntries
 *  memo for every existing caller). */
const NO_EVENT_CONTEXT: { key: string; label: string }[] = [];
/** Stable empty default for refusedPrefixes, for the same reason. */
const NO_REFUSED_PREFIXES: readonly string[] = [];

/** $trigger.<field> refs a macro can read: every field the firing context's
 *  table lists, each saying what hands it over. */
const TRIGGER_FIELD_ROWS = triggerFieldRows();

const TRIGGER_GROUP_DESC =
  "Empty when the macro is run with Test or from a script. Type trigger.<name> for a field of the event.";

/** What a guard's "What fired this trigger" group says of its fields. */
const FIRED_GROUP_DESC = "Known when the trigger fires.";

interface KeyEntry {
  key: string;
  label: string;
  type?: string;
  group: string;
  groupDesc: string;
  deviceName?: string;
  description?: string;
}

/** The row for a field of an event's own payload, which is named by typing it:
 *  in a macro's picker (`showTriggerContext`), or a trigger's guard
 *  (`guardOf`, a type that hands over its event's fields). None for a key
 *  already listed. */
function typedFieldEntries(
  search: string, listed: KeyEntry[], showTriggerContext: boolean, guardOf: string | undefined,
): KeyEntry[] {
  const row = showTriggerContext ? typedTriggerFieldRow(search)
    : guardOf !== undefined ? typedTriggerFieldRow(search, guardOf) : null;
  if (!row || listed.some((e) => e.key === row.key)) return [];
  return showTriggerContext
    ? [{ ...row, group: "trigger", groupDesc: TRIGGER_GROUP_DESC }]
    : [{ ...row, group: "fired", groupDesc: FIRED_GROUP_DESC }];
}

/** Match on the raw key, the friendly label, or the owning device's name. */
function filterEntries(entries: KeyEntry[], search: string): KeyEntry[] {
  if (!search) return entries;
  const q = search.toLowerCase();
  return entries.filter(
    (e) =>
      e.key.toLowerCase().includes(q) ||
      e.label.toLowerCase().includes(q) ||
      (e.deviceName && e.deviceName.toLowerCase().includes(q)),
  );
}

function groupEntries(entries: KeyEntry[]) {
  const map = new Map<string, { label: string; desc: string; entries: KeyEntry[] }>();
  for (const e of entries) {
    if (!map.has(e.group)) {
      map.set(e.group, {
        label: groupLabel(e.group, e.deviceName),
        desc: e.groupDesc,
        entries: [],
      });
    }
    map.get(e.group)!.entries.push(e);
  }
  return map;
}

export function VariableKeyPicker({
  value,
  onChange,
  showDeviceState = true,
  showUiOverrides = false,
  showTriggerContext = false,
  guardOf,
  eventContext = NO_EVENT_CONTEXT, refusedPrefixes = NO_REFUSED_PREFIXES,
  placeholder = "Select state key...",
  style,
}: VariableKeyPickerProps) {
  const projectVariables = useProjectStore((s) => s.project?.variables);
  const projectDevices = useProjectStore((s) => s.project?.devices);
  const projectPages = useProjectStore((s) => s.project?.ui?.pages);
  const projectMasters = useProjectStore((s) => s.project?.ui?.master_elements);
  const storeUpdate = useProjectStore((s) => s.update);
  const liveState = useConnectionStore((s) => s.liveState);
  const hasPeerKeys = useMemo(() => Object.keys(liveState).some((key) => key.startsWith("isc.")), [liveState]);
  const peerNames = usePeerNames(hasPeerKeys);

  const variables = projectVariables ?? [];
  const devices = projectDevices ?? [];
  const pages = projectPages ?? [];

  const [showCreate, setShowCreate] = useState(false);
  const [newId, setNewId] = useState("");
  const [newType, setNewType] = useState("string");
  const [newLabel, setNewLabel] = useState("");
  const [newDefault, setNewDefault] = useState("");
  // Mirrors the dropdown's own open flag. The shell owns opening and closing;
  // this picker only needs to know, so the lazy label fetch below can wait for
  // the first time someone actually looks at the list.
  const [open, setOpen] = useState(false);

  // Resolve friendly device state-variable labels (lazily, first open only per
  // device — see deviceVarLabelCache). The version bump re-runs the entries
  // memo once labels arrive; rows fall back to the raw suffix meanwhile.
  const [labelsVersion, setLabelsVersion] = useState(0);
  useEffect(() => {
    if (!open || !showDeviceState || devices.length === 0) return;
    let stale = false;
    Promise.all(devices.map((d) => fetchDeviceVarLabels(d.id))).then(() => {
      if (!stale) setLabelsVersion((v) => v + 1);
    });
    return () => {
      stale = true;
    };
  }, [open, showDeviceState, projectDevices]);

  // Build grouped entries
  const allEntries = useMemo((): KeyEntry[] => {
    const entries: KeyEntry[] = [];

    // "This control" — the UI-event tokens this binding slot can deliver
    // ($value/$input/$output/$mute). Rendered first so the common case (the
    // touched value) is at the top. No live value: the value arrives with the
    // press at runtime.
    for (const t of eventContext) {
      entries.push({
        key: t.key,
        label: t.label,
        group: "control",
        groupDesc: "The value the user just touched on this control.",
      });
    }

    // Project Variables
    for (const v of variables) {
      entries.push({
        key: `var.${v.id}`,
        label: v.label || v.id,
        type: v.type,
        group: "variables",
        groupDesc: "Values you define for your program logic",
        description: v.description,
      });
    }

    // Panel element overrides, from the PROJECT rather than from live state.
    //
    // These keys exist the moment somebody writes one, so reading them off
    // liveState (as the `ui.` branch below does) only ever offered a key that
    // had already been set. That made a shipped capability unreachable from a
    // standing start: an integrator with no `ui.` key in state saw no way to
    // touch a control from a macro and concluded it needed Python.
    const offeredUiKeys = new Set<string>();
    if (showUiOverrides) {
      const seen = new Set<string>();
      const addElement = (
        el: { id?: string; label?: string; type?: string },
        where: string,
      ) => {
        const id = el?.id;
        if (!id || seen.has(id)) return;
        seen.add(id);
        const name = el.label || el.id;
        for (const prop of uiOverridesFor(el.type)) {
          const key = `ui.${id}.${prop.name}`;
          offeredUiKeys.add(key);
          entries.push({
            key,
            label: prop.label,
            type: prop.type,
            group: `ui:${id}`,
            groupDesc:
              "Change this control on every panel while the program runs. "
              + "Clearing the key puts it back as authored.",
            deviceName: `${name} · ${where}`,
            description: prop.hint,
          });
        }
      };
      for (const page of pages) {
        for (const el of page.elements ?? []) addElement(el, page.name);
      }
      for (const el of projectMasters ?? []) addElement(el, "every page");
    }

    // Live state keys — group by prefix
    if (showDeviceState) {
      // Build device name lookup from project
      const deviceNames: Record<string, string> = {};
      for (const d of devices) {
        deviceNames[d.id] = d.name;
      }

      // Build page/element lookup for UI keys
      const uiElements = new Set<string>();
      const pageNames: Record<string, string> = {};
      for (const page of pages) {
        for (const el of page.elements ?? []) {
          uiElements.add(el.id);
          pageNames[el.id] = page.name;
        }
      }

      for (const k of offeredLiveKeys(liveState, refusedPrefixes)) {
        if (k.startsWith("device.")) {
          const parts = k.split(".");
          const deviceId = parts[1] ?? "";
          const suffix = parts.slice(2).join(".");
          entries.push({
            key: k,
            // Friendly driver label when resolved; the full raw key still
            // renders under it, so nothing is hidden.
            label: deviceVarLabelCache.get(deviceId)?.[suffix] || suffix,
            group: `device:${deviceId}`,
            groupDesc: "Live hardware state reported by this device",
            deviceName: deviceNames[deviceId] || deviceId,
          });
        } else if (k.startsWith("system.")) {
          entries.push({
            key: k,
            label: k.slice(7),
            group: "system",
            groupDesc: "System-level values (uptime, status)",
          });
        } else if (k.startsWith("plugin.")) {
          const parts = k.split(".");
          const pluginId = parts[1] ?? "";
          entries.push({
            key: k,
            label: parts.slice(2).join("."),
            group: `plugin:${pluginId}`,
            groupDesc: "State from a running plugin",
            deviceName: pluginId,
          });
        } else if (k.startsWith("isc.")) {
          entries.push(peerKeyEntry(k, peerNames));
        } else if (k.startsWith("ui.")) {
          if (offeredUiKeys.has(k)) continue;  // already offered from the project
          const parts = k.split(".");
          const elId = parts[1] ?? "";
          entries.push({
            key: k,
            label: parts.slice(1).join("."),
            group: uiElements.has(elId) ? `ui:${elId}` : "ui",
            groupDesc: "Override element appearance from macros or scripts",
            deviceName: pageNames[elId] || "",
          });
        }
      }
    }

    // Trigger context refs ($trigger.<field>) — only where the runtime reads
    // the run's firing context (macro step / condition editors), gated by the prop.
    if (showTriggerContext) {
      for (const row of TRIGGER_FIELD_ROWS) {
        entries.push({ ...row, group: "trigger", groupDesc: TRIGGER_GROUP_DESC });
      }
    }
    // The fields a trigger's guard reads from what fired the trigger.
    if (guardOf !== undefined) {
      for (const row of triggerFieldRows(guardOf)) {
        entries.push({ ...row, group: "fired", groupDesc: FIRED_GROUP_DESC });
      }
    }

    return entries;
    // labelsVersion re-runs this once lazily-fetched device labels land.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectVariables, projectDevices, projectPages, projectMasters, liveState, peerNames, showDeviceState, showUiOverrides, showTriggerContext, guardOf, eventContext, refusedPrefixes, labelsVersion]);

  // Display text for collapsed state
  const selectedEntry = allEntries.find((e) => e.key === value);
  const displayText = selectedEntry
    ? selectedEntry.key
    : value || placeholder;
  const liveValue = value ? liveState[value] : undefined;

  const handleSelect = (key: string, close: () => void) => {
    onChange(key);
    close();
  };

  const handleCreateVariable = (close: () => void) => {
    const id = newId.trim().replace(/[^a-zA-Z0-9_]/g, "_");
    if (!id) return;
    if (variables.some((v) => v.id === id)) {
      showError(`Variable "${id}" already exists.`);
      return;
    }
    let defVal: unknown = newDefault;
    if (newType === "boolean") defVal = newDefault === "true";
    else if (newType === "number") defVal = Number(newDefault) || 0;

    const newVar: VariableConfig = {
      id,
      type: newType,
      default: defVal,
      label: newLabel.trim() || id,
    };
    storeUpdate({ variables: [...variables, newVar] });
    onChange(`var.${id}`);
    setNewId("");
    setNewType("string");
    setNewLabel("");
    setNewDefault("");
    close();
    useProjectStore.getState().debouncedSave();
  };

  const hasLiveData = Object.keys(liveState).length > 0;

  return (
    <SearchableDropdown
      display={
        <>
          {displayText}
          {liveValue !== undefined && (
            <span style={{ color: "var(--text-muted)", marginLeft: 8 }}>
              = {valueText(liveValue)}
            </span>
          )}
        </>
      }
      empty={!value}
      searchPlaceholder="Search state keys..."
      onOpenChange={setOpen}
      onClose={() => setShowCreate(false)}
      style={style}
      footer={({ close }) =>
        showCreate ? (
          <div style={createFormStyle}>
            <div style={{ fontSize: 12, fontWeight: 600, color: "var(--accent)" }}>
              Create New Variable
            </div>
            <div style={{ display: "flex", gap: "var(--space-sm)" }}>
              <div style={{ flex: 1 }}>
                <label style={miniLabel}>ID</label>
                <input
                  style={fieldStyle}
                  value={newId}
                  onChange={(e) => setNewId(e.target.value)}
                  placeholder="e.g. room_active"
                  autoFocus
                  onKeyDown={(e) => e.key === "Enter" && handleCreateVariable(close)}
                />
              </div>
              <div style={{ width: 90 }}>
                <label style={miniLabel}>Type</label>
                <select style={fieldStyle} value={newType} onChange={(e) => setNewType(e.target.value)}>
                  <option value="string">String</option>
                  <option value="boolean">Boolean</option>
                  <option value="number">Number</option>
                </select>
              </div>
            </div>
            <div style={{ display: "flex", gap: "var(--space-sm)" }}>
              <div style={{ flex: 1 }}>
                <label style={miniLabel}>Label</label>
                <input
                  style={fieldStyle}
                  value={newLabel}
                  onChange={(e) => setNewLabel(e.target.value)}
                  placeholder="Display name"
                  onKeyDown={(e) => e.key === "Enter" && handleCreateVariable(close)}
                />
              </div>
              <div style={{ width: 90 }}>
                <label style={miniLabel}>Default</label>
                {newType === "boolean" ? (
                  <select style={fieldStyle} value={newDefault === "true" ? "true" : "false"} onChange={(e) => setNewDefault(e.target.value)}>
                    <BooleanOptions />
                  </select>
                ) : (
                  <input
                    style={fieldStyle}
                    value={newDefault}
                    onChange={(e) => setNewDefault(e.target.value)}
                    placeholder={newType === "number" ? "0" : ""}
                    onKeyDown={(e) => e.key === "Enter" && handleCreateVariable(close)}
                  />
                )}
              </div>
            </div>
            <div style={{ display: "flex", gap: "var(--space-xs)" }}>
              <button type="button" onClick={() => handleCreateVariable(close)} style={btnPrimary}>Create & Select</button>
              <button type="button" onClick={() => setShowCreate(false)} style={btnSecondary}>Cancel</button>
            </div>
          </div>
        ) : null
      }
    >
      {({ search, close }) => {
        const typedEntries = typedFieldEntries(search, allEntries, showTriggerContext, guardOf);
        const filteredEntries = [...filterEntries(allEntries, search), ...typedEntries];
        const groups = groupEntries(filteredEntries);
        return (
          <>
            {!hasLiveData && showDeviceState && (
              <div style={dropdownEmptyHintStyle}>
                Start the system to see live device state values.
              </div>
            )}

            {filteredEntries.length === 0 && search && (
              <div style={dropdownEmptyHintStyle}>
                No keys matching &ldquo;{search}&rdquo;
              </div>
            )}

            {Array.from(groups.entries()).map(([groupId, group]) => (
              <div key={groupId}>
                <div style={dropdownGroupHeaderStyle}>
                  <span style={{ fontWeight: 600 }}>{group.label}</span>
                  <span style={{ fontWeight: 400, fontStyle: "italic", marginLeft: 6 }}>
                    {group.desc}
                  </span>
                </div>
                {group.entries.map((entry) => {
                  const entryLive = liveState[entry.key];
                  const liveType: string = entryLive === null ? "null"
                    : entryLive === undefined ? ""
                    : typeof entryLive;
                  const sourceColor = entry.group === "variables" ? "#8b5cf6"
                    : entry.group.startsWith("device:") ? "#10b981"
                    : entry.group === "system" ? "#6b7280"
                    : entry.group.startsWith("plugin:") ? "#f59e0b"
                    : "#3b82f6";
                  return (
                  <div
                    key={entry.key}
                    onClick={() => handleSelect(entry.key, close)}
                    style={{
                      ...dropdownRowStyle,
                      background: entry.key === value ? "var(--bg-hover)" : undefined,
                    }}
                    onMouseEnter={(e) => (e.currentTarget.style.background = "var(--bg-hover)")}
                    onMouseLeave={(e) =>
                      (e.currentTarget.style.background =
                        entry.key === value ? "var(--bg-hover)" : "transparent")
                    }
                  >
                    {/* Source indicator dot */}
                    <span style={{
                      width: 6, height: 6, borderRadius: "50%", flexShrink: 0,
                      background: sourceColor, marginRight: 4,
                    }} />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                        <span
                          style={{
                            fontFamily: "var(--font-mono)",
                            fontSize: 12,
                            color: "var(--text-primary)",
                          }}
                        >
                          {entry.label}
                        </span>
                        {entry.type && (
                          <span style={dropdownTypeBadgeStyle}>{entry.type}</span>
                        )}
                        {!entry.type && liveType && liveType !== "" && (
                          <span style={dropdownTypeBadgeStyle}>{liveType}</span>
                        )}
                      </div>
                      {entry.group !== "variables" && (
                        <div
                          style={{
                            fontSize: 10,
                            color: "var(--text-muted)",
                            fontFamily: "var(--font-mono)",
                          }}
                        >
                          {entry.key}
                        </div>
                      )}
                      {entry.description && (
                        <div
                          style={{
                            fontSize: 10,
                            color: "var(--text-muted)",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                            whiteSpace: "nowrap",
                          }}
                          title={entry.description}
                        >
                          {entry.description}
                        </div>
                      )}
                    </div>
                    {entryLive !== undefined && (
                      <span style={{
                        fontSize: 11, color: "var(--text-muted)", flexShrink: 0, marginRight: 4,
                        maxWidth: 120, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
                        fontFamily: "var(--font-mono)",
                      }}
                        title={valueText(entryLive)}
                      >
                        {valueText(entryLive)}
                      </span>
                    )}
                    <CopyButton value={entry.key} title="Copy state key" />
                  </div>
                  );
                })}
              </div>
            ))}

            {/* New Variable option */}
            {!showCreate && (
              <div
                onClick={() => setShowCreate(true)}
                style={{ ...dropdownRowStyle, color: "var(--accent)", gap: 4, borderTop: "1px solid var(--border-color)" }}
                onMouseEnter={(e) => (e.currentTarget.style.background = "var(--bg-hover)")}
                onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
              >
                <Plus size={14} />
                <span>New Variable...</span>
              </div>
            )}
          </>
        );
      }}
    </SearchableDropdown>
  );
}

/* ── Styles ── */

const createFormStyle: React.CSSProperties = {
  padding: "var(--space-sm) var(--space-md)",
  borderTop: "1px solid var(--border-color)",
  display: "flex",
  flexDirection: "column",
  gap: "var(--space-sm)",
};

const miniLabel: React.CSSProperties = {
  display: "block",
  fontSize: 11,
  color: "var(--text-muted)",
  marginBottom: 2,
};

const fieldStyle: React.CSSProperties = {
  width: "100%",
  padding: "4px 6px",
  fontSize: "var(--font-size-sm)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  color: "var(--text-primary)",
};

const btnPrimary: React.CSSProperties = {
  padding: "4px 14px",
  borderRadius: "var(--border-radius)",
  background: "var(--accent-bg)",
  color: "#fff",
  fontSize: "var(--font-size-sm)",
  border: "none",
  cursor: "pointer",
};

const btnSecondary: React.CSSProperties = {
  padding: "4px 14px",
  borderRadius: "var(--border-radius)",
  background: "var(--bg-hover)",
  color: "var(--text-secondary)",
  fontSize: "var(--font-size-sm)",
  border: "none",
  cursor: "pointer",
};
