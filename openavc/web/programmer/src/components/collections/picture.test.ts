import { describe, it, expect } from "vitest";
import type { UIPage } from "../../api/types";
import { projectOf } from "../../test/collectionFixtures";
import { el, page } from "../../test/uiBuilderHarness";
import { pictureOf, pictureScale } from "./picture";

// What the picture of a collection is made of. It is drawn by a real panel, so
// nothing that could act or that is this project's own may be in it.

const SCREEN = { name: "Wide", width: 1000, height: 500 };
const source = projectOf({ lobby: ["go"] }, {
  devices: [{ id: "mixer" }], macros: [{ id: "start" }],
  ui: { pages: [], settings: { theme: "paper", idle_page: "lobby" } },
} as never);
const drawn = (held: UIPage, spans = {}, images = {}, themes = {}) => pictureOf({ pages: [held], images, themes, state: { "device.mixer.out.1.input": 2 } }, spans, source, SCREEN)!;
const CONTROLS = page("controls", [el("go", "button", { bindings: { do: { press: [{ action: "macro", macro: "start" }] } } } as never)], {});

describe("the picture of a collection", () => {
  it("holds how it looks and nothing that acts, with none of this project's devices", () => {
    const { project, pageId } = drawn(CONTROLS);
    expect(pageId).toBe("controls");
    expect(project.ui.pages.map((p) => p.elements.map((e) => [e.id, e.bindings]))).toEqual([[["go", {}]]]);
    expect(project.ui.settings).toMatchObject({ theme: "paper", idle_page: "controls" });
    expect([project.devices, project.macros, project.scripts, project.plugins]).toEqual([[], [], [], {}]);
  });

  it("says what is written on a control and its rows, not whose name they will have", () => {
    const show = { label: { source: "state", key: "device.mixer.out.1.input" } };
    const pick = el("pick", "select", { bindings: { show }, options: [{ label: "A", value: "1", label_key: "device.mixer.out.1.input" }] } as never);
    const [drawnPick] = drawn(page("controls", [pick], {})).project.ui.pages[0].elements;
    expect([drawnPick.label, drawnPick.bindings, drawnPick.options]).toEqual(["pick", {}, [{ label: "A", value: "1" }]]);
  });

  it.each([
    ["its own words", { text: "Amp" }, { format: "{value} A" }, "Amp"],
    ["its sentence without the number", {}, { format: "Lamp: {value} h" }, "Lamp: -- h"],
    ["no more than that there is no number", {}, {}, "--"],
    ["the word for when it is not so", {}, { condition: { equals: true }, text_true: "Live", text_false: "Off air" }, "Off air"],
  ])("has a label that shows a reading say %s", (_what, own, reading, said) => {
    const label = el("amps", "label", { ...own, bindings: { show: { value: { key: "device.amp.amps", ...reading } } } } as never);
    expect(drawn(page("controls", [label], {})).project.ui.pages[0].elements[0]).toMatchObject({ text: said, bindings: {} });
  });

  it("looks as it does in use where that is known, and says a label's reading only then", () => {
    const known = { key: "device.mixer.out.1.input", condition: { equals: 2 } };
    const names = { items: { key_pattern: "device.mixer.out.*.input" }, value: { key: "device.mixer.level" } };
    const held = page("controls", [
      el("two", "button", { bindings: { show: { look: known }, do: { press: [{ action: "macro", macro: "start" }] } } } as never),
      el("mute", "button", { bindings: { show: { look: { key: "device.mixer.mute" } } } } as never),
      el("outs", "list", { bindings: { show: names } } as never),
      el("in", "label", { bindings: { show: { value: { key: "device.mixer.out.1.input", format: "Input {value}" } } } } as never),
    ], {});
    const { project, demoState } = drawn(held);
    expect(demoState).toEqual({ "device.mixer.out.1.input": 2 });
    expect(project.ui.pages[0].elements.map((e) => e.bindings)).toEqual([
      { show: { look: known } }, {}, { show: { items: names.items } }, { show: { value: { key: "device.mixer.out.1.input", format: "Input {value}" } } },
    ]);
    expect(project.ui.pages[0].elements[3].text).toBeUndefined();
  });

  it("holds no address of a web page, which would be opened just to look at it", () => {
    const web = page("controls", [el("site", "web", { url: "http://192.0.2.1/off" } as never)], {});
    expect(drawn(web).project.ui.pages[0].elements[0].url).toBeUndefined();
  });

  it("is cut to loose controls, with room round them, and shows a page whole", () => {
    expect(drawn(CONTROLS, { landscape: { x: 10, y: 0, w: 30, h: 100 } }).box).toEqual({ x: 9, y: 0, w: 32, h: 100 });
    expect(drawn(CONTROLS).box).toEqual({ x: 0, y: 0, w: 100, h: 100 });
  });

  it("is the way round it was made for", () => {
    const upright = { ...CONTROLS, layouts: [{ id: "p", orientation: "portrait", primary: true, placements: {} }] } as unknown as UIPage;
    expect(drawn(upright, { portrait: { x: 0, y: 0, w: 50, h: 50 } }).screen).toMatchObject({ width: 500, height: 1000 });
  });

  it("draws a dialog at the size it covers", () => {
    const dialog = { ...CONTROLS, page_type: "overlay", overlay: { width: 50, height: 40 } } as unknown as UIPage;
    expect(drawn(dialog).screen).toMatchObject({ width: 500, height: 200 });
  });

  it("gives each image as the type its name says", () => {
    expect(drawn(CONTROLS, {}, { "a.svg": "AA", "b.JPG": "BB", "c.png": "CC" }).images).toEqual({
      "a.svg": "data:image/svg+xml;base64,AA", "b.JPG": "data:image/jpeg;base64,BB", "c.png": "data:image/png;base64,CC",
    });
  });

  it("is drawn in the theme its page brings, whatever theme here has the same id", () => {
    const own = { id: "paper", name: "Acme look", variables: { accent: "#00aa88" } };
    const picture = drawn({ ...CONTROLS, theme_id: "paper" }, {}, {}, { paper: own });
    expect(picture.project.ui.pages[0].theme_id).toBe("collection:paper");
    expect(picture.themes).toEqual({ "collection:paper": { ...own, id: "collection:paper" } });
  });

  it("names a theme that every system has as it is", () => {
    const picture = drawn({ ...CONTROLS, theme_id: "light-modern" });
    expect([picture.project.ui.pages[0].theme_id, picture.themes]).toEqual(["light-modern", {}]);
  });

  it("is nothing for a macro or a script alone", () => {
    expect(pictureOf({ pages: [], images: {}, themes: {}, state: {} }, {}, source, SCREEN)).toBeNull();
  });

  it("fits the room there is and is never larger than life", () => {
    const whole = drawn(CONTROLS);
    expect(pictureScale(whole, 200, 400)).toBeCloseTo(0.2);
    expect(pictureScale(whole, 900, 100)).toBeCloseTo(0.2);
    expect(pictureScale(drawn(CONTROLS, { landscape: { x: 10, y: 10, w: 8, h: 8 } }), 900, 900)).toBe(1);
  });
});
