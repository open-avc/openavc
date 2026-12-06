import { describe, it, expect } from "vitest";
import type { SystemConfig } from "../../api/restClient";
import { restartOwed, settingNames } from "./settingsDraft";

const config = (pending: string[]) => ({
  _restart: { pending, applies_at_restart: ["network.http_port", "tls.enabled"] },
}) as unknown as SystemConfig;

describe("restartOwed", () => {
  it("is owed while the server says a saved setting waits", () => {
    expect(restartOwed(config(["network.trusted_proxies"]), {}, false)).toBe(true);
  });

  it.each([
    [{ network: { http_port: 9090 } }, true],
    [{ tls: { enabled: true } }, true],
    [{ logging: { level: "debug" } }, false],
    [{ kiosk: { enabled: true } }, false],
  ])("for an unsaved %j: %s, by the server's list", (unsaved, expected) => {
    expect(restartOwed(config([]), unsaved as Partial<SystemConfig>, false)).toBe(expected);
  });

  it("counts who can connect as one choice, changed or not", () => {
    const listen = {
      _restart: { pending: [], applies_at_restart: ["network.accept_connections_from"] },
    } as unknown as SystemConfig;
    const edited = { network: { accept_connections_from: "any" } } as Partial<SystemConfig>;
    expect(restartOwed(listen, edited, false)).toBe(false);
    expect(restartOwed(listen, edited, true)).toBe(true);
    expect(restartOwed(listen, {}, true)).toBe(true);
  });

  it("is not owed before the config has come, or from a server that does not say", () => {
    expect(restartOwed(null, { network: { http_port: 9090 } } as Partial<SystemConfig>, true)).toBe(false);
    expect(restartOwed({} as SystemConfig, { network: { http_port: 9090 } } as Partial<SystemConfig>, true)).toBe(false);
  });
});

describe("settingNames", () => {
  it("names each setting as the server does", () => {
    expect(settingNames({ network: { http_port: 1, trusted_proxies: [] }, tls: { enabled: true } }))
      .toEqual(["network.http_port", "network.trusted_proxies", "tls.enabled"]);
    expect(settingNames(null)).toEqual([]);
  });
});
