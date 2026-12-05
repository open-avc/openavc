import { describe, it, expect, vi, afterEach } from "vitest";
import { macroReferences } from "./macroReferences";

function mockFetch(reply: { ok: boolean; status: number; body?: unknown } | Error) {
  const fn = reply instanceof Error
    ? vi.fn().mockRejectedValue(reply)
    : vi.fn().mockResolvedValue({
      ok: reply.ok,
      status: reply.status,
      headers: new Headers({ "content-type": "application/json" }),
      json: async () => reply.body,
      text: async () => JSON.stringify(reply.body ?? ""),
    });
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("macroReferences", () => {
  it("posts the macros and UI it is given for that macro, and hands back each finding's sentence in order", async () => {
    const fetchFn = mockFetch({
      ok: true,
      status: 200,
      body: {
        references: [
          { kind: "macro", macro_id: "start", steps: 1, message: 'Macro "Start": 1 step(s)' },
          { kind: "script", script_id: "s", file: "s.py", message: 'Script "s.py"' },
        ],
      },
    });
    const macros = [{ id: "start", name: "Start", steps: [] }];
    const ui = { pages: [], master_elements: [] };
    expect(await macroReferences("lights on", { macros, ui })).toEqual([
      'Macro "Start": 1 step(s)',
      'Script "s.py"',
    ]);
    const [url, init] = fetchFn.mock.calls[0];
    expect(url).toContain("/macros/lights%20on/references");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body)).toEqual({ macros, ui });
  });

  it("answers an empty list when nothing names the macro", async () => {
    mockFetch({ ok: true, status: 200, body: { references: [] } });
    expect(await macroReferences("m", { macros: [], ui: { pages: [] } })).toEqual([]);
  });

  it("answers undefined, never an empty list, when the platform could not be asked", async () => {
    mockFetch({ ok: false, status: 422, body: { detail: "Not a project's macros and UI" } });
    expect(await macroReferences("m", { macros: [], ui: { pages: [] } })).toBeUndefined();
    mockFetch(new Error("offline"));
    expect(await macroReferences("m", { macros: [], ui: { pages: [] } })).toBeUndefined();
    mockFetch({ ok: true, status: 200, body: { nothing: true } });
    expect(await macroReferences("m", { macros: [], ui: { pages: [] } })).toBeUndefined();
    mockFetch({ ok: true, status: 200, body: { references: [{ kind: "macro" }] } });
    expect(await macroReferences("m", { macros: [], ui: { pages: [] } })).toBeUndefined();
  });
});
