import type { NeedsAttentionLine, PluginInfo } from "./types";
import { request } from "./base";

// --- Plugins ---

export async function listPlugins(): Promise<PluginInfo[]> {
  return (await request<{ plugins: PluginInfo[] }>("/plugins")).plugins;
}

export async function getPlugin(pluginId: string): Promise<PluginInfo> {
  return request<PluginInfo>(`/plugins/${pluginId}`);
}

export async function enablePlugin(pluginId: string): Promise<{ status: string; plugin_id: string; config: Record<string, unknown> }> {
  return request(`/plugins/${pluginId}/enable`, { method: "POST" });
}

export async function disablePlugin(pluginId: string): Promise<{ status: string; plugin_id: string }> {
  return request(`/plugins/${pluginId}/disable`, { method: "POST" });
}

export async function getPluginConfig(pluginId: string): Promise<{
  plugin_id: string;
  config: Record<string, unknown>;
  /** The logins the config marks saved on this system that this system does
   *  not have, as dotted paths ("password", "connection.api_key",
   *  "streams[cam1].password"). Names only, never a value. */
  needs_login?: string[];
} & MissingRequired> {
  return request(`/plugins/${pluginId}/config`);
}

/** The required settings a plugin's config leaves unset: their dotted paths
 *  sorted, and their labels in the order the settings form shows them. A
 *  save answers them only when there are some. */
export interface MissingRequired {
  missing_required?: string[];
  missing_required_labels?: string[];
}

/** What a save of a plugin's config answers. */
export type PluginConfigSaved = {
  status: string;
  applied?: string;
  warning?: string;
  /** The plugin's own sentences about parts of the stored config it skips. */
  config_problems?: string[];
} & MissingRequired;

export async function updatePluginConfig(
  pluginId: string,
  config: Record<string, unknown>,
): Promise<PluginConfigSaved> {
  return request(`/plugins/${pluginId}/config`, {
    method: "PUT",
    body: JSON.stringify(config),
  });
}

export async function removePluginConfig(pluginId: string): Promise<{ status: string; plugin_id: string }> {
  return request(`/plugins/${pluginId}/config`, { method: "DELETE" });
}

export async function getPluginHealth(pluginId: string): Promise<{ status: string; message: string }> {
  return request(`/plugins/${pluginId}/health`);
}

export async function activatePlugin(pluginId: string): Promise<{ activated: boolean; reason?: string }> {
  return request(`/plugins/${pluginId}/activate`, { method: "POST" });
}

export async function getPluginExtensions(): Promise<{
  views: PluginExtension[];
  device_panels: PluginExtension[];
  status_cards: PluginExtension[];
  context_actions: PluginExtension[];
  panel_elements: PluginExtension[];
}> {
  return (
    await request<{
      extensions: {
        views: PluginExtension[];
        device_panels: PluginExtension[];
        status_cards: PluginExtension[];
        context_actions: PluginExtension[];
        panel_elements: PluginExtension[];
      };
    }>("/plugins/extensions")
  ).extensions;
}

/** A token for a plugin's own routes, for a frame that cannot send the
 *  IDE's sign-in. Empty on an open system, which needs none. */
export async function getPluginExtToken(
  pluginId: string,
): Promise<{ token: string; expires_at: number; auth_required: boolean; scope: string }> {
  return request(`/plugins/${encodeURIComponent(pluginId)}/ext-token`);
}

export async function emitContextAction(
  pluginId: string,
  actionId: string,
  payload?: Record<string, unknown>
): Promise<{ status: string }> {
  return request(`/plugins/${pluginId}/context-action/${encodeURIComponent(actionId)}`, {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
  });
}

// --- Plugin Macro Actions ---

export type PluginMacroParamType =
  | "text"
  | "integer"
  | "float"
  | "boolean"
  | "select"
  | "state_key"
  | "device_ref"
  | "macro_ref";

export interface PluginMacroActionParam {
  key: string;
  type: PluginMacroParamType;
  label?: string;
  description?: string;
  required?: boolean;
  default?: unknown;
  min?: number;
  max?: number;
  step?: number;
  /** Static options for `select` type */
  options?: Array<{ value: string | number | boolean; label: string }>;
  /** State key whose JSON value populates the dropdown for `select` type */
  options_source?: string;
}

export interface PluginMacroAction {
  action_type: string;
  plugin_id: string;
  plugin_name: string;
  label: string;
  description?: string;
  icon?: string;
  params: PluginMacroActionParam[];
}

export async function getPluginMacroActions(): Promise<{ actions: PluginMacroAction[] }> {
  return request("/plugins/macro-actions");
}

// --- Plugin Script API ---

export interface PluginScriptMethod {
  plugin_id: string;
  plugin_name: string;
  method: string;
  sync: boolean;
  doc?: string;
}

export async function getPluginScriptApi(): Promise<{ methods: PluginScriptMethod[] }> {
  return request("/plugins/script-api");
}

export interface PluginExtension {
  id: string;
  label: string;
  icon?: string;
  plugin_id: string;
  plugin_name: string;
  renderer?: string;
  state_pattern?: string;
  /** A `page` view's file in the plugin's folder (`ui/page.html`). */
  page?: string;
  /** What a `page` view's frame is granted, cut down by the server. */
  sandbox_permissions?: string[];
  allow_features?: string[];
  /** Whether a `page` view is handed a token for the plugin's own routes. */
  ext_auth?: boolean;
  match?: Record<string, unknown>;
  metrics?: { key: string; label: string; format: string }[];
  context?: string;
  event?: string;
  /** A context action's question before it runs ("Clear every route?"). */
  confirm?: string;
  // panel_elements specific
  type?: string;
  /** How big the element is when dropped, as a percentage of the page. */
  default_size?: { w: number; h: number };
  config_schema?: Array<{
    key: string;
    label: string;
    type: string;
    default?: unknown;
    /** Static options for `select` type. */
    options?: string[];
    /**
     * For `select` type: state key whose JSON-encoded value populates the
     * dropdown. Plugins must publish a JSON string like
     * `'[{"value": "a", "label": "A"}, ...]'` because state values are flat
     * primitives. Mirrors the plugin macro action convention.
     */
    options_source?: string;
  }>;
}

// --- Plugin Browse / Install ---

/** A plugin as one of the plugin catalogs lists it. */
export interface CatalogPlugin {
  id: string;
  name: string;
  /** The catalog that lists it (its id), and that catalog's name. */
  catalog: string;
  catalog_name: string;
  /** The address an install or update of it is asked for. */
  file_url: string;
  file: string;
  format: string;
  category: string;
  manufacturer?: string;
  version: string;
  author: string;
  license: string;
  platforms: string[];
  min_openavc_version?: string;
  capabilities: string[];
  has_native_dependencies?: boolean;
  verified: boolean;
  description: string;
  /** Why it does not run on this system ("Runs on Windows and Linux; this
   *  system is macOS"), from the server's platform rule; absent when it
   *  does. Install is off while it is set. */
  not_for_this_system?: string;
}

/** An installed plugin's newer version in the catalog it came from, as the
 *  server's update rule finds it. `needs_openavc` and `not_for_this_system`
 *  say why this system cannot install it; absent when it can. */
export interface PluginUpdate {
  plugin_id: string;
  name: string;
  catalog: string;
  /** "" when the installed copy records no version. */
  installed_version: string;
  version: string;
  file_url: string;
  needs_openavc?: string;
  not_for_this_system?: string;
}

export interface InstalledPlugin {
  id: string;
  name: string;
  version: string;
  source: string;
  // "loaded": its code loaded. "load_failed": its files are installed but
  // its code did not load, as the server's outcome record for its folder
  // says (written by every way a plugin arrives and by the startup scan).
  // Older servers omit the field; treat absent as "loaded".
  status?: "loaded" | "load_failed";
  // Why its code did not load, when status === "load_failed".
  error?: string;
  // What its install left unmet; absent when nothing is.
  needs_attention?: NeedsAttentionLine[];
  // Named by this system's installer as part of the system: it cannot be
  // uninstalled, and is updated only from the catalog it came from.
  part_of_system?: boolean;
  // Why the server will not uninstall it now, in its own sentence (the
  // installer's rule); absent when it may be uninstalled.
  uninstall_refusal?: string;
  // The catalog its updates come from (its id) and that catalog's name.
  // Absent when no catalog is its own.
  catalog?: string;
  catalog_name?: string;
}

/** One plugin catalog, with why it could not be fetched when it could not. */
export interface PluginCatalog {
  id: string;
  name: string;
  description: string;
  error: string | null;
}

/** Every plugin catalog's plugins, and the catalogs themselves. `refresh`
 *  fetches them now instead of answering from the server's cached copies. */
export async function browsePluginCatalogs(
  refresh = false,
): Promise<{ plugins: CatalogPlugin[]; catalogs: PluginCatalog[]; error: string | null }> {
  return request(refresh ? "/plugins/browse?refresh=1" : "/plugins/browse");
}

/** Every installed plugin with a newer version in its own catalog: the one
 *  answer both plugin screens show. `refresh` fetches the catalogs now. */
export async function listPluginUpdates(
  refresh = false,
): Promise<{ updates: PluginUpdate[]; error: string | null }> {
  return request(refresh ? "/plugins/updates?refresh=1" : "/plugins/updates");
}

/** A capability a plugin can declare, and what the Programmer says it does. */
export interface CapabilityWords {
  name: string;
  words: string;
}

/** Every capability's words, in the server's capability table order. */
export async function listCapabilityWords(): Promise<{ capabilities: CapabilityWords[] }> {
  return request("/plugins/capability-words");
}

export async function listInstalledPlugins(): Promise<{ plugins: InstalledPlugin[] }> {
  return request("/plugins/installed");
}

/** How an install, or a retry of its dependencies, ended: installed, or
 *  installed with code that did not load (`error`), either with what it left
 *  unmet. */
export interface InstallAnswer {
  status: "installed" | "load_failed";
  plugin_id?: string;
  error?: string;
  needs_attention?: NeedsAttentionLine[];
}

export async function installPlugin(pluginId: string, fileUrl: string): Promise<InstallAnswer> {
  return request(`/plugins/${pluginId}/install`, {
    method: "POST",
    body: JSON.stringify({ file_url: fileUrl }),
  });
}

/** Install an installed plugin's dependencies again, and nothing else. */
export async function retryPluginDependencies(pluginId: string): Promise<InstallAnswer> {
  return request(`/plugins/${pluginId}/retry-dependencies`, { method: "POST" });
}

export async function updatePlugin(
  pluginId: string,
  fileUrl: string,
): Promise<{
  // "installed": the new version is kept, and started again when it was
  //   running (restarted).
  // "update_failed": the new version could not be installed, did not load or
  //   did not start, and the previous version is back (rolled_back: true).
  //   error is the sentence for what became of both versions; restarted says
  //   whether the plugin runs again, and turned_off whether neither version
  //   started, so its project entry is now turned off.
  status: "installed" | "update_failed";
  plugin_id?: string;
  // What the kept version's install left unmet; absent when nothing is.
  needs_attention?: NeedsAttentionLine[];
  restarted?: boolean;
  rolled_back?: boolean;
  turned_off?: boolean;
  error?: string;
}> {
  return request(`/plugins/${pluginId}/update`, {
    method: "POST",
    body: JSON.stringify({ file_url: fileUrl }),
  });
}

export async function uninstallPlugin(
  pluginId: string,
  options?: { removeData?: boolean },
): Promise<{ status: string; data_removed?: boolean }> {
  const query = options?.removeData ? "?remove_data=true" : "";
  return request(`/plugins/${pluginId}${query}`, { method: "DELETE" });
}

export interface PluginDataInfo {
  plugin_id: string;
  exists: boolean;
  size_bytes: number;
}

export async function getPluginDataInfo(pluginId: string): Promise<PluginDataInfo> {
  return request(`/plugins/${pluginId}/data-info`);
}

export type { PluginInfo, SchemaField } from "./types";
