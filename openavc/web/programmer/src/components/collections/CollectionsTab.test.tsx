import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { UnusableCollection } from "../../api/collectionsClient";
import type { UIPage } from "../../api/types";
import { added, choice, leftToDo, listed, projectOf, refused, summary } from "../../test/collectionFixtures";

// The Collections tab: what it says before there is anything on it, finding
// and adding one, opening a file, what is not connected, and removing.

const { api, changes, edits, saving } = vi.hoisted(() => ({
  api: {
    listCollections: vi.fn(), getCollection: vi.fn(), listAddedCollections: vi.fn(), openCollectionFile: vi.fn(),
    deleteCollection: vi.fn(), describeCollection: vi.fn(), downloadCollection: vi.fn(),
    addedCollectionQuestions: vi.fn(),
  },
  changes: {
    addCollection: vi.fn(), connectAdded: vi.fn(), removeAdded: vi.fn(), showAdded: vi.fn(), showPart: vi.fn(),
    listAll: vi.fn(), markChecked: vi.fn(), planRemoval: vi.fn(),
  },
  edits: { editCollection: vi.fn(), saveEdit: vi.fn() },
  saving: { saveControls: vi.fn(), savePage: vi.fn() },
}));
vi.mock("../../api/collectionsClient", () => api);
vi.mock("../../store/collectionChanges", () => changes);
vi.mock("../../store/collectionEdits", async (orig) => ({ ...(await orig<object>()), ...edits }));
vi.mock("./startSaving", () => saving);
vi.mock("./CollectionPicture", () => ({ CollectionPicture: () => null }));

import { useCollectionsStore } from "../../store/collectionsStore";
import { useConnectionStore } from "../../store/connectionStore";
import { useProjectStore } from "../../store/projectStore";
import { useToastStore } from "../../store/toastStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { useAddedKept } from "./AddedCollections";
import { CollectionDialogs } from "./CollectionDialogs";
import { CollectionsTab } from "./CollectionsTab";

const HOME = projectOf({ home: ["go", "mute"] }).ui.pages[0];
const CUSTOM = { ...HOME, render_mode: "custom", custom_file: "own.html" } as unknown as UIPage;
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const HAS_ADDED = { added_collections: [{ id: "a1", name: "Zone audio", parts: {}, waiting: {} }] };
const said = () => useToastStore.getState().toasts.map((t) => t.message);
const press = async (name: string | RegExp) => { await act(async () => { fireEvent.click(button(name)); }); };

/** The tab as the UI Builder has it, which keeps the list of what was added. */
function Tab({ page }: { page: UIPage | null }) {
  useAddedKept();
  return <CollectionsTab page={page} />;
}

async function show({ kept = [summary()], unusable = [] as UnusableCollection[], here = [] as ReturnType<typeof added>[], page = HOME as UIPage | null } = {}) {
  api.listCollections.mockResolvedValue({ collections: kept, unusable, drivers: [] });
  api.listAddedCollections.mockResolvedValue(listed(here));
  if (here.length > 0) useProjectStore.setState({ project: projectOf({ home: ["go"] }, HAS_ADDED) });
  await act(async () => { render(<Tab page={page} />); });
}

beforeEach(() => {
  for (const fn of [...Object.values(api), ...Object.values(changes), ...Object.values(edits), ...Object.values(saving)]) fn.mockReset();
  api.getCollection.mockResolvedValue({ ...summary(), pages: [], images: {}, scripts: {}, runs: {} });
  useCollectionsStore.setState({ collections: [], unusable: [], drivers: [], loaded: false, error: null, contents: {}, added: [], addedOpen: false, adding: null, connecting: null, drafts: {}, saving: null, busy: null });
  useUIBuilderStore.setState({ selectedElementIds: [], undoStack: [] });
  useProjectStore.setState({ project: projectOf({ home: ["go"] }), revision: "r1" });
  useToastStore.setState({ toasts: [] });
});

describe("the collections kept here", () => {
  it("says what a collection is and how to make one while there are none", async () => {
    await show({ kept: [] });
    expect(screen.getByText(/select controls on the page, then choose Save selection above/)).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Search collections...")).toBeNull();
  });

  it("says why the list cannot be read, and not that there are none", async () => {
    api.listCollections.mockRejectedValue(refused(500, { detail: "The folder cannot be read." }));
    api.listAddedCollections.mockResolvedValue(listed([]));
    await act(async () => { render(<CollectionsTab page={HOME} />); });
    expect(screen.getByText("The folder cannot be read.")).toBeInTheDocument();
    expect(screen.queryByText(/choose Save selection/)).toBeNull();
  });

  it("finds one by its name, its device or its driver", async () => {
    await show({ kept: [summary(), summary({ id: "c2", version: "v2", name: "TV on", devices: [] })] });
    const names = () => screen.queryAllByTestId("collection-card").map((card) => within(card).getByRole("button", { name: /More for/ }).getAttribute("aria-label"));
    const search = (text: string) => fireEvent.change(screen.getByPlaceholderText("Search collections..."), { target: { value: text } });
    expect(names()).toEqual(["More for Zone audio", "More for TV on"]);
    search("acme mixer");
    expect(names()).toEqual(["More for Zone audio"]);
    search("tv");
    expect(names()).toEqual(["More for TV on"]);
    search("lights");
    expect(screen.getByText(/No collections match .lights/)).toBeInTheDocument();
  });

  it("says what each holds and what it is for", async () => {
    await show();
    expect(screen.getByText("2 controls, 1 macro")).toBeInTheDocument();
    expect(screen.getByText("Made with Acme Mixer")).toBeInTheDocument();
  });

  it("adds one to the page that is open", async () => {
    await show();
    await press("Add");
    expect(changes.addCollection).toHaveBeenCalledExactlyOnceWith(summary(), { page: "home", container: "" });
  });

  it("adds one with its devices chosen first, when it uses any", async () => {
    await show();
    await press("More for Zone audio");
    await press("Choose devices, then add");
    expect(changes.addCollection).toHaveBeenCalledExactlyOnceWith(summary(), { page: "home", container: "" }, { choosing: true });
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("offers no devices to choose for one that uses none", async () => {
    await show({ kept: [summary({ devices: [] })] });
    await press("More for Zone audio");
    expect(screen.queryByRole("button", { name: "Choose devices, then add" })).toBeNull();
  });

  it.each([
    ["a set of controls", {}, { button: "Add", title: "Drag onto the page", what: "2 controls, 1 macro" }],
    ["a whole page", { counts: { ...summary().counts, page: 1, control: 0, macro: 1, theme: 1, image: 2 } }, { button: "Add page", title: null, what: "Whole page, 1 macro" }],
    ["two whole pages", { counts: { ...summary().counts, page: 2, control: 0, macro: 0 } }, { button: "Add page", title: null, what: "2 whole pages" }],
    ["a macro", { counts: { ...summary().counts, control: 0, macro: 1 } }, { button: "Add", title: null, what: "1 macro" }],
  ])("says how %s is added, and lets only what goes on the page be dragged there", async (_what, over, { button, title, what }) => {
    await show({ kept: [summary(over)] });
    await press(button);
    expect(changes.addCollection).toHaveBeenCalledTimes(1);
    const face = screen.getByText(what).closest("[data-drag-face]")!;
    expect([face.getAttribute("title"), face.getAttribute("aria-disabled")]).toEqual([title, null]);
  });

  it.each([
    ["a page of its own HTML", CUSTOM, /Open another page to add this/],
    ["no page", null, /Add a page first/],
  ])("refuses controls with %s open, saying what to do, and still adds a macro", async (_what, page, why) => {
    const counts = { control: 0, page: 0, macro: 1, script: 0, variable: 0, image: 0, theme: 0 };
    await show({ kept: [summary(), summary({ id: "c2", version: "v2", name: "Start", counts })], page });
    const [controls, macro] = screen.getAllByRole("button", { name: "Add" });
    expect(controls).toBeDisabled();
    expect(controls).toHaveAttribute("title", expect.stringMatching(why));
    expect(macro).toBeEnabled();
  });

  it("opens one to be edited from its menu", async () => {
    await show();
    await press("More for Zone audio");
    await press("Edit");
    expect(edits.editCollection).toHaveBeenCalledExactlyOnceWith(summary());
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("says which one is being edited and leads to its page, where that one is what is saved", async () => {
    await show({ kept: [summary(), summary({ id: "c2", version: "v2", name: "TV on" })] });
    const one = { id: "a1", name: "Zone audio", parts: { page: { zone: "m" } }, waiting: {}, editing: { id: "c1", page: "zone" } };
    const project = projectOf({ home: ["go"], zone: ["level"] }, { added_collections: [one] });
    act(() => useProjectStore.setState({ project }));
    await press("Being edited. Show it");
    expect(useUIBuilderStore.getState().selectedPageId).toBe("zone");
    await act(async () => { render(<CollectionsTab page={project.ui.pages[1]} />); });
    await press("Save collection");
    expect(edits.saveEdit).toHaveBeenCalledExactlyOnceWith(one);
    fireEvent.click(screen.getAllByRole("button", { name: "More for Zone audio" })[0]);
    await press("Delete");
    expect(screen.getByText(/You are editing it in this project. Saving that later makes a new collection/)).toBeInTheDocument();
  });

  it("deletes one once it is confirmed", async () => {
    api.deleteCollection.mockResolvedValue({});
    await show();
    await press("More for Zone audio");
    await press("Delete");
    expect(api.deleteCollection).not.toHaveBeenCalled();
    expect(screen.getByText(/Projects it was added to keep everything it brought/)).toBeInTheDocument();
    await press("Delete");
    expect(api.deleteCollection).toHaveBeenCalledExactlyOnceWith("c1");
    expect(api.listCollections).toHaveBeenCalledTimes(2);
  });

  it("renames one, and keeps what was typed when that is refused", async () => {
    api.describeCollection.mockRejectedValueOnce(refused(409, { code: "name_taken", detail: "You already have a collection called TV on." }));
    await show();
    await press("More for Zone audio");
    await press("Rename or describe");
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: " TV on " } });
    await press("Save");
    expect(api.describeCollection).toHaveBeenCalledWith("c1", "TV on", "");
    expect(screen.getByText("You already have a collection called TV on.")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveValue(" TV on ");
    api.describeCollection.mockResolvedValueOnce({});
    await press("Save");
    expect(screen.queryByLabelText("Name")).toBeNull();
  });
});

describe("a card's menu", () => {
  const more = () => button("More for Zone audio");
  beforeEach(async () => {
    await show();
    more().focus();
    await press("More for Zone audio");
  });

  it("has the focus while it is open, and closes on a click anywhere else", async () => {
    expect(button("Choose devices, then add")).toHaveFocus();
    fireEvent.pointerDown(more());
    expect(screen.getByRole("menu")).toBeInTheDocument();
    fireEvent.pointerDown(screen.getByPlaceholderText("Search collections..."));
    expect(screen.queryByRole("menu")).toBeNull();
    expect(more()).toHaveFocus();
  });

  it.each(["Rename or describe", "Delete"])("gives the focus back to its button after %s is closed", async (row) => {
    await press(row);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(more()).toHaveFocus();
  });
});

describe("a collection that cannot be used", () => {
  const NEWER = { id: "x", name: "Bar", why: "This was saved in OpenAVC 0.99.0. Update this system to 0.99.0 or later to use it." };

  it("is named with why, and deleted only once that is confirmed", async () => {
    api.deleteCollection.mockResolvedValue({});
    await show({ kept: [], unusable: [NEWER] });
    expect(screen.getByText("Bar cannot be used")).toBeInTheDocument();
    expect(screen.getByText(NEWER.why)).toBeInTheDocument();
    await press("Delete");
    expect(screen.getByRole("alertdialog", { name: "Delete Bar?" })).toBeInTheDocument();
    expect(api.deleteCollection).not.toHaveBeenCalled();
    await act(async () => { fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" })); });
    expect(api.deleteCollection).toHaveBeenCalledExactlyOnceWith("x");
  });

  it("is a collection file when it does not say its name", async () => {
    await show({ kept: [], unusable: [{ ...NEWER, name: "" }] });
    expect(screen.getByText("A collection file cannot be used")).toBeInTheDocument();
  });
});

describe("saving from the tab", () => {
  it("saves what is selected, or the page while nothing is", async () => {
    await show();
    await press("Save this page");
    expect(saving.savePage).toHaveBeenCalledWith(HOME);
    act(() => { useUIBuilderStore.setState({ selectedElementIds: ["go", "mute"] }); });
    await press("Save selection");
    expect(saving.saveControls).toHaveBeenCalledWith(HOME, ["go", "mute"]);
  });

  it("does not offer a page of its own HTML", async () => {
    await show({ page: CUSTOM });
    expect(button("Save this page")).toBeDisabled();
  });
});

describe("opening a file", () => {
  const FILE = new File(["{}"], "Zone audio.json");
  const pick = () => act(async () => { fireEvent.change(screen.getByTestId("collection-file"), { target: { files: [FILE] } }); });

  it("keeps it and lists it", async () => {
    api.openCollectionFile.mockResolvedValue(summary());
    await show({ kept: [] });
    await pick();
    expect(api.openCollectionFile).toHaveBeenCalledExactlyOnceWith(FILE, "");
    expect(said()).toEqual(["Zone audio is in your collections."]);
    expect(api.listCollections).toHaveBeenCalledTimes(2);
  });

  it.each([["Replace it", "replace"], ["Keep both", "keep_both"]])("asks about a name that is taken: %s", async (answer, clash) => {
    api.openCollectionFile.mockRejectedValueOnce(refused(409, { code: "name_taken" })).mockResolvedValueOnce(summary());
    await show();
    await pick();
    await press(answer);
    expect(api.openCollectionFile).toHaveBeenLastCalledWith(FILE, clash);
  });

  it("says why one cannot be opened", async () => {
    api.openCollectionFile.mockRejectedValue(refused(422, { detail: "This is not a collections file." }));
    await show();
    await pick();
    expect(said()).toEqual(["Zone audio.json could not be opened: This is not a collections file."]);
  });
});

const LEVEL = { kind: "control", name: "Level" };
const MUTE = { kind: "control", name: "Mute", why: "It has been changed since it was added." };

describe("what has been added", () => {
  it("is brought into view when it is opened", async () => {
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    await show({ here: [added()] });
    expect(scrolled).not.toHaveBeenCalled();
    await press("Added to this project (1)");
    expect(scrolled).toHaveBeenCalledOnce();
  });

  it("has the one that was added last first", async () => {
    await show({ here: [added(), added({ id: "a2", name: "Later" })] });
    await press("Added to this project (2)");
    expect(screen.getByText("Later").compareDocumentPosition(screen.getAllByText("Zone audio").at(-1)!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("numbers those that nothing else tells apart", async () => {
    await show({ here: [added(), added({ id: "a2" }), added({ id: "a3", pages: ["Bar"] })] });
    await press("Added to this project (3)");
    const lines = ["On Home. Uses East Mixer. 1 of 2 that are alike.", "On Home. Uses East Mixer. 2 of 2 that are alike.", "On Bar. Uses East Mixer."];
    for (const line of lines) expect(screen.getByText(line)).toBeInTheDocument();
  });

  it("lists each by where it is and what it uses, and shows it", async () => {
    await show({ here: [added(), added({ id: "a2", pages: ["Bar"], uses: [] }), added({ id: "a3", driver: "Acme Mixer" })] });
    await press("Added to this project (3)");
    expect(screen.getByText("On Home. Uses East Mixer.")).toBeInTheDocument();
    expect(screen.getByText("On Home. Uses East Mixer. From the Acme Mixer driver.")).toBeInTheDocument();
    fireEvent.click(screen.getByText("On Bar."));
    expect(changes.showAdded).toHaveBeenCalledWith(expect.objectContaining({ id: "a2" }));
  });

  it("reads the list again when the project changes, and not where nothing was added", async () => {
    await show();
    await act(async () => { useProjectStore.setState({ revision: "r2" }); });
    expect(api.listAddedCollections).not.toHaveBeenCalled();
    api.listAddedCollections.mockResolvedValue(listed([added()]));
    await act(async () => { useProjectStore.setState({ project: projectOf({ home: ["go"] }, HAS_ADDED) }); });
    await act(async () => { useProjectStore.setState({ revision: "r3" }); });
    expect(api.listAddedCollections).toHaveBeenCalledTimes(2);
    // Taken out again, the last of them is off the list.
    api.listAddedCollections.mockResolvedValue(listed([]));
    await act(async () => { useProjectStore.setState({ project: projectOf({ home: ["go"] }), revision: "r4" }); });
    expect(screen.queryByRole("button", { name: /Added to this project/ })).toBeNull();
  });

  it("shows what goes and what stays before removing", async () => {
    changes.planRemoval.mockResolvedValue({ goes: [{ kind: "macro", name: "Start" }, LEVEL], stays: [MUTE] });
    changes.removeAdded.mockResolvedValueOnce("The project was just changed somewhere else, so nothing was removed. Try again.").mockResolvedValueOnce(null);
    await show({ here: [added()] });
    await press("Added to this project (1)");
    await press("Remove");
    const dialog = within(screen.getByRole("dialog", { name: "Remove Zone audio" }));
    expect(dialog.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Level", "Start", "MuteIt has been changed since it was added."]);
    expect(changes.removeAdded).not.toHaveBeenCalled();
    const remove = () => act(async () => { fireEvent.click(dialog.getByRole("button", { name: "Remove" })); });
    await remove();
    expect(dialog.getByText(/nothing was removed/)).toBeInTheDocument();
    await remove();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("removes what was changed since too, when that is asked for", async () => {
    const all = [LEVEL, { kind: "control", name: "Mute" }];
    changes.planRemoval.mockImplementation(async (_id, too) => (too ? { goes: all, stays: [], changed: 1 } : { goes: [LEVEL], stays: [MUTE], changed: 1 }));
    changes.removeAdded.mockResolvedValue(null);
    await show({ here: [added()] });
    await press("Added to this project (1)");
    await press("Remove");
    const dialog = within(screen.getByRole("dialog", { name: "Remove Zone audio" }));
    await act(async () => { fireEvent.click(dialog.getByRole("checkbox", { name: "Also remove what was changed since it was added" })); });
    expect(dialog.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Level", "Mute"]);
    await act(async () => { fireEvent.click(dialog.getByRole("button", { name: "Remove" })); });
    expect(changes.removeAdded).toHaveBeenCalledExactlyOnceWith(added(), true);
  });

  it("does not offer that where nothing was changed", async () => {
    changes.planRemoval.mockResolvedValue({ goes: [LEVEL], stays: [], changed: 0 });
    await show({ here: [added()] });
    await press("Added to this project (1)");
    await press("Remove");
    expect(screen.queryByRole("checkbox")).toBeNull();
  });
});

describe("what is left to do", () => {
  const problem = (name: string, note = "Bar Amp has no Set Mute. Choose another command for it.") => leftToDo(name, { note });
  const left = () => within(screen.getByTestId("left-to-do"));
  const connecting = () => within(screen.getByRole("dialog", { name: "Connect Zone audio" }));
  async function showWithWindows(here: ReturnType<typeof added>[]) {
    api.listCollections.mockResolvedValue({ collections: [summary()], unusable: [], drivers: [] });
    api.listAddedCollections.mockResolvedValue(listed(here));
    useCollectionsStore.setState({ addedOpen: true });
    useProjectStore.setState({ project: projectOf({ home: ["go"] }, HAS_ADDED) });
    await act(async () => { render(<><Tab page={HOME} /><CollectionDialogs /></>); });
  }

  it("is one line under the collections, which opens the list with it", async () => {
    await show({ here: [added({ problems: [problem("Mute"), problem("Mic")] }), added({ id: "a2" })] });
    expect(screen.queryByTestId("left-to-do")).toBeNull();
    const line = button("! 2 things left to do");
    expect(button("Add").compareDocumentPosition(line)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    fireEvent.click(line);
    expect(left().getByRole("button", { name: "Mic" })).toBeInTheDocument();
    expect(screen.queryByText(/things left to do/)).toBeNull();
    expect(button("Added to this project (2)")).toHaveAttribute("aria-expanded", "true");
  });

  it("is not there while nothing is", async () => {
    await show({ here: [added()] });
    expect(screen.queryByText(/left to do/)).toBeNull();
    await press("Added to this project (1)");
    expect(screen.queryByTestId("left-to-do")).toBeNull();
  });

  it("says the same of several controls once, and shows the one that is pressed", async () => {
    await show({ here: [added({ problems: [problem("Mute"), problem("Unmute"), problem("Mic", "Bar Amp has no Gain to show.")] })] });
    await press("Added to this project (1)");
    expect(left().getAllByText(/has no Set Mute/)).toHaveLength(1);
    fireEvent.click(left().getByRole("button", { name: "Unmute" }));
    expect(changes.showPart).toHaveBeenCalledExactlyOnceWith(problem("Unmute"));
    // What does not work goes off the list when it is put right, not before.
    expect(left().queryByRole("button", { name: "Checked" })).toBeNull();
  });

  it("takes what a person has looked at off the list", async () => {
    const [level, zone] = [problem("Level", "Sends 0 to 100."), leftToDo("Zone 02", { note: "Kept as saved.", kind: "", id: "", controls: [] })];
    await show({ here: [added({ to_check: [level, zone] })] });
    await press("Added to this project (1)");
    expect(left().queryByRole("button", { name: "Zone 02" })).toBeNull();
    fireEvent.click(left().getAllByRole("button", { name: "Checked" })[0]);
    expect(changes.markChecked).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: "a1" }), [level]);
  });

  it("lists all a device has in a matrix of examples, once it has said what that is", async () => {
    const routes = leftToDo("Routes", { note: "These rows are examples.", list: true });
    await show({ here: [added({ to_check: [routes] })] });
    await press("Added to this project (1)");
    fireEvent.click(left().getByRole("button", { name: "List them all" }));
    expect(changes.listAll).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: "a1" }), [routes]);
  });

  it("asks again what is left once a device says of more of what it has", async () => {
    vi.useFakeTimers();
    try {
      await show({ here: [added({ devices: ["mixer"] })] });
      const says = (key: string) => act(async () => { useConnectionStore.getState().applyStateUpdate({ [key]: 1 }); await vi.advanceTimersByTimeAsync(500); });
      await says("device.mixer.power");
      const asked = api.listAddedCollections.mock.calls.length;
      await says("device.other.out.1.input");
      expect(api.listAddedCollections).toHaveBeenCalledTimes(asked);
      for (const _again of [1, 2]) await says("device.mixer.out.2.input");
      expect(api.listAddedCollections).toHaveBeenCalledTimes(asked + 1);
    } finally {
      vi.useRealTimers();
      useConnectionStore.setState({ liveState: {} });
    }
  });

  it("opens a window to connect what is not connected, with what the device picked brings up", async () => {
    const zone = choice({ key: "child:mixer:zone:02", kind: "child", name: "Bar (zone 02)", chosen: "02", options: [{ id: "02", name: "Bar (zone 02)", note: "" }] });
    api.addedCollectionQuestions.mockResolvedValue([choice(), zone]);
    changes.connectAdded.mockResolvedValueOnce("The disk is full.").mockResolvedValueOnce(null);
    await showWithWindows([added({ waiting: [{ ...choice(), controls: [] }], can_connect: true })]);
    expect(left().getByRole("listitem")).toHaveTextContent("House Mixer (Acme Mixer)");
    await press("Connect…");
    expect(api.addedCollectionQuestions).toHaveBeenCalledWith("a1", {});
    fireEvent.click(connecting().getByTestId("choice-device:mixer"));
    await act(async () => { fireEvent.click(screen.getByText("East Mixer")); });
    expect(api.addedCollectionQuestions).toHaveBeenLastCalledWith("a1", { "device:mixer": "east" });
    const connect = () => act(async () => { fireEvent.click(connecting().getByRole("button", { name: "Connect" })); });
    await connect();
    expect(changes.connectAdded).toHaveBeenCalledWith("a1", "Zone audio", { "device:mixer": "east", "child:mixer:zone:02": "02" });
    expect(connecting().getByText("The disk is full.")).toBeInTheDocument();
    await connect();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("opens it again for what was left empty on a device that is connected", async () => {
    const amp = choice({ key: "device:bar", name: "Bar Amp", chosen: "bar", ask: false, settled: true, options: [{ id: "bar", name: "Bar Amp", note: "Rival Amp" }] });
    const mute = choice({ key: "do:bar:set_mute", kind: "do", name: "Set Mute", options: [{ id: "mute_on", name: "Mute On", note: "" }] });
    const unmute = { ...mute, key: "do:bar:unmute", name: "Unmute" };
    api.addedCollectionQuestions.mockResolvedValue([amp, mute, unmute]);
    changes.connectAdded.mockResolvedValue(null);
    await showWithWindows([added({ problems: [problem("Mute", "Choose what Set Mute does on Bar Amp.")], can_connect: true })]);
    await press("Connect…");
    // The device is said, with nothing to pick, and is not sent.
    expect(connecting().getByText("Rival Amp")).toBeInTheDocument();
    expect(connecting().queryByTestId("choice-device:bar")).toBeNull();
    fireEvent.click(connecting().getByTestId("choice-do:bar:set_mute"));
    await act(async () => { fireEvent.click(screen.getByText("Mute On")); });
    await act(async () => { fireEvent.click(connecting().getByRole("button", { name: "Connect" })); });
    expect(changes.connectAdded).toHaveBeenCalledExactlyOnceWith("a1", "Zone audio", { "do:bar:set_mute": "mute_on", "do:bar:unmute": "" });
  });

  it("says in that window what else is left, which leads to where it is put right", async () => {
    const [level, chosen] = [problem("Level", "Set Gain takes -80 to 0."), leftToDo("Mute", { choose: true })];
    const check = problem("Label", "Look at this.");
    api.addedCollectionQuestions.mockResolvedValue([choice()]);
    await showWithWindows([added({ waiting: [{ ...choice(), controls: [] }], problems: [level, chosen], to_check: [check], can_connect: true })]);
    await press("Connect…");
    const besides = within(connecting().getByTestId("left-besides"));
    expect(besides.getAllByTitle("Show it").map((one) => one.textContent)).toEqual(["Level", "Label"]);
    expect(besides.getByRole("button", { name: "Checked" })).toBeInTheDocument();
    fireEvent.click(besides.getByRole("button", { name: "Level" }));
    expect(changes.showPart).toHaveBeenCalledExactlyOnceWith(level);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("has nothing to connect where only the control itself can be put right", async () => {
    await show({ here: [added({ problems: [problem("Mute")] })] });
    await press("Added to this project (1)");
    expect(left().queryByRole("button", { name: "Connect…" })).toBeNull();
  });

  it("keeps what was picked when the window is closed, and connects nothing while nothing is picked", async () => {
    api.addedCollectionQuestions.mockResolvedValue([choice()]);
    await showWithWindows([added({ waiting: [{ ...choice(), controls: [] }], can_connect: true })]);
    await press("Connect…");
    expect(connecting().getByRole("button", { name: "Connect" })).toBeDisabled();
    fireEvent.click(connecting().getByTestId("choice-device:mixer"));
    await act(async () => { fireEvent.click(screen.getByText("West Mixer")); });
    await press("Cancel");
    await press("Connect…");
    expect(connecting().getByTestId("choice-device:mixer")).toHaveTextContent("West Mixer");
  });

  it("says what to do when the project has nothing to connect to", async () => {
    const none = choice({ options: [] });
    api.addedCollectionQuestions.mockResolvedValue([none]);
    await showWithWindows([added({ waiting: [{ ...none, controls: [] }], can_connect: true })]);
    await press("Connect…");
    expect(connecting().getByText(/Add one in Devices, then connect it here/)).toBeInTheDocument();
  });
});
