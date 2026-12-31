import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import type { PendingAdd } from "../../store/collectionsStore";
import { choice, refused, summary } from "../../test/collectionFixtures";

// What adding a collection asks a person: to read a script that came in a
// file, and the questions only they can answer.

const { api, tryToAdd } = vi.hoisted(() => ({
  api: { collectionQuestions: vi.fn(), getCollection: vi.fn() },
  tryToAdd: vi.fn(),
}));
vi.mock("../../api/collectionsClient", () => api);
vi.mock("../../store/collectionChanges", () => ({ tryToAdd }));

import { useCollectionsStore, withoutItsOwn } from "../../store/collectionsStore";
import { AddCollectionDialog } from "./AddCollectionDialog";

const SPOT = { page: "home", container: "" };
const ZONE = choice({
  key: "child:mixer:zone:02", kind: "child", name: "Bar (zone 02)", chosen: "02",
  options: [{ id: "02", name: "Bar (zone 02)", note: "" }, { id: "03", name: "Patio (zone 03)", note: "" }],
});
const add = () => fireEvent.click(screen.getByRole("button", { name: "Add" }));

async function show(over: Partial<PendingAdd>) {
  const pending: PendingAdd = { collection: summary(), spot: SPOT, answers: {}, questions: null, failure: null, ...over };
  await act(async () => { render(<AddCollectionDialog pending={pending} onClose={vi.fn()} />); });
  return pending;
}
const pick = async (key: string, option: string) => {
  fireEvent.click(screen.getByTestId(`choice-${key}`));
  await act(async () => { fireEvent.click(screen.getByText(option)); });
};

beforeEach(() => {
  for (const fn of [...Object.values(api), tryToAdd]) fn.mockReset();
  useCollectionsStore.setState({ contents: {} });
});

describe("a script that came in a file", () => {
  it("is shown with what runs it, and added with nothing answered", async () => {
    const contents = {
      ...summary(), pages: [], images: {},
      scripts: { room: "async def hear(event): ..." }, runs: { room: ["hear runs by itself on the event custom.ready."] },
    };
    api.getCollection.mockResolvedValue(contents);
    const pending = await show({});
    expect(screen.getByText("room.py")).toBeInTheDocument();
    expect(screen.getByText("async def hear(event): ...")).toBeInTheDocument();
    expect(screen.getByRole("listitem")).toHaveTextContent("hear runs by itself on the event custom.ready.");
    add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, {});
  });

  it("is the one it has now when the collection was replaced since the list was read", async () => {
    const contents = { ...summary({ version: "v2" }), pages: [], images: {}, scripts: { room: "# the new one" }, runs: { room: [] } };
    api.getCollection.mockResolvedValue(contents);
    const pending: PendingAdd = { collection: summary(), spot: SPOT, answers: {}, questions: null, failure: null };
    useCollectionsStore.setState({ adding: pending });
    const Shown = () => <AddCollectionDialog pending={useCollectionsStore((s) => s.adding)!} onClose={vi.fn()} />;
    await act(async () => { render(<Shown />); });
    expect(screen.getByText("# the new one")).toBeInTheDocument();
    add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith({ ...pending, collection: contents }, {});
  });

  it("cannot be added unread: why it cannot be shown is said", async () => {
    api.getCollection.mockRejectedValue(refused(404, { detail: "That collection is not on this system." }));
    await show({});
    expect(screen.getByText("That collection is not on this system.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
  });
});

describe("the questions", () => {
  it("are answered with what is on screen, the likeliest included", async () => {
    const pending = await show({ questions: [choice({ chosen: "east" })] });
    add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "east" });
  });

  it("bring up the zones of the device that is picked", async () => {
    api.collectionQuestions.mockResolvedValue([choice({ chosen: "west", ask: false }), ZONE, choice({ key: "page:lobby", kind: "page", ask: false })]);
    const pending = await show({ questions: [choice()] });
    await pick("device:mixer", "West Mixer");
    expect(api.collectionQuestions).toHaveBeenCalledExactlyOnceWith("c1", { "device:mixer": "west" });
    // One settled by itself is not asked.
    expect(screen.queryByTestId("choice-page:lobby")).toBeNull();
    await pick("child:mixer:zone:02", "Patio (zone 03)");
    add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "west", "child:mixer:zone:02": "03" });
  });

  it("go by the last device picked, whatever order the answers come in, and wait for its answer", async () => {
    const answers = new Map<string, (choices: unknown[]) => void>();
    api.collectionQuestions.mockImplementation((_id, given) => new Promise((resolve) => { answers.set(given["device:mixer"], resolve); }));
    const pending = await show({ questions: [choice()] });
    await pick("device:mixer", "West Mixer");
    await pick("device:mixer", "East Mixer");
    await act(async () => { answers.get("east")!([choice({ chosen: "east", ask: false }), ZONE]); });
    await act(async () => { answers.get("west")!([choice({ chosen: "west", ask: false })]); });
    add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "east", "child:mixer:zone:02": "02" });
    await pick("device:mixer", "West Mixer");
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
  });

  it("forget the zone picked on a device when another device is picked", async () => {
    api.collectionQuestions.mockResolvedValue([choice({ ask: false }), ZONE]);
    await show({ questions: [choice({ chosen: "east" }), ZONE] });
    await pick("child:mixer:zone:02", "Patio (zone 03)");
    await pick("device:mixer", "West Mixer");
    expect(api.collectionQuestions).toHaveBeenLastCalledWith("c1", { "device:mixer": "west" });
  });

  it("ask what another make of device uses instead, and can leave it as it was saved", async () => {
    const instead = choice({
      key: "command:mixer:focus_in", kind: "command", name: "Instead of Focus In", chosen: "",
      note: "West Mixer has no Focus In. The closest is Focus Near.",
      options: [{ id: "focus_near", name: "Focus Near", note: "" }, { id: "mute", name: "Mute", note: "" }],
    });
    const pending = await show({ questions: [instead] });
    expect(screen.getByTestId("choice-command:mixer:focus_in")).toHaveTextContent("Set it later");
    expect(screen.getByText("West Mixer has no Focus In. The closest is Focus Near.")).toBeInTheDocument();
    add();
    expect(tryToAdd).toHaveBeenLastCalledWith(pending, { "command:mixer:focus_in": "" });
  });

  it.each([
    ["device:mixer", ["device:display"]],
    ["command:mixer:set_input", ["device:display", "command:mixer:mute", "reading:mixer:power"]],
    ["setting:mixer:set_input.input", ["device:display", "command:mixer:mute", "setting:mixer:set_input.input", "reading:mixer:power"]],
  ])("forget what was answered for %s when it is answered again", (key, left) => {
    const answers = Object.fromEntries([
      "device:display", "command:mixer:mute", "setting:mixer:set_input.input", "option:mixer:set_input.input.hdmi1", "reading:mixer:power",
    ].map((one) => [one, "x"]));
    expect(Object.keys(withoutItsOwn(answers, key))).toEqual(left);
  });

  it("go over what was answered before the window opened, a device's zones with it", async () => {
    api.collectionQuestions.mockResolvedValue([choice({ chosen: "west" })]);
    await show({ questions: [choice()], answers: { "device:mixer": "gone", "child:mixer:zone:02": "05", "device:display": "wall" } });
    await pick("device:mixer", "West Mixer");
    expect(api.collectionQuestions).toHaveBeenLastCalledWith("c1", { "device:mixer": "west", "device:display": "wall" });
  });

  it("keep what was answered when an add is refused for one of them", async () => {
    const settled = choice({ chosen: "east", ask: false });
    api.collectionQuestions.mockResolvedValue([settled, ZONE]);
    const pending: PendingAdd = { collection: summary(), spot: SPOT, answers: {}, questions: [choice({ chosen: "east" }), ZONE], failure: null };
    const drawn = render(<AddCollectionDialog pending={pending} onClose={vi.fn()} />);
    add();
    const refusedFor = { ...pending, questions: [ZONE], failure: "Check these." };
    await act(async () => { drawn.rerender(<AddCollectionDialog pending={refusedFor} onClose={vi.fn()} />); });
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("East Mixer");
    add();
    expect(tryToAdd).toHaveBeenLastCalledWith(refusedFor, { "device:mixer": "east", "child:mixer:zone:02": "02" });
  });

  it("show nothing picked for a device that has gone", async () => {
    api.collectionQuestions.mockResolvedValue([choice({ options: [{ id: "west", name: "West Mixer", note: "" }] })]);
    const pending = await show({ questions: [choice()] });
    await pick("device:mixer", "East Mixer");
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("Connect later");
    add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "" });
  });

  it("can be left for later", async () => {
    const pending = await show({ questions: [choice()] });
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("Connect later");
    add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "" });
  });

  it("stay on screen with why the last try did not work", async () => {
    await show({ questions: [choice()], failure: "The disk is full." });
    expect(screen.getByText("The disk is full.")).toBeInTheDocument();
    expect(screen.getByTestId("choice-device:mixer")).toBeInTheDocument();
  });
});
