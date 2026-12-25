import type { ProjectConfig } from "../../../api/types";
import { SearchableSelect } from "../../shared/SearchableSelect";
import {
  macroOptions,
  pageGroups,
  subpageContainerGroups,
  subpageOptions,
  NAVIGATE_SPECIAL_GROUP,
} from "../../shared/pickerOptions";
import { PanelsPicker } from "../../shared/PanelsPicker";
import { panelChoice } from "../../shared/panelTargets";
import type { EventToken } from "./eventTokens";
import { DeviceCommandConfig } from "./DeviceCommandConfig";
import { labelStyle } from "./actionStyles";
import { NamedValueRows } from "./NamedValueRows";
import { ScriptCallConfig } from "./ScriptCallConfig";
import { StateSetConfig } from "./StateSetConfig";

interface ActionPickerProps {
  value: Record<string, unknown> | null;
  project: ProjectConfig;
  onChange: (value: Record<string, unknown>) => void;
  forChangeBinding?: boolean;
  // Restrict the offered action types (e.g. a control surface can't run
  // script.call/value_map). When omitted, all types are offered.
  allowedActions?: string[];
  // When provided, the Navigate picker offers these targets instead of the
  // project's panel pages (a control surface navigates its own deck pages).
  navigateOptions?: { value: string; label: string }[];
  // The UI-event tokens this binding slot can deliver ($value/$input/...),
  // scoped per slot by the parent. Threaded into each command param's "$"
  // picker as its "This control" group.
  eventTokens?: EventToken[];
  // A control surface writes a user variable (or its own plugin state) and
  // never a panel control's override, so it offers variables only and words
  // the action for them.
  variablesOnly?: boolean;
}

// The page move is spelled differently by subsystem, and both spellings are
// correct. A panel binding writes "ui.navigate" -- the same word the macro step
// and the WS frame use, so one move is written one way wherever you author it.
// A control surface writes "navigate", because it moves its own deck's pages by
// index rather than a panel page, and its plugin is what interprets it.
// navigateOptions is what tells the two apart here: a surface always supplies
// its own target list, a panel never does. Show Sub-page is a panel's only: it
// names a Sub-page Container, which a control surface has none of.
const ACTION_TYPES = (navigateAction: string, variablesOnly?: boolean) => [
  { value: "macro", label: "Run Macro" },
  { value: "device.command", label: "Device Command" },
  { value: "state.set", label: variablesOnly ? "Set Variable" : "Set Variable or Control" },
  { value: navigateAction, label: "Navigate Page" },
  ...(navigateAction === "ui.navigate" ? [{ value: "ui.subpage", label: "Show Sub-page" }] : []),
  { value: "script.call", label: "Script Function" },
  { value: "event.emit", label: "Emit Event" },
];

type ProjectOnlyConfig = (props: {
  value: Record<string, unknown> | null;
  project: ProjectConfig;
  onChange: (v: Record<string, unknown>) => void;
}) => React.ReactNode;

/** The action types whose config needs only the action and the project. */
const PROJECT_ONLY_CONFIGS = new Map<string, ProjectOnlyConfig>([
  ["macro", MacroConfig],
  ["ui.subpage", SubpageConfig],
]);

export function ActionPicker({ value, project, onChange, forChangeBinding, allowedActions, navigateOptions, eventTokens, variablesOnly }: ActionPickerProps) {
  const actionType = String(value?.action || "");
  const navigateAction = navigateOptions ? "navigate" : "ui.navigate";
  const allTypes = ACTION_TYPES(navigateAction, variablesOnly);
  const actionTypes = allowedActions
    ? allTypes.filter((t) => allowedActions.includes(t.value))
    : allTypes;

  const ProjectOnlyConfig = PROJECT_ONLY_CONFIGS.get(actionType);

  const handleActionTypeChange = (action: string) => {
    onChange({ action });
  };

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "var(--space-sm)",
      }}
    >
      {/* Action type selector */}
      <div>
        <label style={labelStyle}>Action Type</label>
        <select
          value={actionType}
          onChange={(e) => handleActionTypeChange(e.target.value)}
          style={{ width: "100%", padding: "4px 6px", fontSize: "var(--font-size-sm)" }}
        >
          <option value="">Select action...</option>
          {actionTypes.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
      </div>

      {/* Action-specific config */}
      {ProjectOnlyConfig && <ProjectOnlyConfig value={value} project={project} onChange={onChange} />}
      {actionType === "device.command" && (
        <DeviceCommandConfig
          value={value}
          project={project}
          onChange={onChange}
          eventTokens={eventTokens}
        />
      )}
      {actionType === "state.set" && (
        <StateSetConfig
          value={value}
          onChange={onChange}
          forChangeBinding={forChangeBinding}
          eventTokens={eventTokens}
          variablesOnly={variablesOnly}
        />
      )}
      {actionType === navigateAction && (
        <NavigateConfig
          value={value}
          project={project}
          onChange={onChange}
          navigateOptions={navigateOptions}
          navigateAction={navigateAction}
        />
      )}
      {actionType === "script.call" && (
        <ScriptCallConfig value={value} onChange={onChange} eventTokens={eventTokens} />
      )}
      {actionType === "event.emit" && (
        <EmitEventConfig value={value} onChange={onChange} eventTokens={eventTokens} />
      )}
    </div>
  );
}

function MacroConfig({
  value,
  project,
  onChange,
}: {
  value: Record<string, unknown> | null;
  project: ProjectConfig;
  onChange: (v: Record<string, unknown>) => void;
}) {
  return (
    <div>
      <label style={labelStyle}>Macro</label>
      <SearchableSelect
        value={String(value?.macro || "")}
        onChange={(macro) => onChange({ action: "macro", macro })}
        options={macroOptions(project.macros)}
        placeholder="Select macro..."
        searchPlaceholder="Search macros..."
        emptyHint="No macros yet: create one in the Macros view"
      />
    </div>
  );
}

function NavigateConfig({
  value,
  project,
  onChange,
  navigateOptions,
  navigateAction,
}: {
  value: Record<string, unknown> | null;
  project: ProjectConfig;
  onChange: (v: Record<string, unknown>) => void;
  navigateOptions?: { value: string; label: string }[];
  navigateAction: string;
}) {
  // Control surfaces navigate their own deck pages, not the project's panel
  // pages, so they supply an explicit target list.
  if (navigateOptions) {
    return (
      <div>
        <label style={labelStyle}>Go To</label>
        <SearchableSelect
          value={String(value?.page || "")}
          onChange={(page) => onChange({ action: navigateAction, page })}
          options={navigateOptions.map((o) => ({ value: o.value, label: o.label }))}
          placeholder="Select..."
          searchPlaceholder="Search targets..."
        />
      </div>
    );
  }

  return (
    <>
      <div>
        <label style={labelStyle}>Page</label>
        <SearchableSelect
          value={String(value?.page || "")}
          onChange={(page) => onChange({ ...panelChoice(value), action: navigateAction, page })}
          groups={[...pageGroups(project.ui.pages), NAVIGATE_SPECIAL_GROUP]}
          placeholder="Select page..."
          searchPlaceholder="Search pages..."
        />
      </div>
      <PanelsPicker
        value={value}
        onChange={(patch) => onChange({ ...value, action: navigateAction, ...patch })}
        startedBy="control"
        labelStyle={labelStyle}
      />
    </>
  );
}

/** Which Sub-page Container to switch, and the sub-page it shows. Picking one
 *  keeps the other, since the action runs only with both. */
function SubpageConfig({
  value,
  project,
  onChange,
}: {
  value: Record<string, unknown> | null;
  project: ProjectConfig;
  onChange: (v: Record<string, unknown>) => void;
}) {
  const chosen = { container: value?.container, page: value?.page, ...panelChoice(value) };
  const pick = (field: "container" | "page") => (id: string) => onChange({ action: "ui.subpage", ...chosen, [field]: id });
  return (
    <>
      <div>
        <label style={labelStyle}>Container</label>
        <SearchableSelect
          value={String(chosen.container || "")}
          onChange={pick("container")}
          groups={subpageContainerGroups(project.ui.pages, project.ui.master_elements)}
          placeholder="Select container..."
          searchPlaceholder="Search containers..."
        />
      </div>
      <div>
        <label style={labelStyle}>Sub-page</label>
        <SearchableSelect
          value={String(chosen.page || "")}
          onChange={pick("page")}
          options={subpageOptions(project.ui.pages)}
          placeholder="Select sub-page..."
          searchPlaceholder="Search sub-pages..."
        />
      </div>
      <PanelsPicker
        value={value}
        onChange={(patch) => onChange({ action: "ui.subpage", ...chosen, ...patch })}
        startedBy="control"
        labelStyle={labelStyle}
      />
    </>
  );
}

function EmitEventConfig({
  value,
  onChange,
  eventTokens,
}: {
  value: Record<string, unknown> | null;
  onChange: (v: Record<string, unknown>) => void;
  eventTokens?: EventToken[];
}) {
  const eventName = String(value?.event || "");
  const payload = (value?.payload as Record<string, unknown>) ?? {};

  return (
    <>
      <div>
        <label style={labelStyle}>Event Name</label>
        <input
          value={eventName}
          onChange={(e) => onChange({ ...(value ?? {}), action: "event.emit", event: e.target.value })}
          placeholder="custom.select_source"
          style={{ width: "100%", padding: "4px 6px", fontSize: "var(--font-size-sm)" }}
        />
        <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 3, paddingLeft: 2 }}>
          Scripts listen with <code>@on_event</code>, and a trigger or a plugin can listen too.
        </div>
      </div>
      <div>
        <label style={labelStyle}>Payload</label>
        <NamedValueRows
          values={payload}
          onChange={(next) => onChange({ ...(value ?? {}), action: "event.emit", event: eventName, payload: next })}
          eventTokens={eventTokens}
          keyPlaceholder="name"
          addLabel="Add value"
        />
      </div>
    </>
  );
}
