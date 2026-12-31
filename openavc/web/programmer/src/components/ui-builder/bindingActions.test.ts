import { describe, it, expect } from "vitest";
import {
  actionDanglingRef,
  actionIncompleteCheck,
  actionsCommandDevice,
  elementCommandActions,
  projectCommandActions,
  slotActions,
  type BindingRefIds,
} from "./uiBuilderHelpers";
import { bindingRefIds } from "./bindingActions";
import type { ProjectConfig, UIElement } from "../../api/types";

// The binding card's Broken and Incomplete badges, the "does this control reach
// its device" check behind its Add-a-command button, and the walk that collects
// every command for the platform to judge. These pin what each says today. Each
// reads a value_map option as one action, as the runtime runs it and Validate
// reads it; an option written as a list holds none, and the Broken badge says so.

const IDS: BindingRefIds = {
  deviceIds: new Set(["amp"]),
  macroIds: new Set(["all_on"]),
  pageIds: new Set(["main", "media_sub"]),
  subpageIds: new Set(["media_sub"]),
  containerIds: new Set(["source_box"]),
};

describe("slotActions", () => {
  it("reads a list, dropping what is not an action", () => {
    const a = { action: "macro" };
    expect(slotActions({ press: [a, null, 3, "x", { action: "b" }] }, "press")).toEqual([a, { action: "b" }]);
  });

  it("reads one action written on its own, and nothing from an empty one", () => {
    expect(slotActions({ press: { action: "macro" } }, "press")).toEqual([{ action: "macro" }]);
    expect(slotActions({ press: {} }, "press")).toEqual([]);
  });

  it("reads nothing from a missing slot, a missing map, or a value that is not an object", () => {
    expect(slotActions({}, "press")).toEqual([]);
    expect(slotActions(undefined, "press")).toEqual([]);
    expect(slotActions({ press: "macro" }, "press")).toEqual([]);
  });
});

describe("actionDanglingRef: the Broken badge", () => {
  it("names a missing device, macro or page in the badge's words", () => {
    expect(actionDanglingRef({ action: "device.command", device: "ghost" }, IDS)).toBe('Device "ghost" not found');
    expect(actionDanglingRef({ action: "macro", macro: "ghost" }, IDS)).toBe('Macro "ghost" not found');
    expect(actionDanglingRef({ action: "ui.navigate", page: "ghost" }, IDS)).toBe('Page "ghost" not found');
  });

  it("takes what exists, the panel's own targets, and a field not filled in", () => {
    for (const a of [
      { action: "device.command", device: "amp" },
      { action: "macro", macro: "all_on" },
      { action: "ui.navigate", page: "main" },
      { action: "ui.navigate", page: "$back" },
      { action: "ui.navigate", page: "$dismiss" },
      { action: "device.command" },
      { action: "macro", macro: "" },
      { action: "ui.navigate" },
    ]) {
      expect(actionDanglingRef(a, IDS)).toBeNull();
    }
  });

  it("reads the field each action names and no other", () => {
    expect(actionDanglingRef({ action: "macro", macro: "all_on", device: "ghost", page: "ghost" }, IDS)).toBeNull();
    expect(actionDanglingRef({ action: "state.set", key: "x", device: "ghost", macro: "ghost", page: "ghost" }, IDS)).toBeNull();
  });

  it("finds the first broken option of a value_map, nested maps included", () => {
    const map = {
      action: "value_map",
      map: {
        a: { action: "macro", macro: "all_on" },
        b: { action: "value_map", map: { x: { action: "device.command", device: "ghost_deep" } } },
        c: { action: "macro", macro: "ghost_later" },
      },
    };
    expect(actionDanglingRef(map, IDS)).toBe('Device "ghost_deep" not found');
  });

  it("says an option written as a list, or as anything but an action, runs nothing, and does not look inside it", () => {
    expect(actionDanglingRef(
      { action: "value_map", map: { a: { action: "macro", macro: "all_on" }, b: [{ action: "macro", macro: "ghost" }] } },
      IDS,
    )).toBe('Option "b" holds a list of actions, and an option runs one, so choosing it runs nothing. Choose one action for it');
    expect(actionDanglingRef({ action: "value_map", map: { a: "macro" } }, IDS))
      .toBe('Option "a" holds no action, so choosing it runs nothing. Choose one action for it');
  });

  it("takes an option left empty, and looks inside no map written as a list", () => {
    expect(actionDanglingRef({ action: "value_map", map: { a: null } }, IDS)).toBeNull();
    expect(actionDanglingRef({ action: "value_map", map: [{ action: "ui.navigate", page: "ghost" }] }, IDS)).toBeNull();
  });

  it("has nothing to say about a map that is not an object", () => {
    expect(actionDanglingRef({ action: "value_map", map: "macro" }, IDS)).toBeNull();
    expect(actionDanglingRef({ action: "value_map" }, IDS)).toBeNull();
  });
});

describe("actionIncompleteCheck: the Incomplete badge", () => {
  it("wants the field each action cannot run without", () => {
    const cases: [Record<string, unknown>, boolean][] = [
      [{ action: "device.command", device: "amp", command: "on" }, false],
      [{ action: "device.command", device: "amp" }, true],
      [{ action: "device.command", command: "on" }, true],
      [{ action: "macro", macro: "m" }, false],
      [{ action: "macro" }, true],
      [{ action: "state.set", key: "var.x" }, false],
      [{ action: "state.set", value: 1 }, true],
      [{ action: "ui.navigate", page: "main" }, false],
      [{ action: "ui.navigate" }, true],
      [{ action: "script.call", function: "f" }, false],
      [{ action: "script.call" }, true],
      [{ action: "event.emit", event: "custom.x" }, false],
      [{ action: "event.emit" }, true],
      [{ action: "something.else" }, false],
      [{}, true],
      [{ action: "" }, true],
    ];
    for (const [a, incomplete] of cases) {
      expect([a, actionIncompleteCheck(a)]).toEqual([a, incomplete]);
    }
  });

  it("calls an empty or missing value_map incomplete, and one whose map is not an object", () => {
    expect(actionIncompleteCheck({ action: "value_map" })).toBe(true);
    expect(actionIncompleteCheck({ action: "value_map", map: {} })).toBe(true);
    expect(actionIncompleteCheck({ action: "value_map", map: 5 })).toBe(true);
    // Text or a list where the map should be: the runtime picks no option from it.
    expect(actionIncompleteCheck({ action: "value_map", map: "ab" })).toBe(true);
    expect(actionIncompleteCheck({ action: "value_map", map: [{ action: "macro", macro: "m" }] })).toBe(true);
  });

  it("looks into each option's one action and a nested map, and not inside a list", () => {
    const done = { action: "macro", macro: "m" };
    expect(actionIncompleteCheck({ action: "value_map", map: { a: done, b: { action: "macro" } } })).toBe(true);
    expect(actionIncompleteCheck({ action: "value_map", map: { a: { action: "value_map", map: {} } } })).toBe(true);
    // A list option holds no action; the Broken badge says so, not this one.
    expect(actionIncompleteCheck({ action: "value_map", map: { a: done, b: [{ action: "macro" }], c: null } })).toBe(false);
  });
});

describe("actionsCommandDevice: does the control reach its device", () => {
  const cmd = { action: "device.command", device: "amp", command: "on" };

  it("sees a command in the list, or as an option of a value_map", () => {
    expect(actionsCommandDevice([{ action: "macro" }, cmd])).toBe(true);
    expect(actionsCommandDevice([{ action: "value_map", map: { a: cmd } }])).toBe(true);
  });

  it("sees no command in an option written as a list, or a map written as one", () => {
    expect(actionsCommandDevice([{ action: "value_map", map: { a: [{ action: "macro" }, cmd] } }])).toBe(false);
    expect(actionsCommandDevice([{ action: "value_map", map: [cmd] }])).toBe(false);
  });

  it("counts a command with nothing filled in", () => {
    expect(actionsCommandDevice([{ action: "device.command" }])).toBe(true);
  });

  it("looks one value_map deep, and no deeper", () => {
    expect(actionsCommandDevice([{ action: "value_map", map: { a: { action: "value_map", map: { b: cmd } } } }])).toBe(false);
  });

  it("sees nothing in an empty list, other actions, or a map that is not an object", () => {
    expect(actionsCommandDevice([])).toBe(false);
    expect(actionsCommandDevice([{ action: "macro", macro: "m" }])).toBe(false);
    expect(actionsCommandDevice([{ action: "value_map", map: "device.command" }])).toBe(false);
    expect(actionsCommandDevice([{ action: "value_map", map: { a: null, b: "device.command" } }])).toBe(false);
  });
});

describe("elementCommandActions and projectCommandActions: what the platform is asked about", () => {
  const cmd = (name: string) => ({ action: "device.command", device: "amp", command: name });

  it("walks the slots in their fixed order, each action before its options by value, nesting included", () => {
    const a = cmd("a"), b = cmd("b"), c = cmd("c"), d = cmd("d"), e = cmd("e");
    const el = {
      id: "s1", type: "select",
      bindings: {
        do: {
          change: [{ action: "value_map", map: { z: d, x: { action: "value_map", map: { y: c } }, w: b } }],
          press: [a],
          route: e,
        },
      },
    } as unknown as UIElement;
    const found = elementCommandActions(el);
    expect(found).toEqual([a, b, c, d, e]);
    found.forEach((f, i) => expect(f).toBe([a, b, c, d, e][i]));
  });

  it("asks about no command in an option written as a list", () => {
    const el = {
      id: "s1", type: "select",
      bindings: { do: { change: [{ action: "value_map", map: { a: cmd("one"), b: [cmd("listed")] } }] } },
    } as unknown as UIElement;
    expect(elementCommandActions(el)).toEqual([cmd("one")]);
  });

  it("takes a toggle's off action, a long press's action and a matrix row's own route", () => {
    const a = cmd("a"), off = cmd("off"), hold = cmd("hold"), route = cmd("route"), row = cmd("row");
    const toggle = {
      id: "t1", type: "button",
      bindings: { do: { press: [{ ...a, off_action: off, hold_action: hold }] } },
    } as unknown as UIElement;
    const found = elementCommandActions(toggle);
    expect(found).toEqual([{ ...a, off_action: off, hold_action: hold }, off, hold]);
    expect(found[1]).toBe(off);
    const matrix = {
      id: "mx", type: "matrix",
      matrix_config: { sources: [{ value: 1 }], destinations: [{ value: 1 }, { value: 2, route: [row, "x"] }] },
      bindings: { do: { route: [route] } },
    } as unknown as UIElement;
    expect(elementCommandActions(matrix)).toEqual([route, row]);
    expect(elementCommandActions(matrix)[1]).toBe(row);
  });

  it("leaves out a command written where no press runs it", () => {
    // An Off action on a release, a Long Press on a press action after the
    // first that has one, an Off action inside another: the press never reads
    // any of them. What it does read follows the action holding it.
    const a = cmd("a"), r = cmd("r");
    const el = {
      id: "b1", type: "button",
      bindings: {
        do: {
          press: [
            { ...a, off_action: { ...cmd("off"), off_action: cmd("off_in_off") }, hold_action: cmd("hold") },
            { ...cmd("b"), hold_action: cmd("second") },
          ],
          release: [{ ...r, off_action: cmd("off_on_release") }],
        },
      },
    } as unknown as UIElement;
    expect(elementCommandActions(el).map((found) => found.command)).toEqual(["a", "off", "hold", "b", "r"]);
  });

  it("leaves out a control's command with no device chosen yet, unlike a macro step's", () => {
    const el = { id: "b1", type: "button", bindings: { do: { press: [{ action: "device.command", command: "on" }] } } } as unknown as UIElement;
    expect(elementCommandActions(el)).toEqual([]);
  });

  it("skips an option that is not an action, and a control with no bindings", () => {
    const a = cmd("a");
    const el = { id: "s1", type: "select", bindings: { do: { change: [{ action: "value_map", map: { x: null, y: "a", z: a } }] } } } as unknown as UIElement;
    expect(elementCommandActions(el)).toEqual([a]);
    expect(elementCommandActions({ id: "b", type: "button" } as unknown as UIElement)).toEqual([]);
    expect(projectCommandActions({ ui: { pages: [{ id: "p" }] }, macros: [] } as unknown as ProjectConfig)).toEqual([]);
  });

  it("collects a macro's group command and a command with no device, and not a step with no command", () => {
    const group = { action: "group.command", group: "rooms", command: "on" };
    const deviceless = { action: "device.command", command: "on" };
    const p = {
      ui: { pages: [], master_elements: [] },
      macros: [{ id: "m", name: "M", steps: [group, deviceless, { action: "group.command", group: "rooms" }, { action: "macro", macro: "x", command: "on" }] }],
    } as unknown as ProjectConfig;
    expect(projectCommandActions(p)).toEqual([group, deviceless]);
  });

  it("takes pages, then masters, then each macro's steps with a branch's steps after the step that holds them", () => {
    const onPage = cmd("page"), onMaster = cmd("master");
    const s1 = cmd("s1"), t1 = cmd("t1"), t2 = cmd("t2"), e1 = cmd("e1"), s2 = cmd("s2");
    const p = {
      ui: {
        pages: [{ id: "main", elements: [{ id: "b", type: "button", bindings: { do: { press: [onPage] } } }] }],
        master_elements: [{ id: "mb", type: "button", bindings: { do: { press: [onMaster] } } }],
      },
      macros: [
        { id: "m1", name: "M1", steps: [s1, { ...cmd("cond"), then_steps: [t1, { action: "conditional", then_steps: [t2] }], else_steps: [e1] }] },
        { id: "m2", name: "M2", steps: [s2] },
      ],
    } as unknown as ProjectConfig;
    expect(projectCommandActions(p).map((a) => a.command)).toEqual(["page", "master", "s1", "cond", "t1", "t2", "e1", "s2"]);
  });

  it("asks nothing of a project with no pages, masters or macros", () => {
    expect(projectCommandActions({} as ProjectConfig)).toEqual([]);
    expect(projectCommandActions({ ui: {}, macros: [{ id: "m", name: "M" }] } as unknown as ProjectConfig)).toEqual([]);
  });
});

describe("a sub-page, in a page move and in a switch", () => {
  const show = (container?: string, page?: string) => actionDanglingRef({ action: "ui.subpage", container, page }, IDS);

  it("is no page a move lands on, and the badge says so", () => {
    expect(actionDanglingRef({ action: "ui.navigate", page: "media_sub" }, IDS)).toBe('Page "media_sub" is a sub-page');
    const map = { action: "value_map", map: { a: { action: "ui.navigate", page: "media_sub" } } };
    expect(actionDanglingRef(map, IDS)).toBe('Page "media_sub" is a sub-page');
  });

  it("is what a switch shows, in a Sub-page Container: the container is checked first", () => {
    expect(show("source_box", "media_sub")).toBeNull();
    expect(show("ghost_box", "media_sub")).toBe('Sub-page Container "ghost_box" not found');
    expect(show("ghost_box", "ghost")).toBe('Sub-page Container "ghost_box" not found');
    expect(show("source_box", "ghost")).toBe('Sub-page "ghost" not found');
    expect(show("source_box", "main")).toBe('Page "main" is not a sub-page');
  });

  it("is not asked of a switch's field that is not filled in, nor of the panel's own moves", () => {
    expect(show()).toBeNull();
    expect(show("source_box")).toBeNull();
    expect(show(undefined, "media_sub")).toBeNull();
    expect(show("source_box", "$back")).toBe('Sub-page "$back" not found');
  });

  it("leaves a switch Incomplete until it has both its container and its sub-page", () => {
    expect(actionIncompleteCheck({ action: "ui.subpage", container: "source_box", page: "media_sub" })).toBe(false);
    expect(actionIncompleteCheck({ action: "ui.subpage", container: "source_box" })).toBe(true);
    expect(actionIncompleteCheck({ action: "ui.subpage", page: "media_sub" })).toBe(true);
    expect(actionIncompleteCheck({ action: "ui.subpage", container: "", page: "media_sub" })).toBe(true);
  });
});

describe("bindingRefIds", () => {
  it("lists the sub-pages among the pages, and the containers on the pages and among the masters", () => {
    const project = {
      devices: [{ id: "amp" }],
      macros: [{ id: "all_on" }],
      ui: {
        pages: [
          { id: "main", elements: [{ id: "source_box", type: "subpage_container" }, { id: "b", type: "button" }] },
          { id: "media_sub", page_type: "subpage", elements: [{ id: "inner_box", type: "subpage_container" }] },
          { id: "bare" },
        ],
        master_elements: [{ id: "status_box", type: "subpage_container" }, { id: "logo", type: "image" }],
      },
    } as unknown as ProjectConfig;
    const ids = bindingRefIds(project);
    expect([...ids.deviceIds]).toEqual(["amp"]);
    expect([...ids.macroIds]).toEqual(["all_on"]);
    expect([...ids.pageIds]).toEqual(["main", "media_sub", "bare"]);
    expect([...ids.subpageIds]).toEqual(["media_sub"]);
    expect([...ids.containerIds]).toEqual(["source_box", "inner_box", "status_box"]);
  });

  it("has what a collection being edited uses in the projects it is for, and no more of what it names", () => {
    const names = { device: { not_connected_lx: "lx", deleted_mixer: "mix" }, page: { not_connected_two: "two" }, macro: { go_2: "go" } };
    const project = {
      devices: [{ id: "amp" }], macros: [], ui: { pages: [{ id: "main", elements: [] }] },
      added_collections: [{ id: "a1", editing: { id: "c1", page: "main", names } }, { id: "a2", editing: null }, { id: "a3" }],
    } as unknown as ProjectConfig;
    const ids = bindingRefIds(project);
    expect([...ids.deviceIds]).toEqual(["amp", "not_connected_lx"]);
    expect([...ids.pageIds]).toEqual(["main", "not_connected_two"]);
    expect([...ids.macroIds]).toEqual([]);
  });

  it("reads a project with no master elements", () => {
    const project = { devices: [], macros: [], ui: { pages: [{ id: "main", elements: [] }] } } as unknown as ProjectConfig;
    expect([...bindingRefIds(project).containerIds]).toEqual([]);
  });
});
