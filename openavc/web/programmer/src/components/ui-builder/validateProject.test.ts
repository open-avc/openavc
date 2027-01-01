import { describe, it, expect } from "vitest";
import { readFileSync } from "fs";
import { resolve } from "path";
import { validateProject } from "./validateProject";
import type { MissingPage, PageIssue } from "../../api/pageIssues";
import type { ProjectConfig } from "../../api/types";

// Validate is the list an integrator reads before handing a room over. These
// pin what it says today, check by check: the words, where each one points, the
// severity, and the order the list comes back in. A finding that moves, changes
// its wording or drops out is a change somebody reading the list will see.

type El = Record<string, unknown>;

/** Spaced out and given something to draw, so the page review stays quiet and
 *  only the reference checks speak. */
function placed(elements: El[]): Record<string, { x: number; y: number; w: number; h: number }> {
  return Object.fromEntries(
    elements.map((e, i) => [e.id, { x: (i % 4) * 25, y: Math.floor(i / 4) * 15, w: 20, h: 12.5 }]),
  );
}

interface Fixture {
  elements?: El[];
  pages?: Record<string, unknown>[];
  masters?: El[];
  macros?: Record<string, unknown>[];
  groups?: Record<string, unknown>[];
  idle?: string;
  variables?: Record<string, unknown>[];
}

function project({ elements = [], pages, masters = [], macros = [], groups, idle, variables }: Fixture): ProjectConfig {
  return {
    project: { id: "p", name: "P" },
    devices: [{ id: "amp", name: "Amp", driver: "acme_amp" }],
    ...(variables ? { variables } : {}),
    ...(groups ? { device_groups: groups } : {}),
    macros: [{ id: "all_on", name: "All On", steps: [] }, ...macros],
    ui: {
      settings: idle === undefined ? {} : { idle_page: idle },
      master_elements: masters,
      pages: pages ?? [
        {
          id: "main",
          name: "Main",
          elements,
          layouts: [
            { id: "landscape", orientation: "landscape", primary: true, placements: placed(elements), hidden: [] },
          ],
        },
        { id: "other", name: "Other", elements: [], layouts: [] },
      ],
    },
  } as unknown as ProjectConfig;
}

/** What Validate says apart from the page review, which has its own pins and
 *  whose sentences open with the element's id and type. */
function checked(
  p: ProjectConfig,
  answers?: Map<Record<string, unknown>, string[]>,
  held?: PageIssue[],
  missing?: MissingPage[],
) {
  return validateProject(p, { commandSaid: answers, held, missing }).filter(
    (i) => !(i.elementId && i.message.startsWith(`${i.elementId} (`)),
  );
}

/** A page the platform says something outside the pages' controls names
 *  that is not there (`missing_pages`); its sentence is the platform's. */
const missingPage = (message: string, at: Partial<MissingPage> = {}): MissingPage =>
  ({ code: "missing", message, element: null, macro: null, step: null, ...at });

const at = (id: string, where = "") => ({
  location: `Main > ${id}${where}`,
  pageId: "main",
  elementId: id,
});

describe("validateProject: a page nav's target", () => {
  it("names a target page that is not in the project", () => {
    const nav = { id: "nav1", type: "page_nav", label: "Go", target_page: "ghost", bindings: {} };
    expect(checked(project({ elements: [nav] }))).toEqual([
      { severity: "error", message: 'Target page "ghost" does not exist', ...at("nav1") },
    ]);
  });

  it("says one a collection left to be chosen as that, there and in an action", () => {
    const nav = { id: "nav1", type: "page_nav", label: "Go", target_page: "not_connected_lobby", bindings: {} };
    const button = { id: "b1", type: "button", label: "B", bindings: { do: { press: [{ action: "macro", macro: "not_connected_start" }] } } };
    expect(checked(project({ elements: [nav, button] })).map((one) => one.message)).toEqual([
      "Target page: Not chosen yet (was lobby)", expect.stringMatching(/Not chosen yet \(was start\)$/),
    ]);
  });

  it("takes a page that exists, the panel's own targets, and no target at all", () => {
    const elements = [
      { id: "nav1", type: "page_nav", label: "Go", target_page: "other", bindings: {} },
      { id: "nav2", type: "page_nav", label: "Back", target_page: "$back", bindings: {} },
      { id: "nav3", type: "page_nav", label: "Close", target_page: "$dismiss", bindings: {} },
      { id: "nav4", type: "page_nav", label: "None", target_page: "", bindings: {} },
    ];
    expect(checked(project({ elements }))).toEqual([]);
  });

  it("is asked only of a page nav", () => {
    const button = {
      id: "b1", type: "button", label: "B", target_page: "ghost",
      bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } },
    };
    expect(checked(project({ elements: [button] }))).toEqual([]);
  });
});

describe("validateProject: a control's grant", () => {
  it("names each granted device that is gone, in the order granted", () => {
    const custom = { id: "c1", type: "custom", grant: { devices: ["amp", "ghost", "gone"] }, bindings: {} };
    expect(checked(project({ elements: [custom] }))).toEqual([
      { severity: "error", message: 'Granted device "ghost" not found, so this control cannot read or control it', ...at("c1") },
      { severity: "error", message: 'Granted device "gone" not found, so this control cannot read or control it', ...at("c1") },
    ]);
  });
});

describe("validateProject: what a control's actions name", () => {
  const button = (doMap: Record<string, unknown>) => ({ id: "b1", type: "button", label: "B", bindings: { do: doMap } });

  it("names a missing page, device and macro, each at its slot", () => {
    const el = button({
      press: [
        { action: "ui.navigate", page: "ghost" },
        { action: "device.command", device: "ghost_amp", command: "power_on" },
        { action: "macro", macro: "ghost_macro" },
      ],
    });
    expect(checked(project({ elements: [el] }))).toEqual([
      { severity: "error", message: 'Navigate to deleted page "ghost"', ...at("b1", " > press") },
      { severity: "error", message: 'Device "ghost_amp" not found', ...at("b1", " > press") },
      { severity: "error", message: 'Macro "ghost_macro" not found', ...at("b1", " > press") },
    ]);
  });

  it("reaches a toggle's off action, a long press's action and a matrix row's own route", () => {
    // The same elements are the AI reference check's in tests/test_ui_page_references.py.
    const cases = JSON.parse(
      readFileSync(resolve(process.cwd(), "../../../tests/fixtures/action_reference_cases.json"), "utf-8"),
    ) as { macros: string[]; elements: El[]; validate: [string, string, string][] };
    const p = project({ elements: cases.elements });
    p.macros = cases.macros.map((id) => ({ id, name: id, steps: [] })) as unknown as ProjectConfig["macros"];
    expect(checked(p)).toEqual(
      cases.validate.map(([id, where, message]) => ({ severity: "error", message, ...at(id, where) })),
    );
  });

  it("says what the platform said about a command in a toggle's off action", () => {
    const off = { action: "device.command", device: "amp", command: "set_level" };
    const el = button({ press: [{ action: "macro", macro: "all_on", off_action: off }] });
    const answers = new Map([[off as Record<string, unknown>, ["Set Level: Level is required."]]]);
    expect(checked(project({ elements: [el] }), answers)).toEqual([
      { severity: "error", message: "Set Level: Level is required.", ...at("b1", " > press > Off Action") },
    ]);
  });

  it("takes the panel's own targets and everything that exists", () => {
    const el = button({
      press: [
        { action: "ui.navigate", page: "$back" },
        { action: "ui.navigate", page: "$dismiss" },
        { action: "ui.navigate", page: "other" },
        { action: "device.command", device: "amp", command: "power_on" },
        { action: "macro", macro: "all_on" },
        { action: "ui.navigate" },
        { action: "macro" },
        { action: "device.command" },
      ],
    });
    expect(checked(project({ elements: [el] }))).toEqual([]);
  });

  it("reads the field each action names and no other", () => {
    // A macro action's page and a navigate's device mean nothing to the runtime.
    const el = button({
      press: [
        { action: "macro", macro: "all_on", page: "ghost", device: "ghost" },
        { action: "ui.navigate", page: "other", macro: "ghost", device: "ghost" },
        { action: "state.set", key: "var.x", page: "ghost", macro: "ghost", device: "ghost" },
      ],
    });
    expect(checked(project({ elements: [el] }))).toEqual([]);
  });

  it("walks the slots in the order the press itself does, whatever order they were written in", () => {
    const el = {
      id: "m1", type: "matrix",
      bindings: {
        do: {
          audio_mute_route: [{ action: "macro", macro: "m_amr" }],
          route: [{ action: "macro", macro: "m_route" }],
          change: [{ action: "macro", macro: "m_change" }],
          press: [{ action: "macro", macro: "m_press" }],
          select: { action: "macro", macro: "m_select" },
          hold: [{ action: "macro", macro: "m_hold" }],
          release: [{ action: "macro", macro: "m_release" }],
          submit: [{ action: "macro", macro: "m_submit" }],
          mute_route: [{ action: "macro", macro: "m_mr" }],
          audio_route: [{ action: "macro", macro: "m_ar" }],
          not_a_slot: [{ action: "macro", macro: "m_never" }],
        },
      },
    };
    const said = checked(project({ elements: [el] }))
      .filter((i) => i.elementId === "m1" && i.severity === "error")
      .map((i) => [i.location, i.message]);
    expect(said).toEqual([
      ["Main > m1 > press", 'Macro "m_press" not found'],
      ["Main > m1 > release", 'Macro "m_release" not found'],
      ["Main > m1 > hold", 'Macro "m_hold" not found'],
      ["Main > m1 > change", 'Macro "m_change" not found'],
      ["Main > m1 > select", 'Macro "m_select" not found'],
      ["Main > m1 > submit", 'Macro "m_submit" not found'],
      ["Main > m1 > route", 'Macro "m_route" not found'],
      ["Main > m1 > audio_route", 'Macro "m_ar" not found'],
      ["Main > m1 > mute_route", 'Macro "m_mr" not found'],
      ["Main > m1 > audio_mute_route", 'Macro "m_amr" not found'],
    ]);
  });

  it("follows a value_map into each option, nested ones too, and says which option", () => {
    const el = {
      id: "sel1", type: "select",
      bindings: {
        do: {
          change: [{
            action: "value_map",
            map: {
              hdmi: { action: "device.command", device: "ghost_amp", command: "input" },
              more: { action: "value_map", map: { deep: { action: "macro", macro: "ghost_macro" } } },
              fine: { action: "macro", macro: "all_on" },
            },
          }],
        },
      },
    };
    expect(checked(project({ elements: [el] }))).toEqual([
      { severity: "error", message: 'Device "ghost_amp" not found', ...at("sel1", ' > change > "hdmi"') },
      { severity: "error", message: 'Macro "ghost_macro" not found', ...at("sel1", ' > change > "more" > "deep"') },
    ]);
  });

  it("does not look inside an option written as a list, or a map written as a list", () => {
    // The runtime runs one action per option, and Validate reads only that
    // shape, as the badge on the binding card does. That such an option runs
    // nothing is the platform's to say, once, among what the pages hold.
    const el = {
      id: "sel1", type: "select",
      bindings: {
        do: {
          change: [
            { action: "value_map", map: { a: [{ action: "macro", macro: "ghost_in_list" }] } },
            { action: "value_map", map: [{ action: "macro", macro: "ghost_in_list_map" }] },
            { action: "value_map", map: "not a map" },
          ],
        },
      },
    };
    expect(checked(project({ elements: [el] }))).toEqual([]);
    const runsNothing =
      "Element 'sel1': do.change[0].map[a]: the option 'a' holds a list of actions, and an option runs one, " +
      "so choosing it runs nothing. Write one action here; to run several, put them in a macro and run that.";
    const held: PageIssue[] = [{ code: "binding", message: runsNothing, page: "main", element: "sel1", layout: null }];
    expect(checked(project({ elements: [el] }), undefined, held)).toEqual([
      { severity: "error", message: runsNothing, ...at("sel1") },
    ]);
  });

  it("places what the platform said about a command after the command's own reference", () => {
    const send = { action: "device.command", device: "ghost_amp", command: "set_level", params: {} };
    const inMap = { action: "device.command", device: "amp", command: "set_input", params: {} };
    const el = {
      id: "f1", type: "fader",
      bindings: { do: { change: [send, { action: "value_map", map: { a: inMap } }] } },
    };
    const answers = new Map<Record<string, unknown>, string[]>([
      [send, ["first refusal", "second refusal"]],
      [inMap, ["refused in the map"]],
    ]);
    expect(checked(project({ elements: [el] }), answers)).toEqual([
      { severity: "error", message: 'Device "ghost_amp" not found', ...at("f1", " > change") },
      { severity: "error", message: "first refusal", ...at("f1", " > change") },
      { severity: "error", message: "second refusal", ...at("f1", " > change") },
      { severity: "error", message: "refused in the map", ...at("f1", ' > change > "a"') },
    ]);
  });

  it("says nothing about an action written where no press runs it", () => {
    // The press reads an Off Action and a Long Press Action from its first
    // action that has one, never from inside another or from a release or an
    // option, and a route reaches the first row with its value. Each of these
    // is written somewhere else, so it never runs and is not asked about.
    const gone = (macro: string) => ({ action: "macro", macro });
    const el = {
      id: "b1", type: "button", label: "B",
      bindings: {
        do: {
          press: [
            {
              ...gone("all_on"), mode: "toggle", toggle_key: "var.t", toggle_value: "on",
              off_action: { ...gone("all_on"), off_action: gone("off_in_off") }, hold_action: gone("all_on"),
            },
            { ...gone("all_on"), hold_action: gone("second_hold") },
          ],
          release: [{ ...gone("all_on"), off_action: gone("off_on_release") }],
          change: [{ action: "value_map", map: { a: { ...gone("all_on"), off_action: gone("off_in_option") } } }],
        },
      },
    };
    const mx = {
      id: "mx", type: "matrix",
      matrix_config: {
        sources: [{ value: 1 }],
        destinations: [{ value: 1, label: "One" }, { value: "1", label: "One again", route: [gone("behind_another")] }],
      },
      bindings: { do: { route: [gone("all_on")] } },
    };
    expect(checked(project({ elements: [el, mx] }))).toEqual([]);
  });

  it("asks the platform's answers of any action, not only a command", () => {
    // Keyed by the object, so whatever was asked about is reported.
    const macroAction = { action: "macro", macro: "all_on" };
    const el = button({ press: [macroAction] });
    const answers = new Map<Record<string, unknown>, string[]>([[macroAction, ["said about a macro"]]]);
    expect(checked(project({ elements: [el] }), answers)).toEqual([
      { severity: "error", message: "said about a macro", ...at("b1", " > press") },
    ]);
  });
});

describe("validateProject: the state a control shows", () => {
  it("names an unknown device in the value and in the appearance", () => {
    const el = {
      id: "l1", type: "label", text: "T",
      bindings: {
        show: {
          value: { source: "state", key: "device.ghost.volume" },
          look: { source: "state", key: "device.gone.power" },
        },
      },
    };
    expect(checked(project({ elements: [el] }))).toEqual([
      { severity: "warning", message: 'State key references unknown device "ghost"', ...at("l1", " > value") },
      { severity: "warning", message: 'State key references unknown device "gone"', ...at("l1", " > appearance") },
    ]);
  });

  it("takes a known device and a key that is not a device's", () => {
    const el = {
      id: "l1", type: "label", text: "T",
      bindings: {
        show: {
          value: { source: "state", key: "var.ghost" },
          look: { source: "state", key: "device.amp.power" },
        },
      },
    };
    expect(checked(project({ elements: [el] }))).toEqual([]);
  });

  it("names an unknown device in a live name, the control's own and its rows'", () => {
    const named = (key: string) => ({ label: "1", value: "1", label_key: key });
    const el = {
      id: "s1", type: "select", label: "Pick", bindings: { show: { label: { source: "state", key: "device.ghost.input.1.name" } } },
      options: [named("device.amp.input.1.name"), named("device.gone.input.1.name")],
    };
    expect(checked(project({ elements: [el] })).filter(({ message }) => message.includes("unknown device"))).toEqual([
      { severity: "warning", message: 'State key references unknown device "ghost"', ...at("s1", " > live name") },
      { severity: "warning", message: 'State key references unknown device "gone"', ...at("s1", " > live name in its options") },
    ]);
  });

  it("names an unknown device in a visibility condition, one, all, any, both or a key beside a group", () => {
    const one = { id: "l1", type: "label", text: "T", bindings: { show: { visible_when: { key: "device.ghost.power", equals: true } } } };
    const all = {
      id: "l2", type: "label", text: "T",
      bindings: { show: { visible_when: { all: [{ key: "device.g1.x" }, { key: "device.amp.x" }, { key: "device.g2.x" }] } } },
    };
    const any = { id: "l3", type: "label", text: "T", bindings: { show: { visible_when: { any: [{ key: "device.g3.x" }] } } } };
    const both = {
      id: "l4", type: "label", text: "T",
      bindings: { show: { visible_when: { all: [{ key: "device.from_all.x" }], any: [{ key: "device.from_any.x" }] } } },
    };
    const beside = {
      id: "l5", type: "label", text: "T",
      bindings: { show: { visible_when: { key: "device.beside.x", any: [{ key: "device.amp.x" }, { key: "device.g5.x" }] } } },
    };
    const said = checked(project({ elements: [one, all, any, both, beside] }));
    const visibility = (id: string, device: string) => ({
      severity: "warning",
      message: `Visibility condition references unknown device "${device}"`,
      ...at(id, " > visible_when"),
    });
    expect(said).toEqual([
      visibility("l1", "ghost"),
      visibility("l2", "g1"),
      visibility("l2", "g2"),
      visibility("l3", "g3"),
      visibility("l4", "from_all"),
      visibility("l4", "from_any"),
      visibility("l5", "beside"),
      visibility("l5", "g5"),
    ]);
  });
});

describe("validateProject: a control that shows a device value", () => {
  const slider = (doMap: Record<string, unknown>, writeBack = false) => ({
    id: "s1", type: "slider",
    bindings: { show: { value: { source: "state", key: "device.amp.level", ...(writeBack ? { write_back: true } : {}) } }, do: doMap },
  });
  const noCommand = {
    severity: "warning",
    message: "This control shows a device value but has no command to change it. Add a command so touching it reaches the device",
    ...at("s1", " > value"),
  };

  it("says it has no command to change it", () => {
    expect(checked(project({ elements: [slider({ change: [{ action: "macro", macro: "all_on" }] })] }))).toEqual([noCommand]);
  });

  it("is satisfied by a command in its own interaction, or one inside a value_map there", () => {
    const direct = slider({ change: [{ action: "device.command", device: "amp", command: "set_level" }] });
    expect(checked(project({ elements: [direct] }))).toEqual([]);
    const mapped = slider({ change: [{ action: "value_map", map: { a: { action: "device.command", device: "amp", command: "x" } } }] });
    expect(checked(project({ elements: [mapped] }))).toEqual([]);
  });

  it("is not satisfied by a command in an interaction the control does not have", () => {
    const elsewhere = slider({ press: [{ action: "device.command", device: "amp", command: "set_level" }] });
    expect(checked(project({ elements: [elsewhere] }))).toEqual([noCommand]);
  });

  it("is asked only when the value can be driven back out, and only of a device's key", () => {
    const gauge = { id: "g1", type: "gauge", bindings: { show: { value: { source: "state", key: "device.amp.level" } } } };
    const onVariable = {
      id: "s2", type: "slider",
      bindings: { show: { value: { source: "state", key: "var.level" } }, do: { change: [{ action: "macro", macro: "all_on" }] } },
    };
    expect(checked(project({ elements: [gauge, onVariable] }))).toEqual([]);
  });

  it("is asked of a Color Picker's color and its brightness bar each on its own", () => {
    const command = [{ action: "device.command", device: "amp", command: "x" }];
    const picker = (doMap: Record<string, unknown>) => ({
      id: "s1", type: "color_picker", show_brightness: true,
      bindings: { show: { value: { source: "state", key: "device.amp.tone" }, brightness: { source: "state", key: "device.amp.level" } }, do: doMap },
    });
    const said = (doMap: Record<string, unknown>) =>
      checked(project({ elements: [picker(doMap)] })).map((i) => [i.message, i.location]);
    expect(said({ change: command, brightness: command })).toEqual([]);
    expect(said({ change: command })).toEqual([
      ["This control's brightness bar shows a device value but has no command to change it. Add the command that dims the light",
        at("s1", " > brightness").location],
    ]);
    expect(said({ brightness: command })).toEqual([
      [noCommand.message, noCommand.location],
      ["Picking a color has no action", at("s1").location],
    ]);
  });

  it("comes before the visibility check and the no-action check", () => {
    const el = {
      id: "s1", type: "slider",
      bindings: { show: { value: { source: "state", key: "device.amp.level" }, visible_when: { key: "device.ghost.on" } } },
    };
    expect(checked(project({ elements: [el] })).map((i) => i.message)).toEqual([
      noCommand.message,
      'Visibility condition references unknown device "ghost"',
      "Interactive element has no action",
    ]);
  });
});

describe("validateProject: an interactive control that does nothing", () => {
  const noAction = (id: string) => ({ severity: "warning", message: "Interactive element has no action", ...at(id) });

  it("is said of every interactive type with no action and no two-way value", () => {
    const types = ["button", "slider", "fader", "select", "text_input", "keypad", "matrix", "list"];
    const elements = types.map((type, i) => ({ id: `e${i}`, type, label: "x", bindings: {} }));
    const said = checked(project({ elements })).filter((i) => i.message === "Interactive element has no action");
    expect(said).toEqual(types.map((_, i) => noAction(`e${i}`)));
  });

  it("is satisfied by any action in any slot, or a value written back", () => {
    const elements = [
      { id: "b1", type: "button", label: "x", bindings: { do: { audio_mute_route: [{ action: "macro", macro: "all_on" }] } } },
      { id: "b2", type: "button", label: "x", bindings: { do: { hold: { action: "macro", macro: "all_on" } } } },
      { id: "s1", type: "select", bindings: { show: { value: { source: "state", key: "var.v", write_back: true } } } },
    ];
    expect(checked(project({ elements }))).toEqual([]);
  });

  it("is not satisfied by an empty slot, an empty object, or an action in a slot nothing runs", () => {
    const elements = [
      { id: "b1", type: "button", label: "x", bindings: { do: { press: [] } } },
      { id: "b2", type: "button", label: "x", bindings: { do: { press: {} } } },
      { id: "b3", type: "button", label: "x", bindings: { do: { not_a_slot: [{ action: "macro", macro: "all_on" }] } } },
    ];
    expect(checked(project({ elements }))).toEqual([noAction("b1"), noAction("b2"), noAction("b3")]);
  });

  it("is satisfied by a matrix whose rows route on their own", () => {
    const el = {
      id: "mx", type: "matrix",
      matrix_config: { sources: [{ value: 1 }], destinations: [{ value: 1, route: [{ action: "macro", macro: "all_on" }] }] },
      bindings: {},
    };
    expect(checked(project({ elements: [el] }))).toEqual([]);
  });

  it("is not asked of a display", () => {
    const elements = [
      { id: "l1", type: "label", text: "x", bindings: {} },
      { id: "g1", type: "gauge", bindings: {} },
    ];
    expect(checked(project({ elements }))).toEqual([]);
  });
});

describe("validateProject: one control's findings, in order", () => {
  it("says the target, the grant, the actions, the state, then the visibility", () => {
    const nav = {
      id: "nav1", type: "page_nav", label: "Go", target_page: "ghost_page",
      grant: { devices: ["ghost_grant"] },
      bindings: {
        do: { press: [{ action: "macro", macro: "ghost_macro" }] },
        show: { look: { source: "state", key: "device.ghost_look.x" }, visible_when: { key: "device.ghost_vis.x" } },
      },
    };
    expect(checked(project({ elements: [nav] })).map((i) => [i.severity, i.message, i.location])).toEqual([
      ["error", 'Target page "ghost_page" does not exist', "Main > nav1"],
      ["error", 'Granted device "ghost_grant" not found, so this control cannot read or control it', "Main > nav1"],
      ["error", 'Macro "ghost_macro" not found', "Main > nav1 > press"],
      ["warning", 'State key references unknown device "ghost_look"', "Main > nav1 > appearance"],
      ["warning", 'Visibility condition references unknown device "ghost_vis"', "Main > nav1 > visible_when"],
    ]);
  });
});

describe("validateProject: a page and its arrangements", () => {
  it("names the page's own grant, then each arrangement's problems, then its controls, then the review", () => {
    const elements = [
      { id: "b1", type: "button", label: "B", bindings: { do: { press: [{ action: "macro", macro: "ghost" }] } } },
      // Nothing to draw: the review speaks for this one.
      { id: "l1", type: "label", bindings: {} },
    ];
    const pages = [{
      id: "main", name: "Main", grant: { devices: ["amp", "ghost_dev"] }, elements,
      layouts: [
        { id: "landscape", orientation: "landscape", primary: true, placements: { ...placed(elements), ghost_el: { x: 0, y: 0, w: 1, h: 1 } }, hidden: ["gone_el"] },
        { id: "portrait", orientation: "portrait", inherits: "landscape", placements: {}, hidden: [] },
        { id: "tall", orientation: "portrait", inherits: "landscape", hidden: ["b1"] },
      ],
    }];
    expect(validateProject(project({ pages }))).toEqual([
      { severity: "error", message: 'Granted device "ghost_dev" not found, so the page shown here cannot read or control it', location: "Main > page", pageId: "main" },
      { severity: "warning", message: 'Arrangement "landscape" positions "ghost_el", which is not an element on this page', location: "Main > landscape", pageId: "main" },
      { severity: "warning", message: 'Arrangement "landscape" hides "gone_el", which is not an element on this page', location: "Main > landscape", pageId: "main" },
      { severity: "error", message: 'Macro "ghost" not found', ...at("b1", " > press") },
      {
        severity: "warning",
        message: "l1 (label) has no text, and no show.value or show.label to supply one, so it draws an empty box. Set text to the string to draw, or a show.value binding.",
        ...at("l1"),
      },
    ]);
  });

  it("checks every page, in the project's order", () => {
    const pages = ["first", "second"].map((id) => ({
      id, name: id.toUpperCase(),
      elements: [{ id: `b_${id}`, type: "button", label: "B", bindings: { do: { press: [{ action: "macro", macro: "ghost" }] } } }],
      layouts: [{ id: "landscape", orientation: "landscape", primary: true, placements: { [`b_${id}`]: { x: 0, y: 0, w: 20, h: 12.5 } }, hidden: [] }],
    }));
    expect(checked(project({ pages })).map((i) => i.location)).toEqual([
      "FIRST > b_first > press",
      "SECOND > b_second > press",
    ]);
  });
});

describe("validateProject: master elements", () => {
  it("runs the control checks with no page, then the master's own review, then the pages the platform says it names that are not there", () => {
    const master = {
      id: "mb", type: "button", label: "M", pages: ["main", "ghost_page", "gone_page"],
      placement: { x: 0, y: 85, w: 20, h: 12.5 },
      bindings: { do: { press: [{ action: "macro", macro: "ghost" }] } },
    };
    const missing = [
      missingPage("Master element 'mb' shows on page 'ghost_page', which does not exist.", { element: "mb" }),
      missingPage("Master element 'mb' shows on page 'gone_page', which does not exist.", { element: "mb" }),
    ];
    expect(checked(project({ masters: [master] }), undefined, [], missing)).toEqual([
      { severity: "error", message: 'Macro "ghost" not found', location: "Master Elements > mb > press", pageId: "", elementId: "mb" },
      { severity: "error", message: "Master element 'mb' shows on page 'ghost_page', which does not exist.", location: "Master Elements > mb" },
      { severity: "error", message: "Master element 'mb' shows on page 'gone_page', which does not exist.", location: "Master Elements > mb" },
    ]);
  });

  it("says what is said of two masters with one id once, under the first", () => {
    const master = { id: "mb", type: "button", label: "M", pages: ["ghost_page"], placement: { x: 0, y: 85, w: 20, h: 12.5 }, bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } } };
    const missing = [missingPage("Master element 'mb' shows on page 'ghost_page', which does not exist.", { element: "mb" })];
    expect(checked(project({ masters: [master, { ...master }] }), undefined, [], missing).map((i) => i.message)).toEqual([
      "Master element 'mb' shows on page 'ghost_page', which does not exist.",
    ]);
  });

  it("takes a master shown on every page", () => {
    const master = {
      id: "mb", type: "button", label: "M", pages: "*",
      placement: { x: 0, y: 85, w: 20, h: 12.5 },
      bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } },
    };
    expect(checked(project({ masters: [master] }))).toEqual([]);
  });

  it("reports the master's review with no page", () => {
    const master = { id: "ml", type: "label", pages: "*", placement: { x: 0, y: 85, w: 20, h: 12.5 }, bindings: {} };
    expect(validateProject(project({ masters: [master] }))).toEqual([
      {
        severity: "warning",
        message: "ml (label) has no text, and no show.value or show.label to supply one, so it draws an empty box. Set text to the string to draw, or a show.value binding.",
        location: "Master Elements > ml",
        elementId: "ml",
      },
    ]);
  });
});

describe("validateProject: the page review sees the master elements", () => {
  it("reports a page control laid over a master, on the page", () => {
    const master = {
      id: "mb", type: "button", label: "M", pages: "*",
      placements: { landscape: { x: 0, y: 0, w: 20, h: 12.5 } },
      bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } },
    };
    const button = { id: "b1", type: "button", label: "B", bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } } };
    const over = validateProject(project({ elements: [button], masters: [master] }))
      .filter((i) => i.pageId === "main" && i.elementId === "b1");
    const alone = validateProject(project({ elements: [button] }))
      .filter((i) => i.pageId === "main" && i.elementId === "b1");
    expect(alone).toEqual([]);
    expect(over).toHaveLength(1);
    expect(over[0]).toMatchObject({ severity: "warning", location: "Main > b1", pageId: "main", elementId: "b1" });
    expect(over[0].message).toContain("mb");
  });
});

describe("validateProject: macro steps", () => {
  it("names a missing device, macro or device group at each step, nested branches included, in order", () => {
    const macros = [{
      id: "startup", name: "Startup",
      steps: [
        { action: "device.command", device: "ghost_dev", command: "on", description: "Projector on" },
        { action: "device.command", device: "ghost_dev2", command: "on" },
        {
          action: "conditional",
          then_steps: [
            { action: "macro", macro: "ghost_macro", description: "Run the rest" },
            { action: "conditional", else_steps: [{ action: "macro", macro: "deep_ghost" }] },
          ],
          else_steps: [{ action: "device.command", device: "else_ghost", command: "off" }],
        },
        { action: "macro", macro: "all_on" },
        { action: "device.command", device: "amp", command: "on" },
        { action: "group.command", group: "ghost_group", command: "on" },
      ],
    }];
    expect(checked(project({ macros }))).toEqual([
      { severity: "error", message: 'Device "ghost_dev" not found', location: 'Macro "Startup" > Projector on' },
      { severity: "error", message: 'Device "ghost_dev2" not found', location: 'Macro "Startup" > device.command' },
      { severity: "error", message: 'Macro "ghost_macro" not found', location: 'Macro "Startup" > Run the rest' },
      { severity: "error", message: 'Macro "deep_ghost" not found', location: 'Macro "Startup" > call macro' },
      { severity: "error", message: 'Device "else_ghost" not found', location: 'Macro "Startup" > device.command' },
      { severity: "error", message: 'Device group "ghost_group" not found', location: 'Macro "Startup" > group.command' },
    ]);
  });

  it("names a device group that is in the project as found", () => {
    const macros = [{ id: "m", name: "M", steps: [{ action: "group.command", group: "rooms", command: "on" }] }];
    expect(checked(project({ macros, groups: [{ id: "rooms", name: "Rooms", device_ids: ["amp"] }] }))).toEqual([]);
  });

  it("reports what the platform said about any step, after its own reference", () => {
    const step = { action: "device.command", device: "ghost_dev", command: "on" };
    const group = { action: "group.command", group: "rooms", command: "on", description: "All rooms" };
    const nested = { action: "macro", macro: "all_on" };
    const macros = [{ id: "m", name: "M", steps: [step, group, { action: "conditional", then_steps: [nested] }] }];
    const answers = new Map<Record<string, unknown>, string[]>([
      [step, ["step refused"]],
      [group, ["group refused"]],
      [nested, ["nested said"]],
    ]);
    const groups = [{ id: "rooms", name: "Rooms", device_ids: [] }];
    expect(checked(project({ macros, groups }), answers)).toEqual([
      { severity: "error", message: 'Device "ghost_dev" not found', location: 'Macro "M" > device.command' },
      { severity: "error", message: "step refused", location: 'Macro "M" > device.command' },
      { severity: "error", message: "group refused", location: 'Macro "M" > All rooms' },
      { severity: "error", message: "nested said", location: 'Macro "M" > macro' },
    ]);
  });

  it("places each page move the platform says goes to no page at its step, nested branches included", () => {
    const macros = [{
      id: "m", name: "M",
      steps: [
        { action: "ui.navigate", page: "ghost_page" },
        { action: "conditional", description: "If on", then_steps: [
          { action: "delay", seconds: 1 },
          { action: "ui.navigate", page: "lost", description: "Go lost" },
        ], else_steps: [{ action: "ui.navigate", page: "gone" }] },
        { action: "macro", macro: "ghost_macro", description: "Run it" },
      ],
    }];
    const missing = [
      missingPage("Macro 'm' navigates to page 'ghost_page', which does not exist.", { macro: "m", step: "steps[0]" }),
      missingPage("Macro 'm' navigates to page 'lost', which does not exist.", { macro: "m", step: "steps[1].then_steps[1]" }),
      missingPage("Macro 'm' navigates to page 'gone', which does not exist.", { macro: "m", step: "steps[1].else_steps[0]" }),
    ];
    expect(checked(project({ macros }), undefined, [], missing)).toEqual([
      { severity: "error", message: "Macro 'm' navigates to page 'ghost_page', which does not exist.", location: 'Macro "M" > ui.navigate' },
      { severity: "error", message: "Macro 'm' navigates to page 'lost', which does not exist.", location: 'Macro "M" > Go lost' },
      { severity: "error", message: "Macro 'm' navigates to page 'gone', which does not exist.", location: 'Macro "M" > ui.navigate' },
      { severity: "error", message: 'Macro "ghost_macro" not found', location: 'Macro "M" > Run it' },
    ]);
  });

  it("judges no step's page itself: that is the platform's", () => {
    const macros = [{ id: "m", name: "M", steps: [{ action: "ui.navigate", page: "ghost_page" }] }];
    expect(checked(project({ macros }))).toEqual([]);
  });

  it("reads only the field the step's action names", () => {
    const macros = [{
      id: "m", name: "M",
      steps: [
        { action: "state.set", key: "var.x", value: 1, device: "ghost_dev", macro: "ghost_macro" },
        { action: "device.command", device: "amp", command: "on", macro: "ghost_macro" },
        { action: "macro", macro: "all_on", device: "ghost_dev" },
        { action: "delay", seconds: 1, device: "ghost_dev" },
      ],
    }];
    expect(checked(project({ macros }))).toEqual([]);
  });

  it("says nothing about a step whose id is empty or missing", () => {
    const macros = [{
      id: "m", name: "M",
      steps: [
        { action: "device.command", device: "", command: "on" },
        { action: "device.command", command: "on" },
        { action: "macro", macro: "" },
        { action: "macro" },
      ],
    }];
    expect(checked(project({ macros }))).toEqual([]);
  });

  it("writes an id that is not text as the text it reads as", () => {
    const macros = [{
      id: "m", name: "M",
      steps: [
        { action: "device.command", device: 5, command: "on" },
        { action: "macro", macro: 7, description: "Seven" },
      ],
    }];
    expect(checked(project({ macros }))).toEqual([
      { severity: "error", message: 'Device "5" not found', location: 'Macro "M" > device.command' },
      { severity: "error", message: 'Macro "7" not found', location: 'Macro "M" > Seven' },
    ]);
  });
});

describe("validateProject: what is left out of a project", () => {
  it("takes a control with no bindings, a page with no arrangements, an arrangement with no hidden list, and no masters", () => {
    const p = {
      project: { id: "p", name: "P" },
      devices: [],
      macros: [],
      ui: {
        settings: {},
        pages: [
          { id: "main", name: "Main", elements: [{ id: "l1", type: "label", text: "x" }] },
          { id: "two", name: "Two", elements: [], layouts: [{ id: "landscape", orientation: "landscape", primary: true, placements: {} }] },
        ],
      },
    } as unknown as ProjectConfig;
    expect(checked(p)).toEqual([]);
  });

  it("checks only a device's key in a visibility condition", () => {
    const el = { id: "l1", type: "label", text: "T", bindings: { show: { visible_when: { all: [{ key: "var.ghost" }, { value: 1 }] } } } };
    expect(checked(project({ elements: [el] }))).toEqual([]);
  });
});

describe("validateProject: the idle page, and the order of the whole list", () => {
  it("names an idle page the platform says is not in the project, last", () => {
    const button = { id: "b1", type: "button", label: "B", bindings: { do: { press: [{ action: "macro", macro: "ghost" }] } } };
    const master = { id: "mb", type: "button", label: "M", pages: ["ghost_page"], placement: { x: 0, y: 85, w: 20, h: 12.5 }, bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } } };
    const macros = [{ id: "m", name: "M", steps: [{ action: "macro", macro: "ghost" }] }];
    const idle = missingPage("The idle page 'ghost_idle' does not exist, so an idle panel returns to 'main' instead.");
    const missing = [idle, missingPage("Master element 'mb' shows on page 'ghost_page', which does not exist.", { element: "mb" })];
    expect(checked(project({ elements: [button], masters: [master], macros, idle: "ghost_idle" }), undefined, [], missing).map((i) => i.location)).toEqual([
      "Main > b1 > press",
      "Master Elements > mb",
      'Macro "M" > call macro',
      "Settings > Idle Page",
    ]);
    expect(checked(project({ idle: "ghost_idle" }), undefined, [], [idle])).toEqual([
      { severity: "error", message: "The idle page 'ghost_idle' does not exist, so an idle panel returns to 'main' instead.", location: "Settings > Idle Page" },
    ]);
  });

  it("judges no idle page or master's pages itself: those are the platform's", () => {
    const master = { id: "mb", type: "button", label: "M", pages: ["ghost_page"], placement: { x: 0, y: 85, w: 20, h: 12.5 }, bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } } };
    expect(checked(project({ masters: [master], idle: "ghost_idle" }))).toEqual([]);
  });
});

describe("validateProject: a condition's value that names a key", () => {
  const variables = [{ id: "wanted", type: "string" }];
  const cond = (value: unknown, key = "device.amp.power") => ({ key, operator: "eq", value });

  it("names a variable the project does not define and a device it does not have, in a visibility condition", () => {
    const shown = (id: string, visible_when: unknown) => ({ id, type: "label", text: "T", bindings: { show: { visible_when } } });
    const elements = [
      shown("l1", cond("$var.ghost")),
      shown("l2", { all: [cond("$device.gone.power"), cond("$var.wanted")] }),
      shown("l3", { any: [cond("$device.amp.power"), cond("$system.time"), cond("on")] }),
    ];
    expect(checked(project({ elements, variables }))).toEqual([
      {
        severity: "warning", message: 'Visibility condition compares with unknown variable "ghost"',
        location: "Main > l1 > visible_when", pageId: "main", elementId: "l1",
      },
      {
        severity: "warning", message: 'Visibility condition compares with unknown device "gone"',
        location: "Main > l2 > visible_when", pageId: "main", elementId: "l2",
      },
    ]);
  });

  it("names one at a step's Skip If, a Conditional and a Wait Until, nested branches included", () => {
    const macros = [{
      id: "m", name: "M",
      steps: [
        { action: "delay", seconds: 1, description: "Settle", skip_if: cond("$var.ghost") },
        {
          action: "conditional", condition: cond("$var.wanted"),
          then_steps: [{ action: "wait_until", condition: cond("$device.gone.input"), timeout: 5 }],
        },
        { action: "conditional", condition: cond("$var.missing") },
      ],
    }];
    expect(checked(project({ macros, variables }))).toEqual([
      { severity: "warning", message: 'Condition compares with unknown variable "ghost"', location: 'Macro "M" > Settle' },
      { severity: "warning", message: 'Condition compares with unknown device "gone"', location: 'Macro "M" > wait_until' },
      { severity: "warning", message: 'Condition compares with unknown variable "missing"', location: 'Macro "M" > conditional' },
    ]);
  });

  it("names one in a trigger's guard and in a state change trigger's own value", () => {
    const macros = [{
      id: "m", name: "M", steps: [],
      triggers: [
        { id: "t1", type: "event", event_pattern: "go", conditions: [cond("$var.ghost"), cond("$var.wanted")] },
        { id: "t2", type: "state_change", state_key: "var.level", state_operator: "gte", state_value: "$var.limit" },
      ],
    }];
    expect(checked(project({ macros, variables }))).toEqual([
      { severity: "warning", message: 'Condition compares with unknown variable "ghost"', location: 'Macro "M" > Trigger "t1"' },
      { severity: "warning", message: 'Condition compares with unknown variable "limit"', location: 'Macro "M" > Trigger "t2"' },
    ]);
  });

  it("says nothing of a value written as itself, or of a key it cannot know", () => {
    const macros = [{
      id: "m", name: "M",
      steps: [{ action: "conditional", condition: cond("$trigger.new_value") }],
      triggers: [{ id: "t", type: "event", event_pattern: "go", conditions: [cond("on"), cond("$plugin.x.y")] }],
    }];
    expect(checked(project({ macros, variables }))).toEqual([]);
  });
});

describe("validateProject: what the platform says the pages hold", () => {
  const issue = (code: string, message: string, at: Partial<PageIssue>): PageIssue =>
    ({ code, message, page: null, element: null, layout: null, ...at });
  const button = { id: "b1", type: "button", label: "B", bindings: { do: { press: [{ action: "macro", macro: "ghost" }] } } };

  it("is each page's first, under its control, its arrangement or the page; a master's comes before the masters' own", () => {
    const master = { id: "mb", type: "button", label: "M", pages: ["ghost_page"], placement: { x: 0, y: 85, w: 20, h: 12.5 }, bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } } };
    const held = [
      issue("page_id_names_no_page", "UI page '$x': ...", { page: "other" }),
      issue("element_id_taken", "Element 'mb' already exists on page 'main'", { element: "mb" }),
      issue("inherits_missing", "Layout 'portrait': inherits 'ghost' ...", { page: "main", layout: "portrait" }),
      issue("parent_missing", "Element 'b1': container 'ghost' is not an element on page 'main'", { page: "main", element: "b1" }),
    ];
    expect(checked(project({ elements: [button], masters: [master] }), undefined, held)).toEqual([
      { severity: "error", message: "Layout 'portrait': inherits 'ghost' ...", location: "Main > portrait", pageId: "main" },
      { severity: "error", message: "Element 'b1': container 'ghost' is not an element on page 'main'", ...at("b1") },
      { severity: "error", message: 'Macro "ghost" not found', ...at("b1", " > press") },
      { severity: "error", message: "UI page '$x': ...", location: "Other > page", pageId: "other" },
      { severity: "error", message: "Element 'mb' already exists on page 'main'", location: "Master Elements > mb", elementId: "mb" },
    ]);
  });

  it("says what two pages with one id hold once, under the first", () => {
    const pages = [
      { id: "twin", name: "One", elements: [], layouts: [] },
      { id: "twin", name: "Two", elements: [], layouts: [] },
    ];
    const held = [issue("page_id_taken", "UI page 'twin' already exists", { page: "twin" })];
    expect(checked(project({ pages }), undefined, held)).toEqual([
      { severity: "error", message: "UI page 'twin' already exists", location: "One > page", pageId: "twin" },
    ]);
  });

  it("claims nothing of its own when the platform was not asked", () => {
    const pages = [{
      id: "main", name: "Main",
      elements: [
        { id: "kid", type: "label", text: "T", parent: "ghost", bindings: { show: { visible_when: { key: "var.mode", operator: "constructor" } } } },
      ],
      layouts: [{ id: "landscape", primary: true, placements: { kid: { x: 0, y: 0, w: 20, h: 12.5 } } }, { id: "portrait", orientation: "portrait", inherits: "ghost" }],
    }];
    expect(checked(project({ pages }))).toEqual([]);
  });
});

describe("validateProject: sub-pages and the containers that show them", () => {
  const SHOW_IT = "Show it in a Sub-page Container with a Show Sub-page action";
  const sub = { id: "media_sub", name: "Media", page_type: "subpage", elements: [], layouts: [] };
  const withSub = (elements: El[], masters: El[] = []) => project({
    masters,
    pages: [
      {
        id: "main", name: "Main", elements,
        layouts: [{ id: "landscape", orientation: "landscape", primary: true, placements: placed(elements), hidden: [] }],
      },
      sub,
    ],
  });
  const box = (id: string, default_page?: string) => ({ id, type: "subpage_container", default_page, bindings: {} });
  const button = (press: unknown[]) => ({ id: "b1", type: "button", label: "B", bindings: { do: { press } } });
  const show = (container: string, page: string) => ({ action: "ui.subpage", container, page });

  it("says a page nav or a page move aimed at a sub-page cannot land there, and what to do instead", () => {
    const nav = { id: "nav1", type: "page_nav", label: "Go", target_page: "media_sub", bindings: {} };
    const b = button([{ action: "ui.navigate", page: "media_sub" }]);
    expect(checked(withSub([nav, b]))).toEqual([
      { severity: "error", message: `Target page "media_sub" is a sub-page. ${SHOW_IT}`, ...at("nav1") },
      { severity: "error", message: `Navigate to "media_sub", which is a sub-page. ${SHOW_IT}`, ...at("b1", " > press") },
    ]);
  });

  it("names a switch's container that is not one, then a page that is no sub-page", () => {
    const b = button([
      show("source_box", "media_sub"),
      show("status_box", "media_sub"),
      show("ghost_box", "media_sub"),
      show("b1", "media_sub"),
      show("source_box", "ghost"),
      show("source_box", "main"),
    ]);
    const masters = [{ ...box("status_box"), pages: "*" }];
    expect(checked(withSub([box("source_box", "media_sub"), b], masters))).toEqual([
      { severity: "error", message: 'Sub-page Container "ghost_box" not found', ...at("b1", " > press") },
      { severity: "error", message: 'Sub-page Container "b1" not found', ...at("b1", " > press") },
      { severity: "error", message: 'Sub-page "ghost" not found', ...at("b1", " > press") },
      { severity: "error", message: 'Show Sub-page names "main", which is not a sub-page', ...at("b1", " > press") },
    ]);
  });

  it("names a container's default that is not a sub-page, or is not there, on a page and among the masters", () => {
    const elements = [box("a_box", "media_sub"), box("b_box", "main"), box("c_box", "ghost"), box("d_box", ""), box("e_box")];
    const masters = [{ ...box("m_box", "ghost"), pages: "*" }];
    expect(checked(withSub(elements, masters))).toEqual([
      { severity: "error", message: 'Default sub-page "main" is not a sub-page', ...at("b_box") },
      { severity: "error", message: 'Default sub-page "ghost" does not exist', ...at("c_box") },
      { severity: "error", message: 'Default sub-page "ghost" does not exist', location: "Master Elements > m_box", pageId: "", elementId: "m_box" },
    ]);
  });

  it("asks a default only of a Sub-page Container", () => {
    const b = {
      id: "b1", type: "button", label: "B", default_page: "ghost",
      bindings: { do: { press: [{ action: "macro", macro: "all_on" }] } },
    };
    expect(checked(withSub([b]))).toEqual([]);
  });

  it("judges no step's sub-page switch itself, and places what the platform says of one at its step", () => {
    const macros = [{
      id: "m", name: "M",
      steps: [show("ghost_box", "ghost"), { ...show("ghost_box", "ghost"), description: "Show media" }],
    }];
    expect(checked(project({ macros }))).toEqual([]);
    const missing = [
      missingPage("the platform's sentence about the container", { macro: "m", step: "steps[0]" }),
      missingPage("the platform's sentence about the sub-page", { macro: "m", step: "steps[1]" }),
    ];
    expect(checked(project({ macros }), undefined, [], missing)).toEqual([
      { severity: "error", message: "the platform's sentence about the container", location: 'Macro "M" > ui.subpage' },
      { severity: "error", message: "the platform's sentence about the sub-page", location: 'Macro "M" > Show media' },
    ]);
  });

  // The panel draws no sub-page inside itself, so a container that sits on the
  // sub-page it is told to show, or on one that sub-page shows in turn, shows
  // nothing there.
  describe("a sub-page shown inside itself", () => {
    const subPage = (id: string, elements: El[]) => ({
      id, name: id.toUpperCase(), page_type: "subpage", elements,
      layouts: [{ id: "landscape", orientation: "landscape", primary: true, placements: placed(elements), hidden: [] }],
    });
    const again = {
      id: "again", type: "button", label: "Again",
      bindings: { do: { press: [
        { action: "state.set", key: "var.x", value: 1, mode: "toggle", off_action: show("back_a", "a") },
      ] } },
    };
    const fromMain = { id: "b1", type: "button", label: "B", bindings: { do: { press: [show("top", "b"), show("self_box", "a")] } } };
    const nested = (macros: Record<string, unknown>[] = []) => {
      const onMain = [box("top", "a"), fromMain];
      return project({
        macros,
        pages: [
          {
            id: "main", name: "Main", elements: onMain,
            layouts: [{ id: "landscape", orientation: "landscape", primary: true, placements: placed(onMain), hidden: [] }],
          },
          subPage("a", [box("self_box", "a"), box("to_b", "b")]),
          subPage("b", [box("back_a", "a"), again]),
        ],
      });
    };
    const on = (page: string, id: string, where = "") => ({
      location: `${page.toUpperCase()} > ${id}${where}`, pageId: page, elementId: id,
    });
    const NOT_DRAWN = "A sub-page is not drawn inside itself";

    it("names a container that opens with the sub-page it is on, or one drawn around it", () => {
      expect(checked(nested()).filter((i) => i.message.startsWith("Default"))).toEqual([
        {
          severity: "error",
          message: `Default sub-page "a" is the sub-page this container is on. ${NOT_DRAWN}, so the container opens empty`,
          ...on("a", "self_box"),
        },
        {
          severity: "error",
          message:
            'Default sub-page "b" can be drawn around this container: "b" can show "a" in "back_a", ' +
            `and this container is on "a". ${NOT_DRAWN}, so the container opens empty there`,
          ...on("a", "to_b"),
        },
        {
          severity: "error",
          message:
            'Default sub-page "a" can be drawn around this container: "a" can show "b" in "to_b", ' +
            `and this container is on "b". ${NOT_DRAWN}, so the container opens empty there`,
          ...on("b", "back_a"),
        },
      ]);
    });

    it("names a Show Sub-page whose container is drawn inside the sub-page, wherever the control is", () => {
      expect(checked(nested()).filter((i) => i.message.startsWith("Show"))).toEqual([
        {
          severity: "error",
          message: `Show Sub-page shows "a" in "self_box", which is on "a". ${NOT_DRAWN}, so the switch does nothing`,
          ...at("b1", " > press"),
        },
        {
          severity: "error",
          message:
            'Show Sub-page shows "a" in "back_a", which can be drawn inside "a": "a" can show "b" in "to_b", ' +
            `and "back_a" is on "b". ${NOT_DRAWN}, so the switch does nothing there`,
          ...on("b", "again", " > press > Off Action"),
        },
      ]);
    });

    it("says nothing else of that project, and nothing of a container on a regular page", () => {
      expect(checked(nested())).toHaveLength(5);
      expect(checked(withSub([box("source_box", "media_sub"), button([show("source_box", "media_sub")])]))).toEqual([]);
    });

    it("leaves a macro's step to the platform, which says it at the step", () => {
      const macros = [{ id: "m", name: "M", steps: [show("self_box", "a")] }];
      expect(checked(nested(macros)).filter((i) => i.location.startsWith("Macro"))).toEqual([]);
    });
  });

  it("measures a sub-page's controls in the container that shows it, a dialog's in the dialog", () => {
    const runs = { do: { press: [{ action: "macro", macro: "all_on" }] } };
    const play = { id: "play", type: "button", label: "Play", bindings: runs };
    const ok = { id: "ok", type: "button", label: "OK", bindings: runs };
    const cam = box("cam_box", "media_sub");
    const one = (el: El, placement: object) => [{
      id: "landscape", orientation: "landscape", primary: true, hidden: [], placements: { [el.id as string]: placement },
    }];
    const p = project({
      pages: [
        { id: "main", name: "Main", elements: [cam], layouts: one(cam, { x: 0, y: 0, w: 50, h: 50 }) },
        { id: "media_sub", name: "Media", page_type: "subpage", elements: [play], layouts: one(play, { x: 0, y: 0, w: 10, h: 10 }) },
        {
          id: "confirm", name: "Confirm", page_type: "overlay", overlay: { width: 50, height: 50 },
          elements: [ok], layouts: one(ok, { x: 0, y: 0, w: 10, h: 10 }),
        },
        // The same button on a page that fills the screen is large enough.
        { id: "plain", name: "Plain", elements: [{ ...ok, id: "ok_plain" }], layouts: one({ id: "ok_plain" }, { x: 0, y: 0, w: 10, h: 10 }) },
      ],
    });
    expect(validateProject(p).map((i) => [i.location, i.message])).toEqual([
      [
        "Media > play",
        "play (button) is about 64x40px, roughly 10.9x6.8mm on a 10-inch panel -- under the 9mm comfortable " +
          "touch minimum on height (53px). Measured at 640x400px, as Sub-page Container 'cam_box' draws this " +
          "sub-page (the smallest box that shows it).",
      ],
      [
        "Confirm > ok",
        "ok (button) is about 64x40px, roughly 10.9x6.8mm on a 10-inch panel -- under the 9mm comfortable " +
          "touch minimum on height (53px). Measured at 640x400px, the box this dialog draws in.",
      ],
    ]);
  });
});
