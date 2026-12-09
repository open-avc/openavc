/**
 * Plugin store — manages plugin list, status, configuration, extensions,
 * and catalog browse/install.
 *
 * Fetches from /api/plugins endpoints. Plugin state updates flow
 * through the normal connectionStore (state.update WS messages).
 */
import { create } from "zustand";
import type { PluginInfo } from "../api/types";
import type {
  PluginExtension, CatalogPlugin, CapabilityWords, InstalledPlugin, PluginCatalog, PluginConfigSaved,
  PluginUpdate,
} from "../api/restClient";
import * as api from "../api/restClient";
import { parseApiError } from "../api/errors";
import { useProjectStore } from "./projectStore";
import { showError } from "./toastStore";

/** The config problems last shown per plugin, so a repeat stays quiet. */
const shownConfigProblems = new Map<string, string>();

// Enabling/disabling a plugin or saving its config mutates the project
// server-side (the plugins table), outside the project store's own save path.
// Re-sync the project store so its in-memory project + ETag match the server;
// otherwise the next full-project save from the UI Builder would overwrite the
// change (e.g. silently disabling a freshly enabled plugin). load() is a no-op
// when there are unsaved edits — the server-side revision bump + 409 guard
// covers that case instead.
async function syncProjectStore() {
  await useProjectStore.getState().load();
}

interface PluginExtensions {
  views: PluginExtension[];
  device_panels: PluginExtension[];
  status_cards: PluginExtension[];
  context_actions: PluginExtension[];
  panel_elements: PluginExtension[];
}

interface PluginStore {
  // ── Installed Plugins ──
  plugins: PluginInfo[];
  extensions: PluginExtensions;
  loading: boolean;
  error: string | null;
  selectedId: string | null;

  load: () => Promise<void>;
  loadExtensions: () => Promise<void>;
  setSelectedId: (id: string | null) => void;
  enablePlugin: (pluginId: string) => Promise<void>;
  disablePlugin: (pluginId: string) => Promise<void>;
  /** Resolves what the save answered, or null when the config was not
   *  saved (the reason is shown). */
  updateConfig: (pluginId: string, config: Record<string, unknown>) => Promise<PluginConfigSaved | null>;
  activatePlugin: (pluginId: string) => Promise<void>;
  removeConfig: (pluginId: string) => Promise<void>;
  updatePluginStatus: (pluginId: string, status: string) => void;

  // ── Catalog Browse ──
  /** Every catalog's plugins, in the catalogs' order. */
  catalogPlugins: CatalogPlugin[];
  /** The plugin catalogs, each with why it could not be fetched, if so. */
  catalogs: PluginCatalog[];
  installedPlugins: InstalledPlugin[];
  /** Each installed plugin's newer version in its own catalog, as the
   *  server's update rule answers it: what both screens offer as Update. */
  updates: PluginUpdate[];
  catalogsLoading: boolean;
  catalogsError: string | null;
  installingIds: Set<string>;

  /** `refresh` fetches the catalogs now instead of the server's cached copies. */
  loadCatalogs: (refresh?: boolean) => Promise<void>;
  loadInstalled: () => Promise<void>;
  /** Read the updates again (from the server's cached catalogs). */
  loadUpdates: () => Promise<void>;
  /** Read both lists of installed plugins again, the Installed tab's and
   *  Browse's, and their updates. Each list carries the server's answer on
   *  uninstalling a plugin. */
  refreshInstalled: () => Promise<void>;
  installCatalogPlugin: (pluginId: string, fileUrl: string) => Promise<void>;
  /** Uninstall a plugin; both lists are read again whether or not it went.
   *  Rejects with the server's sentence when it was refused. */
  uninstallPlugin: (pluginId: string, options?: { removeData?: boolean }) => Promise<void>;
  updateCatalogPlugin: (pluginId: string, fileUrl: string) => Promise<void>;
  /** Install a plugin's dependencies again; both lists are read again. */
  retryDependencies: (pluginId: string) => Promise<void>;

  // ── Capability words ──
  /** What the Programmer says each capability does, from the server's
   *  capability table, in its order. Empty until loaded. */
  capabilityWords: CapabilityWords[];
  /** Fetch the words once; every later call reuses that request. */
  loadCapabilityWords: () => Promise<void>;
}

/** The one request for the capability words, so a page of cards asks once.
 *  A failed request is forgotten, so the next caller asks again; until then
 *  a capability shows by its name. */
let capabilityWordsRequest: Promise<void> | null = null;

/** Why an update did not take, as the screen says it; null when it did. The
 *  server's sentence says what became of the new version and the previous
 *  one (running again, still installed, or turned off in the project). */
function updateFailure(
  pluginId: string,
  result: { status: string; error?: string },
): string | null {
  if (result.status !== "update_failed") return null;
  return result.error || `Plugin '${pluginId}' could not be updated.`;
}

const EMPTY_EXTENSIONS: PluginExtensions = {
  views: [],
  device_panels: [],
  status_cards: [],
  context_actions: [],
  panel_elements: [],
};

export const usePluginStore = create<PluginStore>((set, get) => ({
  // ── Installed Plugins ──
  plugins: [],
  extensions: EMPTY_EXTENSIONS,
  loading: false,
  error: null,
  selectedId: null,

  load: async () => {
    set({ loading: true, error: null });
    try {
      const plugins = await api.listPlugins();
      set({ plugins, loading: false });
      get().loadExtensions();
    } catch (e) {
      set({ error: parseApiError(e), loading: false });
    }
  },

  loadExtensions: async () => {
    try {
      const extensions = await api.getPluginExtensions();
      set({ extensions });
    } catch {
      // Extensions are optional
    }
  },

  setSelectedId: (id) => set({ selectedId: id }),

  enablePlugin: async (pluginId) => {
    try {
      await api.enablePlugin(pluginId);
      await get().load();
      await syncProjectStore();
    } catch (e) {
      const detail = parseApiError(e);
      set({ error: detail });
      showError(`Couldn't enable plugin "${pluginId}": ${detail}`);
    }
  },

  disablePlugin: async (pluginId) => {
    try {
      await api.disablePlugin(pluginId);
      await get().load();
      await syncProjectStore();
    } catch (e) {
      const detail = parseApiError(e);
      set({ error: detail });
      showError(`Couldn't disable plugin "${pluginId}": ${detail}`);
    }
  },

  updateConfig: async (pluginId, config) => {
    try {
      const result = await api.updatePluginConfig(pluginId, config);
      if (result.warning && !result.missing_required?.length) {
        // Config saved, but the plugin failed to start with it. A save that
        // leaves required settings unset is setup in progress, which the
        // plugin's page says in its "Needs: ..." line from this answer, not
        // in a toast after each autosave.
        showError(result.warning);
      }
      // Problems the stored config already had ride along on every save of
      // an editor that re-sends the whole config: say them once, not after
      // each autosave.
      const problems = (result.config_problems ?? []).join(" ");
      if (problems && shownConfigProblems.get(pluginId) !== problems) {
        showError(`Saved, but plugin "${pluginId}" still skips part of its settings: ${problems}`);
      }
      shownConfigProblems.set(pluginId, problems);
      await get().load();
      await syncProjectStore();
      return result;
    } catch (e) {
      const detail = parseApiError(e);
      set({ error: detail });
      showError(`Couldn't save settings for plugin "${pluginId}": ${detail}`);
      return null;
    }
  },

  activatePlugin: async (pluginId) => {
    try {
      await api.activatePlugin(pluginId);
      // No syncProjectStore() here: activation only starts the runtime
      // instance from the config already in the project — the project (and
      // its revision) are untouched, so the store's ETag stays valid.
      await get().load();
    } catch (e) {
      const detail = parseApiError(e);
      set({ error: detail });
      showError(`Couldn't activate plugin "${pluginId}": ${detail}`);
    }
  },

  removeConfig: async (pluginId) => {
    try {
      await api.removePluginConfig(pluginId);
      if (get().selectedId === pluginId) {
        set({ selectedId: null });
      }
      await get().load();
      await syncProjectStore();
    } catch (e) {
      const detail = parseApiError(e);
      set({ error: detail });
      showError(`Couldn't remove plugin config for "${pluginId}": ${detail}`);
    }
  },

  updatePluginStatus: (pluginId, status) => {
    set((s) => ({
      plugins: s.plugins.map((p) =>
        p.plugin_id === pluginId ? { ...p, status } : p
      ),
    }));
  },

  // ── Capability words ──
  capabilityWords: [],

  loadCapabilityWords: () => {
    capabilityWordsRequest ??= (async () => {
      try {
        set({ capabilityWords: (await api.listCapabilityWords()).capabilities });
      } catch {
        capabilityWordsRequest = null;
      }
    })();
    return capabilityWordsRequest;
  },

  // ── Catalog Browse ──
  catalogPlugins: [],
  catalogs: [],
  installedPlugins: [],
  updates: [],
  catalogsLoading: false,
  catalogsError: null,
  installingIds: new Set(),

  loadCatalogs: async (refresh) => {
    set({ catalogsLoading: true, catalogsError: null });
    try {
      const [browse, installed] = await Promise.all([
        api.browsePluginCatalogs(refresh),
        api.listInstalledPlugins(),
      ]);
      // After the catalogs, so the updates read the copies just fetched.
      const { updates } = await api.listPluginUpdates();
      set({
        catalogPlugins: browse.plugins,
        catalogs: browse.catalogs ?? [],
        installedPlugins: installed.plugins,
        updates,
        catalogsLoading: false,
        catalogsError: browse.error,
      });
    } catch (e) {
      set({ catalogsError: parseApiError(e), catalogsLoading: false });
    }
  },

  loadInstalled: async () => {
    try {
      const result = await api.listInstalledPlugins();
      set({ installedPlugins: result.plugins });
    } catch {
      // Non-critical
    }
  },

  loadUpdates: async () => {
    try {
      const result = await api.listPluginUpdates();
      set({ updates: result.updates });
    } catch {
      // Non-critical: the updates shown stay until the next read.
    }
  },

  refreshInstalled: async () => {
    await Promise.all([get().load(), get().loadInstalled(), get().loadUpdates()]);
  },

  installCatalogPlugin: async (pluginId, fileUrl) => {
    set((s) => ({ installingIds: new Set(s.installingIds).add(pluginId) }));
    try {
      const result = await api.installPlugin(pluginId, fileUrl);
      // Refresh both lists so the load_failed badge appears (or doesn't)
      await get().refreshInstalled();
      // The install endpoint returns load_failed when the files were
      // written but the plugin class didn't register. Surface the
      // diagnostic via the same channel as install errors.
      if (result.status === "load_failed") {
        throw new Error(result.error || `Plugin '${pluginId}' is installed but did not load`);
      }
    } finally {
      set((s) => {
        const next = new Set(s.installingIds);
        next.delete(pluginId);
        return { installingIds: next };
      });
    }
  },

  uninstallPlugin: async (pluginId, options) => {
    try {
      await api.uninstallPlugin(pluginId, options);
    } finally {
      // A refusal means the lists' answer was out of date: read it again.
      await get().refreshInstalled();
    }
  },

  updateCatalogPlugin: async (pluginId, fileUrl) => {
    // One update per plugin at a time, whichever screen asked.
    if (get().installingIds.has(pluginId)) {
      throw new Error("This plugin is already being updated.");
    }
    set((s) => ({ installingIds: new Set(s.installingIds).add(pluginId) }));
    try {
      const result = await api.updatePlugin(pluginId, fileUrl);
      await get().refreshInstalled();
      // Neither version started, so the server saved the plugin turned off.
      if (result.turned_off) await syncProjectStore();
      const failure = updateFailure(pluginId, result);
      if (failure) throw new Error(failure);
    } finally {
      set((s) => {
        const next = new Set(s.installingIds);
        next.delete(pluginId);
        return { installingIds: next };
      });
    }
  },

  retryDependencies: async (pluginId) => {
    await api.retryPluginDependencies(pluginId);
    await get().refreshInstalled();
  },
}));
