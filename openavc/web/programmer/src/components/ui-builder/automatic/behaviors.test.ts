import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Which of a stylesheet's classes a person can put on a control, and what the
 * example script leaves behind when the system does not allow it.
 */

const mocks = vi.hoisted(() => ({
  createScript: vi.fn(),
  state: { project: { variables: [] as { id: string }[] } as { variables: { id: string }[] } | null },
}));

vi.mock("../../../api/restClient", () => ({ createScript: mocks.createScript }));
vi.mock("../../../store/saveState", () => ({ saveNow: vi.fn(async () => true) }));
vi.mock("../../../store/projectStore", () => ({
  useProjectStore: {
    getState: () => ({
      project: mocks.state.project,
      update: (patch: { variables: { id: string }[] }) => Object.assign(mocks.state.project as object, patch),
      load: async () => {},
    }),
  },
}));

import { BEHAVIORS, ownClassNames, starterState } from "./behaviors";
import { addStarterScript } from "./starterScript";

describe("ownClassNames", () => {
  it("leaves out every class the panel puts on by itself", () => {
    const examples = BEHAVIORS.map((behavior) => behavior.css ?? "").join("\n");
    expect(ownClassNames(`${examples}\n.lock-title { font-size: 0; }`)).toEqual([]);
    expect(ownClassNames(".projector.device-offline::after { content: 'x'; }\n.brand:hover {}")).toEqual(["projector", "brand"]);
  });
});

describe("starterState", () => {
  it("does not take a class of the project's own for a changed example", () => {
    const touch = BEHAVIORS.find((behavior) => behavior.setting === "auto_touch_effects")?.css ?? "";
    expect(starterState(".brand { color: red; }", touch)).toBe("none");
  });
});

describe("addStarterScript", () => {
  const script = BEHAVIORS.find((behavior) => behavior.script)?.script;
  if (!script) throw new Error("no behavior has an example script");
  beforeEach(() => {
    mocks.state.project = { variables: [] };
    mocks.createScript.mockReset();
  });

  it("leaves the project as it was when the system refuses the script", async () => {
    mocks.createScript.mockRejectedValue(new Error("Creating or editing code needs a Programmer password."));
    await expect(addStarterScript(script)).rejects.toThrow("Programmer password");
    expect(mocks.state.project?.variables).toEqual([]);
  });

  it("adds the variable the script fills, once", async () => {
    mocks.createScript.mockResolvedValue({});
    await addStarterScript(script);
    await addStarterScript(script);
    expect(mocks.state.project?.variables.map((variable) => variable.id)).toEqual([script.variable.id]);
  });
});
