// Validate measures a page with the theme the panel draws the project with: a
// slider's thumb and a Sub-page Container's border come from the theme file,
// and nothing written under `theme_overrides.element_defaults` is one of them,
// since the panel draws none of it.
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ProjectConfig } from "../../api/types";
import { projectIssues } from "./projectIssues";

vi.mock("../../api/commandIssues", () => ({ commandIssues: vi.fn(async () => undefined) }));
vi.mock("../../api/pageIssues", () => ({ pageIssues: vi.fn(async () => undefined) }));

/** A slider 112px tall: room for one with the panel's own 44px thumb, not with a 70px one. */
function project(settings: Record<string, unknown>): ProjectConfig {
  return {
    devices: [], macros: [], variables: [], scripts: [],
    ui: {
      settings,
      master_elements: [],
      pages: [{
        id: "main", name: "Main", page_type: "page",
        elements: [{ id: "level", type: "slider", bindings: {} }],
        layouts: [{
          id: "landscape", orientation: "landscape", primary: true, hidden: [],
          placements: { level: { x: 0, y: 0, w: 50, h: 14 } },
        }],
      }],
    },
  } as unknown as ProjectConfig;
}

function themeAnswers(element_defaults: Record<string, unknown>) {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ variables: {}, element_defaults }) })));
}

/** What Validate says about the slider's thumb. */
const said = async (p: ProjectConfig) =>
  (await projectIssues(p)).map((i) => i.message).filter((m) => m.includes("thumb"));

afterEach(() => vi.unstubAllGlobals());

describe("Validate and the theme", () => {
  it("measures a slider with the thumb the project's theme draws", async () => {
    themeAnswers({ slider: { thumb_size: 5 } });
    expect(await said(project({ theme_id: "acme" }))).toEqual([expect.stringContaining("slider thumb is 70px")]);
  });

  it("does not measure with control defaults written in the project's overrides", async () => {
    themeAnswers({});
    expect(await said(project({ theme_overrides: { element_defaults: { slider: { thumb_size: 5 } } } }))).toEqual([]);
  });

  it("still reports when the theme cannot be read", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("offline"))));
    const issues = await projectIssues(project({ theme_id: "acme" }));
    expect(issues.map((i) => i.message)).toEqual(["Interactive element has no action"]);
  });
});
