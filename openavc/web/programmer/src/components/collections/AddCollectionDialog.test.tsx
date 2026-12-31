import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { PendingAdd } from "../../store/collectionsStore";
import { choice, refused, summary } from "../../test/collectionFixtures";

// What adding a collection asks a person: to read a script that came in a
// file, and the questions only they can answer.

const { api, tryToAdd, editCollection } = vi.hoisted(() => ({
  api: { collectionQuestions: vi.fn(), getCollection: vi.fn() },
  tryToAdd: vi.fn(),
  editCollection: vi.fn(),
}));
vi.mock("../../api/collectionsClient", () => api);
vi.mock("../../store/collectionChanges", () => ({ tryToAdd }));
vi.mock("../../store/collectionEdits", () => ({ editCollection }));

import { useCollectionsStore } from "../../store/collectionsStore";
import { AddCollectionDialog } from "./AddCollectionDialog";

const SPOT = { page: "home", container: "" };
const ZONE = choice({
  key: "child:mixer:zone:02", kind: "child", name: "Bar (zone 02)", chosen: "02",
  options: [{ id: "02", name: "Bar (zone 02)", note: "" }, { id: "03", name: "Patio (zone 03)", note: "" }],
});
const NUMBER = { is_number: true, low: null, high: null, before: "", is_id: false, digits: 0 };
const add = () => act(async () => { fireEvent.click(screen.getByRole("button", { name: "Add" })); });
const read = () => fireEvent.click(screen.getByRole("button", { name: "Continue" }));

async function show(over: Partial<PendingAdd>) {
  const pending: PendingAdd = { collection: summary(), spot: SPOT, answers: {}, choosing: false, questions: null, failure: null, ...over };
  await act(async () => { render(<AddCollectionDialog pending={pending} onClose={vi.fn()} />); });
  return pending;
}
const pick = async (key: string, option: string) => {
  fireEvent.click(screen.getByTestId(`choice-${key}`));
  await act(async () => { fireEvent.click(screen.getByText(option)); });
};

beforeEach(() => {
  for (const fn of [...Object.values(api), tryToAdd, editCollection]) fn.mockReset();
  useCollectionsStore.setState({ contents: {}, drafts: {} });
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
    read();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, {});
  });

  it("is the one it has now when the collection was replaced since the list was read", async () => {
    const contents = { ...summary({ version: "v2" }), pages: [], images: {}, scripts: { room: "# the new one" }, runs: { room: [] } };
    api.getCollection.mockResolvedValue(contents);
    const pending: PendingAdd = { collection: summary(), spot: SPOT, answers: {}, choosing: false, questions: null, failure: null };
    useCollectionsStore.setState({ adding: pending });
    const Shown = () => <AddCollectionDialog pending={useCollectionsStore((s) => s.adding)!} onClose={vi.fn()} />;
    await act(async () => { render(<Shown />); });
    expect(screen.getByText("# the new one")).toBeInTheDocument();
    read();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith({ ...pending, collection: contents }, {});
  });

  it("is read before the collection is opened to be edited too", async () => {
    api.getCollection.mockResolvedValue({ ...summary(), pages: [], images: {}, scripts: { room: "# it" }, runs: { room: [] } });
    const { collection } = await show({ editing: true });
    expect(screen.getByRole("dialog", { name: "Edit Zone audio" })).toHaveTextContent(/A script runs as soon as it is opened, so read it first/);
    read();
    expect(editCollection).toHaveBeenCalledExactlyOnceWith(collection, true);
    expect(tryToAdd).not.toHaveBeenCalled();
  });

  it("cannot be added unread: why it cannot be shown is said", async () => {
    api.getCollection.mockRejectedValue(refused(404, { detail: "That collection is not on this system." }));
    await show({});
    expect(screen.getByText("That collection is not on this system.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
  });
});

describe("the questions", () => {
  it("are answered with what is on screen, the likeliest included", async () => {
    const pending = await show({ questions: [choice({ chosen: "east" })] });
    await add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "east" });
  });

  it("bring up the zones of the device that is picked", async () => {
    const [lobby, bar] = ["lobby", "bar"].map((id) => choice({ key: `page:${id}`, kind: "page", chosen: "east", ask: false }));
    api.collectionQuestions.mockResolvedValue([choice({ chosen: "west", ask: false }), ZONE, lobby, bar]);
    const pending = await show({ questions: [choice()] });
    await pick("device:mixer", "West Mixer");
    expect(api.collectionQuestions).toHaveBeenCalledExactlyOnceWith("c1", { "device:mixer": "west" }, undefined);
    // Those matched by themselves are not asked.
    expect(screen.queryByTestId("choice-page:lobby")).toBeNull();
    await pick("child:mixer:zone:02", "Patio (zone 03)");
    await add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "west", "child:mixer:zone:02": "03", "page:lobby": "east", "page:bar": "east" });
  });

  it("go by the last device picked, whatever order the answers come in, and wait for its answer", async () => {
    const answers = new Map<string, (choices: unknown[]) => void>();
    api.collectionQuestions.mockImplementation((_id, given) => new Promise((resolve) => { answers.set(given["device:mixer"], resolve); }));
    const pending = await show({ questions: [choice()] });
    await pick("device:mixer", "West Mixer");
    await pick("device:mixer", "East Mixer");
    await act(async () => { answers.get("east")!([choice({ chosen: "east", ask: false }), ZONE]); });
    await act(async () => { answers.get("west")!([choice({ chosen: "west", ask: false })]); });
    await add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "east", "child:mixer:zone:02": "02" });
    // Pressed before the answer is there, it is added once it is.
    await pick("device:mixer", "West Mixer");
    await add();
    expect(tryToAdd).toHaveBeenCalledOnce();
    await act(async () => { answers.get("west")!([choice({ chosen: "west", ask: false }), { ...ZONE, chosen: "03" }]); });
    expect(tryToAdd).toHaveBeenLastCalledWith(pending, { "device:mixer": "west", "child:mixer:zone:02": "03" });
  });

  it("wait for a person when the last pick brought up something new to choose", async () => {
    let answer: (choices: unknown[]) => void = () => undefined;
    api.collectionQuestions.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
    await show({ questions: [choice()] });
    await pick("device:mixer", "West Mixer");
    await add();
    await act(async () => { answer([choice({ chosen: "west", ask: false }), ZONE]); });
    expect(tryToAdd).not.toHaveBeenCalled();
    expect(screen.getByTestId(`choice-${ZONE.key}`)).toBeInTheDocument();
  });

  it("take what was answered for that make of device before, where the device is only suggested", async () => {
    const mute = "do:mixer:set_mute?muted=true";
    const byMake = { "device:mixer=Rival Mixer": { [mute]: "mute_off" } };
    useCollectionsStore.setState({ drafts: { "add c1": { answers: {}, byDevice: {}, byMake } } });
    const device = choice({ chosen: "west", options: [{ id: "west", name: "West Mixer", note: "Rival Mixer" }] });
    api.collectionQuestions.mockResolvedValue([device]);
    await show({ questions: [device] });
    expect(api.collectionQuestions).toHaveBeenCalledExactlyOnceWith("c1", { [mute]: "mute_off" }, undefined);
  });

  it("say which of two devices with one name is picked", async () => {
    const twins = [{ id: "amp_1", name: "Acme Amp", note: "Acme" }, { id: "amp_2", name: "Acme Amp", note: "Acme" }];
    await show({ questions: [choice({ chosen: "amp_2", options: twins })] });
    expect(screen.getByText("amp_2 · Acme")).toBeTruthy();
  });

  it("forget the zone picked on a device when another device is picked", async () => {
    api.collectionQuestions.mockResolvedValue([choice({ ask: false }), ZONE]);
    await show({ questions: [choice({ chosen: "east" }), ZONE] });
    await pick("child:mixer:zone:02", "Patio (zone 03)");
    await pick("device:mixer", "West Mixer");
    expect(api.collectionQuestions).toHaveBeenLastCalledWith("c1", { "device:mixer": "west" }, undefined);
  });

  it("ask what another make of device does instead, by what it is for, and can leave it for later", async () => {
    const instead = choice({
      key: "do:mixer:set_mute?muted=true", kind: "do", name: "Set Mute: On", used_by: ["Mute", "All quiet", "Night", "Bar", "Patio"],
      options: [{ id: "mute_on", name: "Mute On", note: "" }, { id: "mute_off", name: "Mute Off", note: "" }],
    });
    const pending = await show({ questions: [choice({ chosen: "west", ask: false }), instead] });
    const [row] = screen.getAllByRole("row");
    expect(row).toHaveTextContent("Mute, All quiet, Night and 2 moreSet Mute: On");
    expect(screen.getByTitle("Mute, All quiet, Night, Bar, Patio")).toBeInTheDocument();
    expect(within(row).getByTestId(`choice-${instead.key}`)).toHaveTextContent("Choose later");
    expect(screen.getByText(/can be chosen later/)).toHaveTextContent("Its control is marked on the page");
    await add();
    expect(tryToAdd).toHaveBeenLastCalledWith(pending, { "device:mixer": "west", [instead.key]: "" });
  });

  it("mark the likeliest as suggested until somebody picks one, and are answered with it", async () => {
    const likely = choice({
      key: "do:mixer:set_mute?muted=true", kind: "do", name: "Set Mute: On", used_by: ["Quiet"], chosen: "mute_on",
      options: [{ id: "mute_on", name: "Mute On", note: "" }, { id: "mute_off", name: "Mute Off", note: "" }],
    });
    const device = choice({ chosen: "west", ask: false });
    api.collectionQuestions.mockResolvedValue([device, { ...likely, chosen: "mute_off", ask: false }]);
    const pending = await show({ questions: [device, likely] });
    expect(screen.getByTestId(`choice-${likely.key}`)).toHaveTextContent("Mute On");
    expect(screen.getAllByText("Suggested")).toHaveLength(1);
    await add();
    expect(tryToAdd).toHaveBeenLastCalledWith(pending, { "device:mixer": "west", [likely.key]: "mute_on" });
    await pick(likely.key, "Mute Off");
    expect(screen.queryByText("Suggested")).toBeNull();
  });

  it("take a value that is written in once it is finished, and only one that fits", async () => {
    const level = choice({ key: "with:mixer:dim>fade_to:amount", kind: "with", name: "Fade To: Amount", options: [], typed: { ...NUMBER, low: 0, high: 100 } });
    const device = choice({ chosen: "west", ask: false });
    api.collectionQuestions.mockResolvedValue([device, { ...level, chosen: "40", ask: false }]);
    const pending = await show({ questions: [device, level] });
    const write = async (text: string) => {
      const field = screen.getByTestId(`choice-${level.key}`);
      fireEvent.change(field, { target: { value: text } });
      await act(async () => { fireEvent.blur(field); });
    };
    await write("400");
    expect(api.collectionQuestions).not.toHaveBeenCalled();
    expect(screen.getByText("0 to 100")).toBeInTheDocument();
    expect(screen.getByTestId(`choice-${level.key}`)).toHaveAttribute("aria-invalid", "true");
    await write("40");
    expect(api.collectionQuestions).toHaveBeenCalledExactlyOnceWith("c1", { [level.key]: "40" }, undefined);
    await add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "west", [level.key]: "40" });
  });

  it("take the id of a child entity as a person says it, without its type and the zeros before it", async () => {
    const outlet = { ...ZONE, options: [], chosen: "outlet:05", typed: { ...NUMBER, low: 1, high: 24, before: "outlet:", is_id: true, digits: 2 } };
    api.collectionQuestions.mockResolvedValue([outlet]);
    await show({ questions: [choice({ chosen: "west", ask: false }), outlet] });
    const field = screen.getByTestId(`choice-${ZONE.key}`);
    expect(field).toHaveValue(5);
    fireEvent.change(field, { target: { value: "7.5" } });
    expect(field).toHaveAttribute("aria-invalid", "true");
    fireEvent.change(field, { target: { value: "7" } });
    await act(async () => { fireEvent.blur(field); });
    expect(api.collectionQuestions).toHaveBeenCalledExactlyOnceWith("c1", { [ZONE.key]: "outlet:7" }, undefined);
  });

  it("show one that is answered and has to be looked at, and one with nothing to pick from", async () => {
    const level = choice({ key: "do:mixer:dim", kind: "do", name: "Dim", chosen: "east", ask: false, unsure: true });
    await show({ questions: [choice({ chosen: "east", ask: false }), level, { ...ZONE, chosen: "", options: [], ask: false }] });
    expect(screen.getByTestId(`choice-${level.key}`)).toBeInTheDocument();
    expect(screen.getByText("The device has not reported any yet. Connect it once the device is online.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Show/ })).toBeNull();
  });

  it("show the others, already matched, when they are asked for", async () => {
    const other = { ...ZONE, key: "child:mixer:zone:03", ask: false };
    const page = choice({ key: "page:lobby", kind: "page", name: "Lobby", options: [{ id: "main", name: "Main", note: "" }] });
    await show({ questions: [choice({ chosen: "east", ask: false }), { ...ZONE, ask: false }, other, page] });
    expect(screen.queryByTestId(`choice-${ZONE.key}`)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show 2 more, already matched" }));
    expect(screen.getByTestId(`choice-${ZONE.key}`)).toHaveTextContent("Bar (zone 02)");
  });

  it("say that there is another, matched already, and which device it is on", async () => {
    const device = choice({ chosen: "east", options: [{ id: "east", name: "East Mixer", note: "Acme Mixer" }], ask: false });
    await show({ questions: [device, { ...ZONE, ask: false }] });
    expect(screen.getByText("In the collection")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show 1 more, already matched" }));
    const one = within(screen.getByRole("region", { name: device.name }));
    expect(one.getByTestId("choice-device:mixer")).toHaveTextContent("East Mixer");
    expect(one.getByText("Acme Mixer")).toBeInTheDocument();
  });

  it("say why the last pick could not be worked out, and add nothing until it is", async () => {
    api.collectionQuestions.mockRejectedValueOnce(refused(500, { detail: "The driver cannot be read." }));
    const pending = await show({ questions: [choice()] });
    await pick("device:mixer", "West Mixer");
    expect(screen.getByText("The driver cannot be read.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
    api.collectionQuestions.mockResolvedValue([choice({ chosen: "west" }), ZONE]);
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Try again" })); });
    expect(screen.queryByText("The driver cannot be read.")).toBeNull();
    await add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "west", "child:mixer:zone:02": "02" });
  });

  it("hide none that has no answer, and still show it once it is matched by another's", async () => {
    const recall = (n: number, over = {}) => choice({
      key: `do:mixer:recall?preset=${n}`, kind: "do", name: `Recall: ${n}`, ask: n === 1, note: n === 1 ? "" : "Choose it for Day first.",
      options: [{ id: "go_to", name: "Go To", note: "" }, { id: "other", name: "Other", note: "" }], ...over,
    });
    const [device, first, second] = [choice({ chosen: "east" }), recall(1), recall(2)];
    await show({ questions: [device, first, second] });
    expect(screen.getByTestId(`choice-${second.key}`)).toHaveTextContent("Choose later");
    expect(screen.getByText("Choose it for Day first.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /more, / })).toBeNull();
    api.collectionQuestions.mockResolvedValue([device, recall(1, { chosen: "go_to", ask: false }), recall(2, { chosen: "go_to", note: "" })]);
    await pick(first.key, "Go To");
    expect(screen.getByTestId(`choice-${second.key}`)).toHaveTextContent("Go To");
  });

  it("show the child entity on another make of device, matched or not", async () => {
    const instead = choice({ key: "do:mixer:mute", kind: "do", name: "Mute", chosen: "quiet", ask: false });
    await show({ questions: [choice({ chosen: "west", ask: false }), { ...ZONE, ask: false }, instead] });
    expect(screen.getByTestId(`choice-${ZONE.key}`)).toBeInTheDocument();
    expect(screen.queryByTestId(`choice-${instead.key}`)).toBeNull();
    expect(screen.getByRole("button", { name: "Show 1 more, already matched" })).toBeInTheDocument();
  });

  it("are all shown to a person who is choosing", async () => {
    await show({ choosing: true, questions: [choice({ chosen: "east", ask: false }), { ...ZONE, ask: false }] });
    expect(screen.getByTestId(`choice-${ZONE.key}`)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /already matched/ })).toBeNull();
  });

  it("offer another device wherever there is one, asked or not", async () => {
    await show({ questions: [choice({ chosen: "east", ask: false }), ZONE] });
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("East Mixer");
  });

  it("are still answered when the window is closed and opened again", async () => {
    api.collectionQuestions.mockResolvedValue([choice({ chosen: "west" }), ZONE]);
    const pending: PendingAdd = { collection: summary(), spot: SPOT, answers: {}, choosing: false, questions: [choice()], failure: null };
    const drawn = render(<AddCollectionDialog pending={pending} onClose={vi.fn()} />);
    await pick("device:mixer", "West Mixer");
    await pick("child:mixer:zone:02", "Patio (zone 03)");
    drawn.unmount();
    await show({ questions: [choice()] });
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("West Mixer");
    expect(screen.getByTestId(`choice-${ZONE.key}`)).toHaveTextContent("Patio (zone 03)");
  });

  it("go over what was answered before the window opened, a device's zones with it", async () => {
    api.collectionQuestions.mockResolvedValue([choice({ chosen: "west" })]);
    await show({ questions: [choice()], answers: { "device:mixer": "gone", "child:mixer:zone:02": "05", "device:display": "wall" } });
    await pick("device:mixer", "West Mixer");
    expect(api.collectionQuestions).toHaveBeenLastCalledWith("c1", { "device:mixer": "west", "device:display": "wall" }, undefined);
  });

  it("keep what was answered when an add is refused for one of them", async () => {
    const settled = choice({ chosen: "east", ask: false });
    const pending: PendingAdd = { collection: summary(), spot: SPOT, answers: {}, choosing: false, questions: [choice({ chosen: "east" }), ZONE], failure: null };
    const drawn = render(<AddCollectionDialog pending={pending} onClose={vi.fn()} />);
    await add();
    const refusedFor = { ...pending, questions: [settled, ZONE], failure: "Check these." };
    await act(async () => { drawn.rerender(<AddCollectionDialog pending={refusedFor} onClose={vi.fn()} />); });
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("East Mixer");
    await add();
    expect(tryToAdd).toHaveBeenLastCalledWith(refusedFor, { "device:mixer": "east", "child:mixer:zone:02": "02" });
  });

  it("show nothing picked for a device that has gone", async () => {
    api.collectionQuestions.mockResolvedValue([choice({ options: [{ id: "west", name: "West Mixer", note: "" }] })]);
    const pending = await show({ questions: [choice()] });
    await pick("device:mixer", "East Mixer");
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("Choose later");
    await add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "" });
  });

  it("can be left for later", async () => {
    const pending = await show({ questions: [choice()] });
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("Choose later");
    await add();
    expect(tryToAdd).toHaveBeenCalledExactlyOnceWith(pending, { "device:mixer": "" });
  });

  it("stay on screen with why the last try did not work", async () => {
    await show({ questions: [choice()], failure: "The disk is full." });
    expect(screen.getByText("The disk is full.")).toBeInTheDocument();
    expect(screen.getByTestId("choice-device:mixer")).toBeInTheDocument();
  });
});
