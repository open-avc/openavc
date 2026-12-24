import { useState } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { ProjectConfig, UIElement } from "../../../api/types";
import { BasicProperties } from "./BasicProperties";
import { StyleProperties } from "./StyleProperties";

// A number field in the Properties panel, emptied: the setting is removed, the
// box stays empty for the next number, and the value the panel then uses shows
// greyed in the box.

const project = { devices: [], macros: [], ui: { pages: [] } } as unknown as ProjectConfig;

let element: UIElement;

function Editor({ first, section }: { first: Record<string, unknown>; section: "basic" | "style" }) {
  const [current, setCurrent] = useState({ id: "el", ...first } as unknown as UIElement);
  element = current;
  const onChange = (patch: Partial<UIElement>) => setCurrent((prev) => ({ ...prev, ...patch }));
  return section === "basic"
    ? <BasicProperties element={current} project={project} pages={[]} onChange={onChange} />
    : <StyleProperties element={current} onChange={onChange} />;
}

const NUMBER_BOX = 'input[type="number"]';

/** The number box in the `nth` row captioned `label`: beside its caption in
 *  the Basic section, under it in the Style one. */
function box(label: string, nth = 0): HTMLInputElement {
  const rows = screen.getAllByText(label, { selector: "label" })
    .map(({ parentElement: row }) =>
      row!.querySelector<HTMLInputElement>(NUMBER_BOX) ?? row!.nextElementSibling?.querySelector<HTMLInputElement>(NUMBER_BOX))
    .filter((input) => !!input);
  return rows[nth]!;
}

const enter = (input: HTMLInputElement, value: string) => fireEvent.change(input, { target: { value } });

afterEach(cleanup);

describe("a Basic number field, emptied", () => {
  it.each([
    ["Output Min", { type: "slider", output_min: 5 }, "output_min", "Same as Min"],
    ["Output Max", { type: "slider", output_max: 5 }, "output_max", "Same as Max"],
    ["Curve (dB)", { type: "slider", response: "logarithmic", response_db_range: 40 }, "response_db_range", "60"],
    ["Rate (ms)", { type: "slider", send_throttle_ms: 20 }, "send_throttle_ms", "100"],
    ["Preset #", { type: "camera_preset", preset_number: 3 }, "preset_number", null],
    ["Send Delay", { type: "keypad", auto_send: true, auto_send_delay_ms: 800 }, "auto_send_delay_ms", "1500"],
    ["Icon Size", { type: "button", icon: "power", icon_size: 2 }, "icon_size", "24"],
  ])("%s", (label, first, field, placeholder) => {
    render(<Editor first={first} section="basic" />);
    const input = box(label);
    enter(input, "");
    expect(element[field as keyof UIElement]).toBeUndefined();
    expect(input.value).toBe("");
    expect(input.getAttribute("placeholder")).toBe(placeholder);
    enter(input, "0");
    expect(element[field as keyof UIElement]).toBe(0);
  });

  it.each([
    ["Arc Width", { type: "gauge", style: { gauge_width: 12 } }, "gauge_width", "8"],
    ["Tick Count", { type: "gauge", style: { tick_count: 9 } }, "tick_count", "5"],
    ["Segments", { type: "level_meter", style: { meter_segments: 30 } }, "meter_segments", "20"],
    ["Peak Hold", { type: "level_meter", style: { peak_hold_ms: 800 } }, "peak_hold_ms", "1500"],
  ])("%s, in the style", (label, first, field, placeholder) => {
    render(<Editor first={first} section="basic" />);
    const input = box(label);
    enter(input, "");
    expect(element.style?.[field]).toBeUndefined();
    expect(input.value).toBe("");
    expect(input.getAttribute("placeholder")).toBe(placeholder);
  });
});

describe("a gauge zone's bounds", () => {
  const gauge = { type: "gauge", zones: [{ from: -20, to: 10, color: "#fff" }] };

  it("take a minus sign typed first", () => {
    render(<Editor first={gauge} section="basic" />);
    const start = screen.getByTitle<HTMLInputElement>("Zone start");
    fireEvent.focus(start);
    // A lone "-" reads as empty from a number box.
    enter(start, "");
    expect(start.value).toBe("");
    enter(start, "-60");
    fireEvent.blur(start);
    expect(element.zones?.[0].from).toBe(-60);
  });

  it("keep their number when emptied and left", () => {
    render(<Editor first={gauge} section="basic" />);
    const end = screen.getByTitle<HTMLInputElement>("Zone end");
    fireEvent.focus(end);
    enter(end, "");
    fireEvent.blur(end);
    expect(element.zones?.[0].to).toBe(10);
    expect(end.value).toBe("10");
  });
});

describe("a Style number field", () => {
  it.each([
    ["Font Size", 0, "font_size", 28, 2],
    ["Letter Spacing", 0, "letter_spacing", 28, 2],
    ["Line Height", 0, "line_height", 1.5, 1.5],
    ["Width", 0, "border_width", 28, 2],
    ["Corner Radius", 0, "border_radius", 28, 2],
    ["All Sides", 0, "margin", 28, 2],
    ["Horizontal", 0, "margin_horizontal", 28, 2],
    ["Vertical", 0, "margin_vertical", 28, 2],
    ["All Sides", 1, "padding", 28, 2],
    ["Horizontal", 1, "padding_horizontal", 28, 2],
    ["Vertical", 1, "padding_vertical", 28, 2],
    ["Transition Speed", 0, "transition_duration", 300, 300],
  ])("%s #%i writes %s, and emptied removes it", (label, nth, field, typed, stored) => {
    render(<Editor first={{ type: "button", style: { bg_color: "#111" } }} section="style" />);
    enter(box(label, nth), String(typed));
    expect(element.style).toEqual({ bg_color: "#111", [field]: stored });
    enter(box(label, nth), "0");
    expect(element.style?.[field]).toBe(0);
    enter(box(label, nth), "");
    expect(element.style?.[field]).toBeUndefined();
    expect(box(label, nth).value).toBe("");
  });
});

describe("a matrix's switches", () => {
  it.each([
    ["Route audio with video", {}, "audio_follow_video", true],
    ["Lock buttons per destination", {}, "show_lock", true],
    ["Mute buttons per output", {}, "show_mute", false],
  ])("%s ticks on its words", (words, config, field, now) => {
    render(<Editor first={{ type: "matrix", matrix_config: config }} section="basic" />);
    fireEvent.click(screen.getByText(words));
    expect((element.matrix_config as Record<string, unknown>)[field]).toBe(now);
  });

  it("the audio readout goes on its words too", () => {
    const destinations = [{ value: 1, audio_route_key: "device.sw.a1" }];
    render(<Editor first={{ type: "matrix", matrix_config: { destinations } }} section="basic" />);
    fireEvent.click(screen.getByText("Name the audio source when it differs from the video"));
    expect((element.matrix_config as { destinations: unknown }).destinations).toEqual([{ value: 1 }]);
  });
});
