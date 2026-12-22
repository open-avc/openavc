import { describe, it, expect } from "vitest";
import { settingsNotice } from "./settingsNoticeCopy";

describe("settingsNotice", () => {
  it("says nothing on an ordinary start", () => {
    expect(settingsNotice({})).toBeNull();
    expect(settingsNotice({ "system.settings_recovery": "", "system.settings_recovery_reason": "" })).toBeNull();
  });

  it("names what was wrong, what is in use and where the file went", () => {
    const n = settingsNotice({
      "system.settings_recovery": "recovered",
      "system.settings_recovery_reason": "line 12, column 5: Expecting ',' delimiter",
    });
    expect(n?.severe).toBe(false);
    expect(n?.body).toContain("could not be read at startup: line 12, column 5: Expecting ',' delimiter.");
    expect(n?.body).toContain("the settings it last saved");
    expect(n?.body).toContain("system.json.unreadable");
  });

  it("says what to do when there was nothing to go back to", () => {
    const n = settingsNotice({ "system.settings_recovery": "unreadable", "system.settings_recovery_reason": "it is empty" });
    expect(n?.severe).toBe(true);
    expect(n?.body).toContain("changes in Settings are not saved");
    expect(n?.body).toContain("Correct the file in the data folder, then restart OpenAVC.");
  });
});
