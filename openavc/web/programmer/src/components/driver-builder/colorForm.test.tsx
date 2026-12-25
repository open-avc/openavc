/** Saying in the Driver Builder that a parameter or a state variable holds a
 *  color, and how the device writes it. */
import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { DriverParamDef } from "../../api/types";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";
import { ParamEditor } from "./ParamEditor";
import { StateVariableEditor } from "./StateVariableEditor";
import { colorRangeNeeded, paramColorChoices, readingColorChoices } from "./colorFormChoices";

const values = (type: string) => paramColorChoices(type).map((choice) => choice.value);
const LEVELS = ["red", "green", "blue", "hue", "saturation", "brightness"];

let params: Record<string, DriverParamDef>;
function Params({ start }: { start: Record<string, DriverParamDef> }) {
  const [held, setHeld] = useState(start);
  params = held;
  return <ParamEditor params={held} childTypes={[]} stateKeys={[]} onChange={setHeld} />;
}

let variables: DriverDraft["state_variables"];
function Variables({ start }: { start: DriverDraft["state_variables"] }) {
  const [held, setHeld] = useState(start);
  variables = held;
  const draft = { id: "acme", state_variables: held } as unknown as DriverDraft;
  return <StateVariableEditor draft={draft} onUpdate={(partial) => setHeld(partial.state_variables!)} />;
}

const choose = (el: HTMLElement, value: string) => fireEvent.change(el, { target: { value } });

describe("the colors a parameter's type can hold", () => {
  it("is a whole color as text, a level as a number, and a place on the chart as a real one", () => {
    expect(values("string")).toEqual(["code", "hex", "rgb"]);
    expect(values("integer")).toEqual(LEVELS);
    expect(values("number")).toEqual([...LEVELS, "cie_x", "cie_y"]);
    expect(values("boolean")).toEqual([]);
  });

  it("asks a level for the range it is placed in", () => {
    expect(colorRangeNeeded({ color_form: "red", min: 0 })).toContain("Set Min and Max");
    expect(colorRangeNeeded({ color_form: "red", min: 0, max: 255 })).toBeUndefined();
    expect(colorRangeNeeded({ color_form: "cie_x" })).toBeUndefined();
    expect(colorRangeNeeded({ color_form: "code" })).toBeUndefined();
    expect(colorRangeNeeded({})).toBeUndefined();
  });
});

describe("a parameter's Color box", () => {
  it("writes the form, shows it with orange written that way, and removes it", () => {
    render(<Params start={{ tone: { type: "string" } }} />);
    const box = screen.getByTestId("param-color-tone") as HTMLSelectElement;
    choose(box, "hex");
    expect(params.tone).toEqual({ type: "string", color_form: "hex" });
    expect(box.selectedOptions[0].textContent).toBe("Color code with no #, FF8000");
    choose(box, "");
    expect(params.tone).toEqual({ type: "string" });
  });

  it("says what a level still needs, and goes with a type that cannot hold it", () => {
    render(<Params start={{ r: { type: "integer", color_form: "red" } }} />);
    expect(screen.getByText(/Set Min and Max/)).toBeTruthy();
    choose(screen.getByDisplayValue("Integer"), "number");
    expect(params.r.color_form).toBe("red");
    choose(screen.getByDisplayValue("Number"), "string");
    expect(params.r).toEqual({ type: "string" });
  });
});

describe("a state variable's color", () => {
  it("is offered on text, written, and dropped with the type", () => {
    render(<Variables start={{ tone: { type: "string", label: "Tone" }, on: { type: "boolean", label: "On" } }} />);
    expect(screen.queryByTestId("variable-color-on")).toBeNull();
    choose(screen.getByTestId("variable-color-tone"), "rgb");
    expect(variables.tone).toEqual({ type: "string", label: "Tone", color_form: "rgb" });
    choose(screen.getByDisplayValue("String"), "boolean");
    expect(variables.tone).toEqual({ type: "boolean", label: "Tone" });
  });

  it("is a light's brightness on a number, which needs its range", () => {
    render(<Variables start={{ level: { type: "integer", label: "Level", max: 254 } }} />);
    const box = screen.getByTestId("variable-color-level") as HTMLSelectElement;
    expect(readingColorChoices("number").map((choice) => choice.value)).toEqual(["brightness"]);
    expect(screen.queryByText(/Set Min and Max/)).toBeNull();
    choose(box, "brightness");
    expect(variables.level).toEqual({ type: "integer", label: "Level", max: 254, color_form: "brightness" });
    expect(screen.getByText(/Set Min and Max/)).toBeTruthy();
    choose(screen.getByDisplayValue("Integer"), "number");
    expect(variables.level.color_form).toBe("brightness");
    choose(screen.getByDisplayValue("Number"), "string");
    expect(variables.level).not.toHaveProperty("color_form");
  });
});
