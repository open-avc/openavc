import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { added, choice, leftToDo } from "../../test/collectionFixtures";

// What is left to do on the selected control, first in its properties.

const { api, changes } = vi.hoisted(() => ({
  api: { addedCollectionQuestions: vi.fn() },
  changes: { connectAdded: vi.fn(), listAll: vi.fn(), markChecked: vi.fn(), showPart: vi.fn() },
}));
vi.mock("../../api/collectionsClient", () => api);
vi.mock("../../store/collectionChanges", () => changes);

import { useCollectionsStore } from "../../store/collectionsStore";
import { LeftOnControl } from "./LeftOnControl";

const AMP = choice({ key: "device:bar", name: "Bar Amp", chosen: "bar", ask: false, settled: true, options: [{ id: "bar", name: "Bar Amp", note: "Rival Amp" }] });
const MUTE = choice({ key: "do:bar:set_mute", kind: "do", name: "Set Mute", options: [{ id: "mute_on", name: "Mute On", note: "Zone 2 only" }, { id: "mute_off", name: "Mute Off", note: "" }] });
const TO_CHOOSE = leftToDo("Mute", { note: "Choose what Set Mute does on Bar Amp.", choose: true });

async function show(control: string, here: ReturnType<typeof added>[]) {
  useCollectionsStore.setState({ added: here, connecting: null, drafts: {} });
  await act(async () => { render(<LeftOnControl control={control} />); });
}
const connect = () => screen.getByRole("button", { name: "Connect" });
async function pick(key: string, name: string) {
  fireEvent.click(screen.getByTestId(`choice-${key}`));
  await act(async () => { fireEvent.click(screen.getByText(name)); });
}

beforeEach(() => {
  for (const fn of [...Object.values(api), ...Object.values(changes)]) fn.mockReset();
  api.addedCollectionQuestions.mockResolvedValue([AMP, MUTE]);
  changes.connectAdded.mockResolvedValue(null);
});

describe("what is left to do on a control", () => {
  it("is not there for one with nothing left, or that came in no collection", async () => {
    await show("level", [added({ problems: [TO_CHOOSE], can_connect: true })]);
    expect(screen.queryByText("Left to do")).toBeNull();
    expect(api.addedCollectionQuestions).not.toHaveBeenCalled();
  });

  it("is chosen there, only what this control needs", async () => {
    await show("mute", [added({ id: "a0" }), added({ problems: [TO_CHOOSE], can_connect: true })]);
    expect(api.addedCollectionQuestions).toHaveBeenCalledExactlyOnceWith("a1", {}, "mute");
    expect(screen.getByText("On Bar Amp")).toBeInTheDocument();
    expect(screen.queryByText(TO_CHOOSE.note)).toBeNull();
    expect(connect()).toBeDisabled();
    await pick(MUTE.key, "Mute On");
    expect(screen.getByText("Zone 2 only")).toBeInTheDocument();
    await act(async () => { fireEvent.click(connect()); });
    expect(changes.connectAdded).toHaveBeenCalledExactlyOnceWith("a1", "Zone audio", { [MUTE.key]: "mute_on" });
  });

  it("says why it could not be connected, and keeps what was picked", async () => {
    changes.connectAdded.mockResolvedValue("The disk is full.");
    await show("mute", [added({ problems: [TO_CHOOSE], can_connect: true })]);
    await pick(MUTE.key, "Mute On");
    await act(async () => { fireEvent.click(connect()); });
    expect(screen.getByText("The disk is full.")).toBeInTheDocument();
    expect(screen.getByTestId(`choice-${MUTE.key}`)).toHaveTextContent("Mute On");
  });

  it("asks afresh once some of it is chosen", async () => {
    await show("mute", [added({ problems: [TO_CHOOSE, { ...TO_CHOOSE, note: "Choose which status of Bar Amp is Muted." }], can_connect: true })]);
    await act(async () => { useCollectionsStore.setState({ added: [added({ problems: [TO_CHOOSE], can_connect: true })] }); });
    expect(api.addedCollectionQuestions).toHaveBeenCalledTimes(2);
  });

  it("opens the window for a device, which everything that uses it is waiting for", async () => {
    const one = added({ waiting: [{ ...choice(), controls: ["mute", "level"] }], can_connect: true });
    await show("mute", [one]);
    expect(screen.getByRole("listitem")).toHaveTextContent("House Mixer (Acme Mixer)");
    fireEvent.click(screen.getByRole("button", { name: "Connect…" }));
    expect(useCollectionsStore.getState().connecting).toBe(one);
  });

  it("offers everything left at once where other controls have some too", async () => {
    const one = added({ problems: [TO_CHOOSE, leftToDo("Unmute", { choose: true })], can_connect: true });
    await show("mute", [one]);
    fireEvent.click(screen.getByRole("button", { name: "Everything left in Zone audio…" }));
    expect(useCollectionsStore.getState().connecting).toBe(one);
  });

  it("says what is to be put right on the control itself, and takes what was looked at off", async () => {
    const [broken, looked] = [leftToDo("Mute", { note: "Bar Amp has no Dim." }), leftToDo("Mute", { note: "Sends 0 to 100." })];
    await show("mute", [added({ problems: [broken], to_check: [looked, leftToDo("Level")] })]);
    expect(screen.getByText("Bar Amp has no Dim.")).toBeInTheDocument();
    expect(screen.queryByText("Level is not set yet.")).toBeNull();
    expect(screen.queryByRole("button", { name: /Connect|Everything left/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Checked" }));
    expect(changes.markChecked).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: "a1" }), [looked]);
    // The control is on screen already, so it is not named.
    expect(screen.queryByRole("button", { name: "Mute" })).toBeNull();
  });

  it("leads to the macro or the script that a note on it is about", async () => {
    const note = leftToDo("night.py", { kind: "script", id: "night", controls: ["mute"] });
    await show("mute", [added({ to_check: [note] })]);
    fireEvent.click(screen.getByRole("button", { name: "night.py" }));
    expect(changes.showPart).toHaveBeenCalledExactlyOnceWith(note);
  });
});
