/**
 * The one save rule for a plugin's settings and its surface layout, used by
 * every place the Programmer edits them: the plugin's own page and a plugin's
 * surface view.
 *
 * An edit is saved 1.5 s after the last one. Leaving the place saves an edit
 * still waiting at once, so nothing typed is dropped. `refresh` reads the
 * config again after the plugin has written it itself (a matrix preset saved,
 * updated or deleted). `flush` saves a waiting edit now, before such an
 * action, so the autosave cannot later put back what the plugin changed.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "../../api/restClient";
import type { PluginConfigSaved } from "../../api/pluginClient";
import { usePluginStore } from "../../store/pluginStore";

export const PLUGIN_AUTOSAVE_MS = 1500;

type Config = Record<string, unknown>;
export type PluginConfigRead = Awaited<ReturnType<typeof api.getPluginConfig>>;

export interface PluginConfigAutosaveHandlers {
  /** The server's answer to each save this place sees through. */
  onSaved?: (answer: PluginConfigSaved | null) => void;
  /** The config as read again by `refresh`. */
  onRead: (answer: PluginConfigRead) => void;
}

export function usePluginConfigAutosave(pluginId: string, handlers: PluginConfigAutosaveHandlers) {
  const updateConfig = usePluginStore((s) => s.updateConfig);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const waiting = useRef<Config | null>(null);
  const latest = useRef(handlers);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    latest.current = handlers;
  });

  const save = useCallback(
    async (config: Config) => {
      setSaving(true);
      const answer = await updateConfig(pluginId, config);
      setSaving(false);
      latest.current.onSaved?.(answer);
      return answer;
    },
    [pluginId, updateConfig],
  );

  /** Save this config once no other edit comes for 1.5 s. */
  const schedule = useCallback(
    (config: Config) => {
      waiting.current = config;
      clearTimeout(timer.current);
      timer.current = setTimeout(() => {
        waiting.current = null;
        void save(config);
      }, PLUGIN_AUTOSAVE_MS);
    },
    [save],
  );

  /** Save this config now, in place of any edit still waiting. */
  const saveNow = useCallback(
    (config: Config) => {
      clearTimeout(timer.current);
      waiting.current = null;
      return save(config);
    },
    [save],
  );

  const flush = useCallback(async () => {
    clearTimeout(timer.current);
    const config = waiting.current;
    waiting.current = null;
    if (config) await save(config);
  }, [save]);

  const refresh = useCallback(async () => {
    try {
      latest.current.onRead(await api.getPluginConfig(pluginId));
    } catch (e) {
      console.error("Failed to refresh config:", e);
    }
  }, [pluginId]);

  useEffect(
    () => () => {
      clearTimeout(timer.current);
      const config = waiting.current;
      waiting.current = null;
      if (config) void updateConfig(pluginId, config);
    },
    [pluginId, updateConfig],
  );

  return { schedule, saveNow, flush, refresh, saving };
}
