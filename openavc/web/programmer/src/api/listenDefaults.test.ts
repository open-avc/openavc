import { describe, expect, it } from "vitest";
import { DEFAULT_HTTP_PORT, DEFAULT_TLS_PORT, httpPortOf, redirectsHttp, tlsPortOf } from "./listenDefaults";

describe("the listener defaults", () => {
  it("reads a port left out as the server's default", () => {
    expect(tlsPortOf({})).toBe(DEFAULT_TLS_PORT);
    expect(tlsPortOf(undefined)).toBe(DEFAULT_TLS_PORT);
    expect(httpPortOf({})).toBe(DEFAULT_HTTP_PORT);
    expect(httpPortOf(null)).toBe(DEFAULT_HTTP_PORT);
  });

  it("reads a port that is set as set", () => {
    expect(tlsPortOf({ port: 9443 })).toBe(9443);
    expect(httpPortOf({ http_port: 9090 })).toBe(9090);
  });

  it("reads the redirect as on unless it is saved off", () => {
    expect(redirectsHttp({})).toBe(true);
    expect(redirectsHttp(undefined)).toBe(true);
    expect(redirectsHttp({ redirect_http: true })).toBe(true);
    expect(redirectsHttp({ redirect_http: false })).toBe(false);
  });
});
