/** The Settings page's edit buffer: the config the server sent, the changes
 *  not saved yet (by section and key, so a save sends only what changed), the
 *  two merged as the screen shows them, and whether a restart is owed
 *  (`restartOwed`).
 *
 *  Which settings wait for a restart, and which saved ones the running
 *  server does not have yet, are the server's answer (`_restart` on the
 *  config), so a restart still owed is said every time Settings opens, until
 *  it happens. */
import { useCallback, useEffect, useState } from "react";
import * as api from "../../api/restClient";
import type { SystemConfig } from "../../api/restClient";
import { parseApiError } from "../../api/errors";
import { showError } from "../../store/toastStore";
import { LISTEN_SETTINGS } from "./listenChoice";

/** Change one setting on screen, by section and key. */
export type UpdateSetting = <S extends keyof SystemConfig>(
  section: S,
  key: keyof SystemConfig[S],
  value: SystemConfig[S][keyof SystemConfig[S]],
) => void;

/** Every setting in a partial config, as the server names them
 *  (`"network.http_port"`). */
export function settingNames(sections: object | null | undefined): string[] {
  return Object.entries(sections ?? {}).flatMap(([section, fields]) =>
    Object.keys((fields as Record<string, unknown>) ?? {}).map((key) => `${section}.${key}`));
}

/** A restart is owed: the server is not running a saved setting yet, or a
 *  change not saved yet is to a setting the server applies only at a
 *  restart. Who can connect is one choice, compared by adapter identity
 *  (listenChoice.ts `listenStatus`), so choosing the saved one again is no
 *  change; any other edit counts until it is saved. */
export function restartOwed(
  config: SystemConfig | null,
  unsaved: Partial<SystemConfig>,
  listenChanged: boolean,
): boolean {
  const restart = config?._restart;
  if (!restart) return false;
  if (restart.pending.length > 0) return true;
  const edited = settingNames(unsaved).filter((name) => !LISTEN_SETTINGS.includes(name));
  if (listenChanged) edited.push(...LISTEN_SETTINGS);
  return edited.some((name) => restart.applies_at_restart.includes(name));
}

export function useSettingsDraft() {
  const [config, setConfig] = useState<SystemConfig | null>(null);
  const [dirty, setDirty] = useState<Partial<SystemConfig>>({});

  useEffect(() => {
    api.getSystemConfig()
      .then(setConfig)
      .catch((e) => showError("Failed to load config: " + parseApiError(e)));
  }, []);

  const update: UpdateSetting = useCallback((section, key, value) => {
    setDirty((prev) => ({
      ...prev,
      [section]: { ...(prev[section] as Record<string, unknown> ?? {}), [key]: value },
    }));
  }, []);

  /** A section as on screen: saved, with any unsaved change over it. */
  const merged = useCallback(
    <S extends keyof SystemConfig>(section: S): SystemConfig[S] => {
      if (!config) return {} as SystemConfig[S];
      return { ...config[section], ...(dirty[section] as Partial<SystemConfig[S]> ?? {}) };
    },
    [config, dirty],
  );

  return {
    config,
    /** Replace the saved config (a card that changed it on the server). */
    setConfig,
    dirty,
    update,
    merged,
    /** A save went through: the fresh config, with nothing left unsaved. */
    saved: (fresh: SystemConfig) => {
      setConfig(fresh);
      setDirty({});
    },
  };
}

export type SettingsDraft = ReturnType<typeof useSettingsDraft>;
