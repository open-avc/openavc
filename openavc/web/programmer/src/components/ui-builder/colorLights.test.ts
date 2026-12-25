/** Connecting a Color Picker to a light: what choosing one writes, and that nothing else is touched. */
import { describe, expect, it } from "vitest";
import type { ColorLight } from "../../api/colorLights";
import type { UIElement } from "../../api/types";
import { answer, connect, connectedLight, holdsDimmer, runsDimmer, sendsAColor, stillNeeded, turnBrightness } from "./colorLights";

const command = (name: string, params: Record<string, unknown>) =>
  ({ action: "device.command", device: "bridge", command: name, params });

function lamp(id: number, more: Partial<ColorLight> = {}): ColorLight {
  return {
    id: `bridge.light.${id}`, device_id: "bridge", device_name: "Bridge", label: `Lamp ${id}`, kind: "Lamp",
    action: command("set_color", { light: id, color: "$value" }), command_label: "Set Color",
    reading: { key: `device.bridge.light.${id}.color`, label: "Color" }, needs: [],
    dimmer: {
      action: command("set_level", { light: id, level: "$value" }), command_label: "Set Level",
      reading: { key: `device.bridge.light.${id}.level`, label: "Level" }, min: 1, max: 254, needs: [],
    },
    ...more,
  };
}

const start = { param: "start", label: "First Channel", def: { type: "integer" } };
const lights = [lamp(1), lamp(2, { dimmer: null }), lamp(3, { reading: null, needs: [start] })];
/** A lighting desk: its color and its dimmer both say which channel they are for. */
const desk = lamp(4, {
  needs: [{ param: "channel", label: "Channel", def: { type: "integer" } }], reading: null,
  action: command("set_chan_color", { color: "$value" }),
  dimmer: {
    action: command("set_chan_level", { level: "$value" }), command_label: "Set Level", reading: null, min: 0, max: 100, needs: ["channel"],
  },
});
const picker = (more: Partial<UIElement> = {}) => ({ id: "wall", type: "color_picker", ...more }) as UIElement;
const after = (element: UIElement, patch: Partial<UIElement>) => ({ ...element, ...patch }) as UIElement;

describe("choosing a light", () => {
  it("connects its color, its dimmer, and the readings of both", () => {
    const now = after(picker(), connect(picker(), undefined, lights[0]));
    expect(now).toMatchObject({ show_brightness: true, min: 1, max: 254 });
    expect(now.bindings).toEqual({
      show: {
        value: { source: "state", key: "device.bridge.light.1.color" },
        brightness: { source: "state", key: "device.bridge.light.1.level" },
      },
      do: { change: [lights[0].action], brightness: [lights[0].dimmer!.action] },
    });
    expect(connectedLight(now, lights)).toBe(lights[0]);
    expect(runsDimmer(now)).toBe(true);
  });

  it("leaves the bar as it was for a light with no dimmer", () => {
    const now = after(picker(), connect(picker(), undefined, lights[1]));
    expect(now.show_brightness).toBeUndefined();
    expect(holdsDimmer(now)).toBe(false);
    expect(now.bindings?.do).toEqual({ change: [lights[1].action] });
  });

  it("takes the old light's connection with it, and keeps what was added beside it", () => {
    const macro = { action: "macro", macro: "lights_on" };
    const visible = { key: "var.on", operator: "truthy" };
    const first = after(picker(), connect(picker(), undefined, lights[0]));
    const bindings = first.bindings as { show: object; do: { change: object[] } };
    const added = after(first, {
      bindings: { show: { ...bindings.show, visible_when: visible }, do: { ...bindings.do, change: [macro, ...bindings.do.change] } },
    } as Partial<UIElement>);
    const now = after(added, connect(added, lights[0], lights[1]));
    expect(now.bindings).toEqual({
      show: { value: { source: "state", key: "device.bridge.light.2.color" }, visible_when: visible },
      do: { change: [macro, lights[1].action] },
    });
    expect([now.min, now.max]).toEqual([undefined, undefined]);
  });

  it("replaces a light connected by hand, and not what else a pick runs", () => {
    const fixed = command("wake", { light: 7 });
    const byHand = picker({ bindings: { do: { change: [
      command("set_red", { light: 7, level: "$red" }), command("set_green", { light: 7, level: "$green" }), fixed,
    ], brightness: [command("fade_to", { light: 7, level: "$value" })] } } });
    const now = after(byHand, connect(byHand, undefined, lights[0]));
    expect(now.bindings?.do).toEqual({ change: [fixed, lights[0].action], brightness: [lights[0].dimmer!.action] });
  });

  it("disconnects", () => {
    const first = after(picker(), connect(picker(), undefined, lights[0]));
    const now = after(first, connect(first, lights[0], undefined));
    expect(now.bindings).toEqual({});
    expect(sendsAColor(now)).toBe(false);
  });
});

describe("reading the light back from the bindings", () => {
  it("knows a light's id written as text", () => {
    const element = picker({ bindings: { do: { change: [command("set_color", { light: "2", color: "$value" })] } } });
    expect(connectedLight(element, lights)).toBe(lights[1]);
  });

  it("is none for another command, or a light not in the list", () => {
    const sends = (action: object) => picker({ bindings: { do: { change: [action] } } } as Partial<UIElement>);
    expect(connectedLight(sends(command("set_tone", { light: 1, color: "$value" })), lights)).toBeUndefined();
    expect(connectedLight(sends(command("set_color", { light: 9, color: "$value" })), lights)).toBeUndefined();
    expect(sendsAColor(sends(command("set_tone", {})))).toBe(true);
  });

  it("says what is still to fill in, until it is", () => {
    const now = after(picker(), connect(picker(), undefined, lights[2]));
    expect(stillNeeded(now, lights[2])).toEqual(["First Channel"]);
    const filled = picker({ bindings: { do: { change: [command("set_color", { light: 3, color: "$value", start: 0 })] } } });
    expect(stillNeeded(filled, lights[2])).toEqual([]);
  });
});

describe("what only the author knows", () => {
  const chosen = after(picker(), connect(picker(), undefined, desk));
  const on = (channel: string) => after(chosen, answer(chosen, desk, "channel", channel));

  it("is typed once, for the color and the dimmer", () => {
    expect(stillNeeded(chosen, desk)).toEqual(["Channel"]);
    expect(on("5").bindings).toEqual({ do: {
      change: [command("set_chan_color", { color: "$value", channel: "5" })],
      brightness: [command("set_chan_level", { level: "$value", channel: "5" })],
    } });
    expect(stillNeeded(on("5"), desk)).toEqual([]);
    expect(connectedLight(on("5"), [desk])).toBe(desk);
  });

  it("goes to a dimmer connected afterwards", () => {
    const off = after(on("5"), turnBrightness(false, on("5"), desk));
    expect(after(off, turnBrightness(true, off, desk)).bindings).toEqual(on("5").bindings);
  });

  it("stays off a dimmer that does not take it, and off anything else a pick runs", () => {
    const own = [command("log", { text: "picked" }), desk.action];
    const plain = lamp(4, { ...desk, dimmer: { ...desk.dimmer!, needs: [] } });
    const element = picker({ bindings: { do: { change: own, brightness: [desk.dimmer!.action] } } } as Partial<UIElement>);
    expect(answer(element, plain, "channel", "7").bindings).toEqual({ do: {
      change: [own[0], command("set_chan_color", { color: "$value", channel: "7" })], brightness: [desk.dimmer!.action],
    } });
  });
});

describe("the Brightness tick", () => {
  const colorOnly = picker({ bindings: { do: { change: [lights[0].action] } } });

  it("connects the light's dimmer when it is ticked, and lets go of it when it is not", () => {
    const on = after(colorOnly, turnBrightness(true, colorOnly, lights[0]));
    expect(runsDimmer(on)).toBe(true);
    expect([on.min, on.max]).toEqual([1, 254]);
    const off = after(on, turnBrightness(false, on, lights[0]));
    expect(off).toMatchObject({ show_brightness: false, bindings: colorOnly.bindings });
    expect([off.min, off.max]).toEqual([undefined, undefined]);
  });

  it("darkens the color for a light with no dimmer, or none the list has", () => {
    for (const light of [lights[1], undefined]) {
      const on = after(colorOnly, turnBrightness(true, colorOnly, light));
      expect(on.show_brightness).toBe(true);
      expect(runsDimmer(on)).toBe(false);
    }
  });

  it("keeps a dimmer somebody connected by hand", () => {
    const own = picker({ min: 0, max: 80, bindings: { do: { brightness: [command("fade_to", { level: "$value" })] } } });
    const on = after(own, turnBrightness(true, own, lights[0]));
    expect(on).toEqual({ ...own, show_brightness: true });
  });
});
