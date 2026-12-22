/** What to say when the settings file could not be read at startup.
 *
 *  The server publishes `system.settings_recovery*`. Turning those keys into
 *  sentences lives here so the wording can be tested without the Dashboard.
 */

export interface SettingsNoticeCopy {
  title: string;
  body: string;
  /** Default settings are in use and nothing is saved until the file is corrected. */
  severe: boolean;
}

/** The notice, or null when there is nothing to say. */
export function settingsNotice(state: Record<string, unknown>): SettingsNoticeCopy | null {
  const outcome = state["system.settings_recovery"];
  if (outcome !== "recovered" && outcome !== "unreadable") return null;
  const reason = String(state["system.settings_recovery_reason"] ?? "");
  const opening = `The settings file (system.json) could not be read at startup${reason ? `: ${reason}` : ""}.`;
  if (outcome === "unreadable") {
    return {
      title: "Settings file could not be read",
      body: `${opening} This system is running with default settings, and changes in Settings are not saved.`
        + " Correct the file in the data folder, then restart OpenAVC.",
      severe: true,
    };
  }
  return {
    title: "Settings restored from the last save",
    body: `${opening} This system is running with the settings it last saved.`
      + " The file it could not read is in the data folder as system.json.unreadable.",
    severe: false,
  };
}
