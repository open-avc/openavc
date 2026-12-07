import { beforeEach, describe, it, expect, vi } from "vitest";

// A delete of a control or a master in the Builder says what still names it:
// the controls, macros, triggers and variables the project holds
// (controlReferences, held to the AI's delete by its own cases) and the
// scripts that read, write or watch one of its keys. Nothing is said when
// nothing names it, or while a control of that id is still in the project.

const toasts = vi.hoisted(() => ({ lasting: vi.fn() }));
const scripts = vi.hoisted(() => ({ refs: vi.fn() }));
vi.mock("../../store/toastStore", () => ({
  showError: vi.fn(), showInfo: vi.fn(), showSuccess: vi.fn(), showLastingWarning: toasts.lasting,
}));
vi.mock("../../api/stateClient", () => ({ getScriptReferences: scripts.refs }));

import { deleteMaster, removeControls, type EditPages } from "./elementEdits";
import { el, page } from "../../test/uiBuilderHarness";
import type { MasterElement, ProjectConfig, ScriptReference, UIElement, UIPage } from "../../api/types";
import type { EditRun } from "./useEditRun";

const showsLabel = (key: string) => ({ bindings: { show: { text: { key } } } }) as unknown as Partial<UIElement>;

function project(over: Partial<ProjectConfig> = {}, pages?: UIPage[], masters: MasterElement[] = []): ProjectConfig {
  return {
    project: { id: "p", name: "P" },
    variables: [{ id: "mirror", type: "string", default: "", source_key: "ui.power_btn.label" }],
    macros: [{
      id: "show", name: "Show Laptop",
      steps: [{ action: "state.set", key: "ui.power_btn.visible", value: true }],
      triggers: [{ id: "on_press", type: "event", event_pattern: "ui.press.power_btn" }],
    }],
    scripts: [],
    ui: {
      settings: {},
      pages: pages ?? [
        page("main", [el("power_btn", "button"), el("level_in", "slider")], {}),
        page("other", [el("status", "label", showsLabel("ui.power_btn.label"))], {}),
      ],
      master_elements: masters,
    },
    ...over,
  } as unknown as ProjectConfig;
}

function deleting(p: ProjectConfig, ids: string[]) {
  const editPages: EditPages = () => {};
  removeControls({ page: p.ui.pages[0], editPages, project: p }, ids);
}

const flush = () => new Promise((done) => setTimeout(done, 0));

beforeEach(() => {
  toasts.lasting.mockReset();
  scripts.refs.mockReset();
});

describe("deleting a control", () => {
  it("says what still names it, in the project's order, and what to do", () => {
    deleting(project(), ["power_btn"]);
    expect(toasts.lasting).toHaveBeenCalledTimes(1);
    expect(toasts.lasting).toHaveBeenCalledWith(
      '"power_btn" is still named by control "status" on page "Other", macro "Show Laptop", '
      + 'trigger "on_press" in macro "Show Laptop" and variable "mirror". '
      + "Update or remove them, or undo the delete.",
    );
  });

  it("says nothing when nothing names it", () => {
    deleting(project(), ["level_in"]);
    expect(toasts.lasting).not.toHaveBeenCalled();
  });

  it("says nothing while a control of that id is still on another page", () => {
    const pages = [
      page("main", [el("power_btn", "button")], {}),
      page("other", [el("power_btn", "button"), el("status", "label", showsLabel("ui.power_btn.label"))], {}),
    ];
    deleting(project({}, pages), ["power_btn"]);
    expect(toasts.lasting).not.toHaveBeenCalled();
  });

  it("names each deleted control something still names, in one message", () => {
    const p = project({
      variables: [
        { id: "mirror", label: "Mirror", type: "string", default: "", source_key: "ui.power_btn.label" },
        { id: "level", label: "Level", type: "number", default: 0, source_key: "ui.level_in.value" },
      ],
      macros: [],
    } as Partial<ProjectConfig>);
    deleting(p, ["power_btn", "level_in"]);
    expect(toasts.lasting).toHaveBeenCalledWith(
      '"power_btn" is still named by control "status" on page "Other" and variable "mirror". '
      + '"level_in" is still named by variable "level". Update or remove them, or undo the delete.',
    );
  });

  it("reads the scripts when the project has any, and names each script once", async () => {
    const lines: ScriptReference[] = [
      { script_id: "room", script_name: "room.py", key: "ui.power_btn.label", usage_type: "write", line: 3 },
      { script_id: "room", script_name: "room.py", key: "ui.power_btn.visible", usage_type: "write", line: 9 },
      { script_id: "other", script_name: "other.py", key: "ui.power_btn2.label", usage_type: "write", line: 1 },
    ];
    scripts.refs.mockResolvedValue(lines);
    const p = project({ variables: [], macros: [], scripts: [{ id: "room", file: "room.py", enabled: true, description: "" }] } as Partial<ProjectConfig>,
      [page("main", [el("power_btn", "button")], {})]);
    deleting(p, ["power_btn"]);
    expect(toasts.lasting).not.toHaveBeenCalled();
    await flush();
    expect(toasts.lasting).toHaveBeenCalledWith(
      '"power_btn" is still named by script "room.py". Update or remove them, or undo the delete.',
    );
  });

  it("says what the project holds when the scripts cannot be read", async () => {
    scripts.refs.mockRejectedValue(new Error("offline"));
    deleting(project({ scripts: [{ id: "room", file: "room.py", enabled: true, description: "" }] } as Partial<ProjectConfig>), ["level_in", "power_btn"]);
    await flush();
    expect(toasts.lasting).toHaveBeenCalledTimes(1);
    expect(toasts.lasting.mock.calls[0][0]).toMatch(/^"power_btn" is still named by control "status"/);
  });
});

describe("deleting a master", () => {
  it("says what still names it", () => {
    const masters = [
      el("room_title", "label") as unknown as MasterElement,
      el("header", "label", showsLabel("ui.room_title.label")) as unknown as MasterElement,
    ];
    const p = project({ variables: [], macros: [] } as Partial<ProjectConfig>, undefined, masters);
    const run: EditRun = { commit: () => {}, join: () => {} };
    deleteMaster({ project: p, masters, run }, "room_title");
    expect(toasts.lasting).toHaveBeenCalledWith(
      '"room_title" is still named by master "header". Update or remove them, or undo the delete.',
    );
  });
});
