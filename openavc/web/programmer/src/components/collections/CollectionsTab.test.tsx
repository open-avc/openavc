import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { UnusableCollection } from "../../api/collectionsClient";
import type { UIPage } from "../../api/types";
import { added, choice, projectOf, refused, summary } from "../../test/collectionFixtures";

// The Collections tab: what it says before there is anything on it, finding
// and adding one, opening a file, what is not connected, and removing.

const { api, changes, saving } = vi.hoisted(() => ({
  api: {
    listCollections: vi.fn(), getCollection: vi.fn(), listAddedCollections: vi.fn(), openCollectionFile: vi.fn(),
    deleteCollection: vi.fn(), describeCollection: vi.fn(), downloadCollection: vi.fn(),
    addedCollectionWaiting: vi.fn(),
  },
  changes: { addCollection: vi.fn(), connectAdded: vi.fn(), removeAdded: vi.fn(), showAdded: vi.fn(), planRemoval: vi.fn() },
  saving: { saveControls: vi.fn(), savePage: vi.fn() },
}));
vi.mock("../../api/collectionsClient", () => api);
vi.mock("../../store/collectionChanges", () => changes);
vi.mock("./startSaving", () => saving);
vi.mock("./CollectionPicture", () => ({ CollectionPicture: () => null }));

import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { useToastStore } from "../../store/toastStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { CollectionsTab } from "./CollectionsTab";

const HOME = projectOf({ home: ["go", "mute"] }).ui.pages[0];
const CUSTOM = { ...HOME, render_mode: "custom", custom_file: "own.html" } as unknown as UIPage;
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const said = () => useToastStore.getState().toasts.map((t) => t.message);
const press = async (name: string | RegExp) => { await act(async () => { fireEvent.click(button(name)); }); };

async function show({ kept = [summary()], unusable = [] as UnusableCollection[], here = [] as ReturnType<typeof added>[], page = HOME as UIPage | null } = {}) {
  api.listCollections.mockResolvedValue({ collections: kept, unusable });
  api.listAddedCollections.mockResolvedValue(here);
  await act(async () => { render(<CollectionsTab page={page} />); });
}

beforeEach(() => {
  for (const fn of [...Object.values(api), ...Object.values(changes), ...Object.values(saving)]) fn.mockReset();
  api.getCollection.mockResolvedValue({ ...summary(), pages: [], images: {}, scripts: {}, runs: {} });
  useCollectionsStore.setState({ collections: [], unusable: [], loaded: false, error: null, contents: {}, added: [] });
  useUIBuilderStore.setState({ selectedElementIds: [], undoStack: [] });
  useProjectStore.setState({ project: projectOf({ home: ["go"] }), revision: "r1" });
  useToastStore.setState({ toasts: [] });
});

describe("the collections kept here", () => {
  it("says what a collection is and how to make one while there are none", async () => {
    await show({ kept: [] });
    expect(screen.getByText(/select controls on the page and choose Save selection/)).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Search collections...")).toBeNull();
  });

  it("says why the list cannot be read, and not that there are none", async () => {
    api.listCollections.mockRejectedValue(refused(500, { detail: "The folder cannot be read." }));
    api.listAddedCollections.mockResolvedValue([]);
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
    expect(screen.getByText("For Acme Mixer")).toBeInTheDocument();
  });

  it("adds one to the page that is open", async () => {
    await show();
    await press("Add");
    expect(changes.addCollection).toHaveBeenCalledExactlyOnceWith(summary(), { page: "home", container: "" });
  });

  it.each([
    ["a page of its own HTML", CUSTOM, /Open another page to add this/],
    ["no page", null, /Add a page first/],
  ])("refuses controls with %s open, saying what to do, and still adds a macro", async (_what, page, why) => {
    const counts = { control: 0, page: 0, macro: 1, script: 0, variable: 0, image: 0 };
    await show({ kept: [summary(), summary({ id: "c2", version: "v2", name: "Start", counts })], page });
    const [controls, macro] = screen.getAllByRole("button", { name: "Add" });
    expect(controls).toBeDisabled();
    expect(controls).toHaveAttribute("title", expect.stringMatching(why));
    expect(macro).toBeEnabled();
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
    expect(button("Rename or describe")).toHaveFocus();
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

describe("what has been added", () => {
  it("lists each by where it is and what it uses, and shows it", async () => {
    await show({ here: [added(), added({ id: "a2", pages: ["Bar"], uses: [] })] });
    await press("Added to this project (2)");
    expect(screen.getByText("On Home. Uses East Mixer.")).toBeInTheDocument();
    fireEvent.click(screen.getByText("On Bar."));
    expect(changes.showAdded).toHaveBeenCalledWith(expect.objectContaining({ id: "a2" }));
  });

  it("reads the list again when the project changes", async () => {
    await show();
    await act(async () => { useProjectStore.setState({ revision: "r2" }); });
    expect(api.listAddedCollections).toHaveBeenCalledTimes(2);
  });

  it("shows what goes and what stays before removing", async () => {
    changes.planRemoval.mockResolvedValue({ goes: ["Level"], stays: [{ name: "Mute", why: "It has been changed since it was added." }] });
    changes.removeAdded.mockResolvedValueOnce("The project was just changed somewhere else, so nothing was removed. Try again.").mockResolvedValueOnce(null);
    await show({ here: [added()] });
    await press("Added to this project (1)");
    await press("Remove");
    const dialog = within(screen.getByRole("dialog", { name: "Remove Zone audio" }));
    expect(dialog.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Level", "Mute It has been changed since it was added."]);
    expect(changes.removeAdded).not.toHaveBeenCalled();
    const remove = () => act(async () => { fireEvent.click(dialog.getByRole("button", { name: "Remove" })); });
    await remove();
    expect(dialog.getByText(/nothing was removed/)).toBeInTheDocument();
    await remove();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers a picker for what is not connected, and connects what is picked", async () => {
    const open = added({ waiting: [choice({ ask: false })] });
    const zone = choice({ key: "child:mixer:zone:02", kind: "child", name: "Bar (zone 02)", chosen: "02", options: [{ id: "02", name: "Bar (zone 02)", note: "" }] });
    api.addedCollectionWaiting.mockResolvedValue([choice({ ask: false }), zone]);
    changes.connectAdded.mockResolvedValue(null);
    await show({ here: [open] });
    const waiting = within(screen.getByTestId("not-connected"));
    expect(waiting.getByRole("button", { name: "Connect" })).toBeDisabled();
    fireEvent.click(waiting.getByTestId("choice-device:mixer"));
    await act(async () => { fireEvent.click(screen.getByText("East Mixer")); });
    expect(api.addedCollectionWaiting).toHaveBeenCalledWith("a1", { "device:mixer": "east" });
    // The device chosen brings up the zone it uses, already picked.
    await act(async () => { fireEvent.click(waiting.getByRole("button", { name: "Connect" })); });
    expect(changes.connectAdded).toHaveBeenCalledWith("a1", "Zone audio", { "device:mixer": "east", "child:mixer:zone:02": "02" });
  });

  it("keeps a half made pick when the project is saved, by anyone", async () => {
    const zone = choice({ key: "child:mixer:zone:02", kind: "child", name: "Bar (zone 02)", options: [] });
    api.addedCollectionWaiting.mockResolvedValue([choice({ ask: false }), zone]);
    await show({ here: [added({ waiting: [choice({ ask: false })] })] });
    fireEvent.click(screen.getByTestId("choice-device:mixer"));
    await act(async () => { fireEvent.click(screen.getByText("West Mixer")); });
    api.listAddedCollections.mockResolvedValue([added({ waiting: [choice({ ask: false })] })]);
    await act(async () => { useProjectStore.setState({ revision: "r2" }); });
    expect(screen.getByTestId("choice-device:mixer")).toHaveTextContent("West Mixer");
    expect(screen.getByText("Bar (zone 02)")).toBeInTheDocument();
  });

  it("says before removing that it cannot be undone, and what else cannot be then", async () => {
    changes.planRemoval.mockResolvedValue({ goes: ["Level"], stays: [] });
    useUIBuilderStore.setState({ undoStack: [{ description: "Move", snapshot: {} }] });
    await show({ here: [added()] });
    await press("Added to this project (1)");
    await press("Remove");
    expect(screen.getByText("This cannot be undone. Changes you made before it can no longer be undone either.")).toBeInTheDocument();
  });

  it("says what to do when the project has nothing to connect to", async () => {
    await show({ here: [added({ waiting: [choice({ options: [] })] })] });
    expect(screen.getByText(/Add one in Devices, then connect it here/)).toBeInTheDocument();
  });
});
