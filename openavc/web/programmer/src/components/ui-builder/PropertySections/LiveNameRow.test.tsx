import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { NameChoices } from "../../../api/liveNames";
import type { ProjectConfig, UIElement, UIElementOption } from "../../../api/types";
import { LabelValueRows } from "./LabelValueRows";
import { LiveNameRow, takesLiveName } from "./LiveNameRow";

// The Live name row, and the rows of a Dropdown or List that each have one.
// What is offered is the platform's answer; the picker is the real one.

const listNameChoices = vi.hoisted(() => vi.fn());
vi.mock("../../../api/liveNames", () => ({ listNameChoices }));
vi.mock("../../shared/VariableKeyPicker", () => ({
  VariableKeyPicker: ({ onChange, onGiveUp }: { onChange: (key: string) => void; onGiveUp: () => void }) => (
    <><button onClick={() => onChange("var.room")}>every value</button><button onClick={onGiveUp}>give up</button></>
  ),
}));

const choice = (number: string, name = `Input ${number}`, device = "Switch") => ({ key: `device.switch.input.${number}.name`, words: name, device });
const [ONE, TWO] = [choice("001", "Laptop (input 001)"), choice("002")];
const OUT = { key: "device.switch.output.001.label", words: "Output 001", device: "Switch" };
const project = { variables: [{ id: "room", type: "string", label: "Room name" }] } as unknown as ProjectConfig;
const button = (key?: string) => ({
  id: "go", type: "button", label: "Go", bindings: { do: { press: [] }, ...(key && { show: { label: { source: "state", key } } }) },
}) as unknown as UIElement;
const platformSays = (said: Partial<NameChoices>) => listNameChoices.mockResolvedValue({ choices: [], rows: [], every: [], chosen: {}, ...said });

async function row(element: UIElement) {
  const onChange = vi.fn();
  render(<LiveNameRow element={element} project={project} onChange={onChange} words="label" />);
  await waitFor(() => expect(listNameChoices).toHaveBeenCalled());
  return onChange;
}
const open = (nth = 0) => fireEvent.click(screen.getAllByTestId("live-name")[nth]);
const options = () => screen.getAllByRole("option").map((one) => one.textContent);
const pick = (name: RegExp) => fireEvent.click(screen.getByRole("option", { name }));

beforeEach(() => { listNameChoices.mockReset(); });

describe("the Live name row", () => {
  it("offers what the control uses, then every other value, and keeps the rest of its bindings", async () => {
    platformSays({ choices: [ONE, OUT] });
    const onChange = await row(button());
    await waitFor(() => { open(); expect(options()).toEqual(["Off", ONE.words, OUT.words, "Another value\u2026"]); });
    pick(/Laptop/);
    expect(onChange).toHaveBeenCalledWith({ bindings: { do: { press: [] }, show: { label: { source: "state", key: ONE.key } } } });
  });

  it("offers every device's names to a control that uses none yet", async () => {
    const other = { key: "device.mixer.zone.01.label", words: "Bar (zone 01)", device: "Mixer" };
    platformSays({ every: [ONE, TWO, other] });
    const onChange = await row(button());
    await waitFor(() => { open(); expect(options()).toEqual(["Off", "Another value\u2026", ONE.words, TWO.words, other.words]); });
    expect([screen.getByText("Switch"), screen.getByText("Mixer")]).toHaveLength(2);
    pick(/Bar/);
    expect(onChange).toHaveBeenCalledWith({ bindings: { do: { press: [] }, show: { label: { source: "state", key: other.key } } } });
  });

  it("says whose name it is, and is turned off", async () => {
    platformSays({ choices: [ONE], chosen: { [ONE.key]: ONE } });
    const onChange = await row(button(ONE.key));
    expect(await screen.findByText("The name in Switch. The label is shown until it has one.")).toBeTruthy();
    expect(screen.getByTestId("live-name").textContent).toBe(ONE.words);
    open();
    pick(/^Off$/);
    expect(onChange).toHaveBeenCalledWith({ bindings: { do: { press: [] } } });
  });

  it("warns when it is the name of another than the control uses", async () => {
    platformSays({ choices: [TWO], chosen: { [ONE.key]: ONE } });
    await row(button(ONE.key));
    expect(await screen.findByText("This control uses Input 002.")).toBeTruthy();
  });

  it("does not warn about a name that is of something else altogether", async () => {
    platformSays({ choices: [OUT], chosen: { [ONE.key]: ONE } });
    await row(button(ONE.key));
    await screen.findByText(/The name in Switch/);
    expect(screen.queryByText(/This control uses/)).toBeNull();
  });

  it("takes any other value, and goes back when none is chosen", async () => {
    platformSays({});
    const onChange = await row(button());
    open();
    pick(/Another value/);
    fireEvent.click(screen.getByText("give up"));
    expect(onChange).not.toHaveBeenCalled();
    open();
    pick(/Another value/);
    fireEvent.click(screen.getByText("every value"));
    expect(onChange).toHaveBeenCalledWith({ bindings: { do: { press: [] }, show: { label: { source: "state", key: "var.room" } } } });
  });

  it("calls a variable what it is called, and another key by itself", async () => {
    platformSays({});
    await row(button("var.room"));
    expect(screen.getByTestId("live-name").textContent).toBe("Room name");
    expect(screen.getByText("The label is shown while this is empty.")).toBeTruthy();
  });

  it("is there for a control with a label, and not for a clock or an image", () => {
    expect(["button", "label", "matrix", "clock", "image", "nope"].map(takesLiveName)).toEqual([true, true, true, false, false, false]);
  });
});

describe("the live names of a Dropdown's options", () => {
  const ROWS: UIElementOption[] = [{ label: "A", value: "1" }, { label: "Off", value: "off" }, { label: "B", value: "2" }];
  const select = (options: UIElementOption[]) => ({ id: "pick", type: "select", label: "Pick", options }) as unknown as UIElement;

  function rows(options: UIElementOption[]) {
    const onChange = vi.fn();
    render(<LabelValueRows element={select(options)} project={project} rows={options} onChange={onChange} title="Options" noun="Option" emptyText="None" />);
    return onChange;
  }

  it("are all set at once, for the rows that send something with a name", async () => {
    platformSays({ rows: [ONE, null, TWO] });
    const onChange = rows(ROWS);
    fireEvent.click(await screen.findByText("Use live names"));
    expect(onChange).toHaveBeenCalledWith([{ ...ROWS[0], label_key: ONE.key }, ROWS[1], { ...ROWS[2], label_key: TWO.key }]);
  });

  it("are not offered all at once when every row has its own, or none could", async () => {
    platformSays({ rows: [ONE], chosen: { [ONE.key]: ONE } });
    rows([{ ...ROWS[0], label_key: ONE.key }]);
    expect(await screen.findByText(`Live name: ${ONE.words}`)).toBeTruthy();
    expect(screen.queryByText("Use live names")).toBeNull();
  });

  it("are chosen one by one, the row's own first", async () => {
    platformSays({ rows: [ONE, null, TWO] });
    const onChange = rows(ROWS);
    await screen.findByText("Use live names");
    open(2);
    expect(options()).toEqual(["Off: always show \u201cB\u201d", TWO.words, ONE.words, "Another value\u2026"]);
    pick(/Input 002/);
    expect(onChange).toHaveBeenCalledWith([ROWS[0], ROWS[1], { ...ROWS[2], label_key: TWO.key }]);
  });

  it("are warned about on the row whose value is another's", async () => {
    platformSays({ rows: [TWO], chosen: { [ONE.key]: ONE } });
    rows([{ label: "B", value: "2", label_key: ONE.key }]);
    expect(await screen.findByText("This row is Input 002.")).toBeTruthy();
  });
});
