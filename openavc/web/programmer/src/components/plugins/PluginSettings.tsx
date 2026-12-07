/**
 * The plugin page's Configuration section: its heading, "Saving..." while an
 * autosave is out, the line naming the required settings still unset
 * (`PluginNeeds`), and the settings form drawn from the plugin's
 * CONFIG_SCHEMA. Nothing for a plugin with no settings.
 */
import type { SchemaField } from "../../api/types";
import { SchemaFormRenderer, type SaveLoginHandler } from "./PluginConfigForm";
import { PluginNeeds } from "./PluginNeeds";

export function PluginSettings({
  schema,
  values,
  onChange,
  needsLogin,
  onSaveLogin,
  saving,
  needs,
}: {
  schema: Record<string, SchemaField> | undefined;
  values: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  needsLogin: readonly string[];
  onSaveLogin: SaveLoginHandler;
  saving: boolean;
  /** The labels of the required settings still unset. */
  needs: string[];
}) {
  if (!schema || Object.keys(schema).length === 0) return null;
  return (
    <div style={{ marginBottom: "var(--space-lg)" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "var(--space-md)" }}>
        <h3 style={{ fontSize: "var(--font-size-sm)", fontWeight: 600, color: "var(--text-secondary)" }}>
          Configuration
        </h3>
        {saving && (
          <span style={{ fontSize: 11, color: "var(--text-muted)" }}>Saving...</span>
        )}
      </div>
      <PluginNeeds labels={needs} />
      <SchemaFormRenderer
        schema={schema}
        values={values}
        onChange={onChange}
        needsLogin={needsLogin}
        onSaveLogin={onSaveLogin}
      />
    </div>
  );
}
