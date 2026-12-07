import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Entering a device's login: the save goes through the device's own settings
 * save, built from the server's copy of the device, and the store is re-synced
 * from the server afterwards, so this tab never keeps the value typed. Plus the
 * driver's default and the sentence a restore, an open or an import shows.
 */

const MARKER = "<saved on this system>";

const mocks = vi.hoisted(() => ({
  getProject: vi.fn(),
  updateDevice: vi.fn(async () => ({ status: "updated", device_id: "proj1" })),
  syncDeviceFromServer: vi.fn(async () => {}),
}));

vi.mock("../../api/restClient", () => ({
  getProject: mocks.getProject,
  updateDevice: mocks.updateDevice,
}));
vi.mock("../../store/projectStore", () => ({
  syncDeviceFromServer: mocks.syncDeviceFromServer,
}));

import {
  driverLoginDefaults,
  holdsTypedLogin,
  keepSavedLogins,
  needsLoginSentence,
  waitingSentence,
  SAVED_LOGIN,
  saveDeviceLogins,
  withoutSavedLogins,
} from "./deviceLogins";

describe("saving a device's login", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.getProject.mockResolvedValue({
      devices: [{ id: "proj1", driver: "acme_widget", name: "Projector", config: { mode: "eco", api_key: MARKER } }],
      connections: { proj1: { host: "192.0.2.10", password: MARKER } },
    });
  });

  it("sends the server's copy of the device's settings with the login typed in", async () => {
    await saveDeviceLogins("proj1", { password: "Hunter2-Acme" });
    expect(mocks.updateDevice).toHaveBeenCalledWith("proj1", {
      config: { mode: "eco", api_key: MARKER, password: "Hunter2-Acme" },
    });
  });

  it("re-syncs this tab from the server, never from what was typed", async () => {
    await saveDeviceLogins("proj1", { api_key: "k-123456" });
    expect(mocks.syncDeviceFromServer).toHaveBeenCalledWith("proj1");
    expect(JSON.stringify(mocks.syncDeviceFromServer.mock.calls)).not.toContain("k-123456");
  });

  it("refuses a device the project no longer has, and sends nothing", async () => {
    await expect(saveDeviceLogins("gone1", { password: "x" })).rejects.toThrow(/no longer has/);
    expect(mocks.updateDevice).not.toHaveBeenCalled();
  });
});

describe("the driver's default", () => {
  it("is what its default_config gives, for the settings that wait", () => {
    const info = { default_config: { port: 23, password: "acme-factory", community: "" } };
    expect(driverLoginDefaults(info, ["password", "community", "api_key"])).toEqual({
      password: "acme-factory",
    });
  });

  it("is nothing for a driver that ships none", () => {
    expect(driverLoginDefaults({}, ["password"])).toEqual({});
    expect(driverLoginDefaults(undefined, ["password"])).toEqual({});
  });
});

describe("what a restore says about the devices that wait", () => {
  it("says nothing when none do", () => {
    expect(needsLoginSentence([])).toBe("");
    expect(needsLoginSentence(undefined)).toBe("");
  });

  it("names one", () => {
    expect(needsLoginSentence([{ id: "proj1", name: "Projector" }])).toBe(
      "1 device needs its login entered: Projector. Open it in Devices to enter it.",
    );
  });

  it("names several, and counts the rest past five", () => {
    expect(needsLoginSentence([
      { id: "a", name: "Projector" }, { id: "b", name: "WattBox" },
    ])).toBe(
      "2 devices need their login entered: Projector, WattBox. Open each one in Devices to enter it.",
    );
    const seven = ["A", "B", "C", "D", "E", "F", "G"].map((n) => ({ id: n.toLowerCase(), name: n }));
    expect(needsLoginSentence(seven)).toBe(
      "7 devices need their login entered: A, B, C, D, E and 2 more. Open each one in Devices to enter it.",
    );
  });
});

describe("what a restore says about the plugins that wait", () => {
  const bridge = { id: "mqtt", name: "MQTT Bridge" };

  it("names a plugin alone, and sends the reader to Plugins", () => {
    expect(needsLoginSentence([], [bridge])).toBe(
      "1 plugin needs its login entered: MQTT Bridge. Open it in Plugins to enter it.",
    );
    expect(needsLoginSentence(undefined, [bridge, { id: "dante", name: "Dante" }])).toBe(
      "2 plugins need their login entered: MQTT Bridge, Dante. Open each one in Plugins to enter it.",
    );
  });

  it("names devices and plugins together, devices first", () => {
    expect(needsLoginSentence(
      [{ id: "a", name: "Hall Display" }, { id: "b", name: "Rack Power" }], [bridge],
    )).toBe(
      "2 devices and 1 plugin need their login entered: Hall Display, Rack Power, MQTT Bridge. "
        + "Open each one in Devices or Plugins to enter it.",
    );
    expect(needsLoginSentence([{ id: "a", name: "Hall Display" }], [bridge])).toBe(
      "1 device and 1 plugin need their login entered: Hall Display, MQTT Bridge. "
        + "Open each one in Devices or Plugins to enter it.",
    );
  });

  it("counts the rest past five across both", () => {
    const six = ["A", "B", "C", "D", "E", "F"].map((n) => ({ id: n.toLowerCase(), name: n }));
    expect(needsLoginSentence(six, [bridge])).toBe(
      "6 devices and 1 plugin need their login entered: A, B, C, D, E and 2 more. "
        + "Open each one in Devices or Plugins to enter it.",
    );
  });
});

describe("what a restore says about the key and the saved values that wait", () => {
  const macro = { kind: "macro" as const, id: "start", name: "Start Stream" };
  const control = { kind: "control" as const, id: "go_live", name: "Go Live", page: "Main" };
  const master = { kind: "control" as const, id: "panic", name: "Panic", page: "" };

  it("says nothing when nothing waits", () => {
    expect(waitingSentence({})).toBe("");
    expect(waitingSentence({ needs_login: [], plugins_need_login: [], isc_key_needed: false, saved_values_needed: [] }))
      .toBe("");
  });

  it("names the Inter-System key and where to enter it", () => {
    expect(waitingSentence({ isc_key_needed: true })).toBe(
      "The Inter-System shared auth key is not saved on this system. Enter it on the Inter-System page.",
    );
  });

  it("names the macros and controls whose saved value is missing, and where each is", () => {
    expect(waitingSentence({ saved_values_needed: [macro] })).toBe(
      "1 macro holds a saved value this system does not have: Start Stream. Open it in Macros to enter it.",
    );
    expect(waitingSentence({ saved_values_needed: [control, master] })).toBe(
      "2 controls hold a saved value this system does not have: Go Live on Main, Panic on every page. "
        + "Open each one in UI Builder to enter it.",
    );
    expect(waitingSentence({ saved_values_needed: [macro, control] })).toBe(
      "1 macro and 1 control hold a saved value this system does not have: Start Stream, Go Live on Main. "
        + "Open each one in Macros or UI Builder to enter it.",
    );
  });

  it("puts the devices first, then the key, then the saved values", () => {
    expect(waitingSentence({
      needs_login: [{ id: "a", name: "Hall Display" }], isc_key_needed: true, saved_values_needed: [macro],
    })).toBe(
      "1 device needs its login entered: Hall Display. Open it in Devices to enter it. "
        + "The Inter-System shared auth key is not saved on this system. Enter it on the Inter-System page. "
        + "1 macro holds a saved value this system does not have: Start Stream. Open it in Macros to enter it.",
    );
  });
});

describe("the marker in a form", () => {
  it("is the server's marker", () => {
    expect(SAVED_LOGIN).toBe(MARKER);
  });

  it("goes back for a saved login left blank after Change, and only for one", () => {
    const stored = { host: "192.0.2.10", password: MARKER, api_key: MARKER, community: "" };
    const form = { host: "192.0.2.10", password: "", api_key: "New-Key-1", community: "" };
    expect(keepSavedLogins(form, stored)).toEqual({
      host: "192.0.2.10",
      password: MARKER,
      api_key: "New-Key-1",
      community: "",
    });
  });

  it("goes back when the field was left out of the form altogether", () => {
    expect(keepSavedLogins({ host: "192.0.2.10" }, { password: MARKER })).toEqual({
      host: "192.0.2.10",
      password: MARKER,
    });
  });

  it("is left out of a copy, whose logins are saved under the device it came from", () => {
    expect(withoutSavedLogins({ host: "192.0.2.10", password: MARKER, mode: "eco" })).toEqual({
      host: "192.0.2.10",
      mode: "eco",
    });
  });
});

describe("whether a config holds a login somebody typed", () => {
  const schema = { api_key: { type: "string", secret: true }, mode: { type: "string" } };

  it("is true for a secret with a value, the password by its name alone", () => {
    expect(holdsTypedLogin({ api_key: "Key-1" }, schema)).toBe(true);
    expect(holdsTypedLogin({ password: "Hunter2-Acme" }, {})).toBe(true);
  });

  it("is false for the marker, an empty box and a setting that is not a secret", () => {
    expect(holdsTypedLogin({ api_key: MARKER, password: MARKER }, schema)).toBe(false);
    expect(holdsTypedLogin({ api_key: "", mode: "eco" }, schema)).toBe(false);
  });
});
