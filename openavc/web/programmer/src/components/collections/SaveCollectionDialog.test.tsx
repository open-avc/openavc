import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import type { CollectionPreview, PickedParts } from "../../api/collectionsClient";
import type { UIPage } from "../../api/types";
import { preview, refused, summary } from "../../test/collectionFixtures";

// The Save window: a name is all it needs, what is saved with it is worked out by
// the server from the project as saved, and a name that is taken is asked
// about before anything is replaced.

const { api, saveNow } = vi.hoisted(() => ({
  api: { previewCollection: vi.fn(), saveCollection: vi.fn(), listCollections: vi.fn() },
  saveNow: vi.fn(),
}));
vi.mock("../../api/collectionsClient", () => api);
vi.mock("../../store/saveState", () => ({ saveNow }));
vi.mock("./CollectionPicture", () => ({ CollectionPicture: () => <div data-testid="picture" /> }));

import { useToastStore } from "../../store/toastStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { SaveCollectionDialog } from "./SaveCollectionDialog";

const PICKED: PickedParts = { page: "home", controls: ["go"], macros: [], scripts: [], also: [] };
const button = (name: string) => screen.getByRole("button", { name });
const press = async (name: string) => { await act(async () => { fireEvent.click(button(name)); }); };
const nameField = () => screen.getByLabelText("Name");
const type = (value: string) => fireEvent.change(nameField(), { target: { value } });

async function show(found: Partial<CollectionPreview> = {}, name = "") {
  api.previewCollection.mockResolvedValue(preview(found));
  const onClose = vi.fn();
  const saving = { picked: PICKED, name };
  await act(async () => { render(<SaveCollectionDialog saving={saving} onClose={onClose} />); });
  return onClose;
}

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  saveNow.mockReset().mockResolvedValue(true);
  api.saveCollection.mockResolvedValue(summary());
  api.listCollections.mockResolvedValue({ collections: [], unusable: [], drivers: [] });
  useToastStore.setState({ toasts: [] });
});

describe("the name", () => {
  it("starts from what was picked, else from the one device it is for", async () => {
    await show({}, "Go");
    expect(nameField()).toHaveValue("Go");
    document.body.innerHTML = "";
    await show();
    expect(nameField()).toHaveValue("House Mixer controls");
  });

  it("stays when ticking something brings another device", async () => {
    await show({ offers: [{ kind: "macro", id: "start", name: "Start", why: "It runs when Go is pressed." }] });
    const [mixer] = preview().devices;
    api.previewCollection.mockResolvedValue(preview({ devices: [mixer, { ...mixer, id: "tv", name: "TV" }] }));
    await act(async () => { fireEvent.click(screen.getByRole("checkbox")); });
    expect(nameField()).toHaveValue("House Mixer controls");
    expect(button("Save")).toBeEnabled();
  });

  it("is all that has to be filled in", async () => {
    const onClose = await show({ devices: [] });
    expect(button("Save")).toBeDisabled();
    expect(screen.getByText("Give it a name to save it.")).toBeInTheDocument();
    type("  Zone audio ");
    await press("Save");
    expect(api.saveCollection).toHaveBeenCalledExactlyOnceWith({
      picked: PICKED, name: "Zone audio", description: "", devices: {}, fixed: {}, clash: "",
    });
    expect(useToastStore.getState().toasts.map((t) => t.message)).toEqual(["Zone audio was saved to your collections."]);
    expect(onClose).toHaveBeenCalledOnce();
  });

  it.each([["Replace it", "replace"], ["Keep both", "keep_both"]])("asks when it is taken: %s", async (answer, clash) => {
    api.saveCollection.mockRejectedValueOnce(refused(409, { code: "name_taken" }));
    const onClose = await show({}, "Zone audio");
    await press("Save");
    expect(screen.getByRole("alert")).toHaveTextContent("You already have a collection called Zone audio.");
    expect(onClose).not.toHaveBeenCalled();
    await press(answer);
    expect(api.saveCollection.mock.lastCall![0]).toMatchObject({ name: "Zone audio", clash });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("asks no more once another is typed", async () => {
    api.saveCollection.mockRejectedValueOnce(refused(409, { code: "name_taken" }));
    await show({}, "Zone audio");
    await press("Save");
    type("Bar audio");
    expect(screen.queryByRole("alert")).toBeNull();
    await press("Save");
    expect(api.saveCollection.mock.lastCall![0]).toMatchObject({ name: "Bar audio", clash: "" });
  });
});

describe("what is saved with it", () => {
  it("is read from the project as saved, with this tab's edits saved first", async () => {
    saveNow.mockResolvedValue(false);
    await show();
    expect(api.previewCollection).not.toHaveBeenCalled();
    expect(screen.getByText("Your last change to the project is not saved yet. Save it, then try again.")).toBeInTheDocument();
    expect(button("Save")).toBeDisabled();
  });

  it("offers what could come too, and keeps each box in its place when ticked", async () => {
    const offers = [
      { kind: "macro", id: "start", name: "Start", why: "It runs when Go is pressed." },
      { kind: "script", id: "room", name: "room.py", why: "It changes Go." },
    ];
    await show({ offers }, "Go");
    api.previewCollection.mockResolvedValue(preview({ offers: [offers[1]] }));
    const boxes = () => screen.getAllByRole("checkbox").map((box) => [box.parentElement!.textContent, (box as HTMLInputElement).checked]);
    await act(async () => { fireEvent.click(screen.getAllByRole("checkbox")[0]); });
    expect(api.previewCollection.mock.lastCall![0].also).toEqual([["macro", "start"]]);
    expect(boxes()).toEqual([["StartIt runs when Go is pressed.", true], ["room.pyIt changes Go.", false]]);
    await act(async () => { fireEvent.click(screen.getAllByRole("checkbox")[0]); });
    expect(api.previewCollection.mock.lastCall![0].also).toEqual([]);
  });

  it("says what stays behind and why, and shows the control it is on, on a page that is not open", async () => {
    useUIBuilderStore.setState({ selectedPageId: "lobby", selectedElementIds: [] });
    const onClose = await show({ left_out: [{ where: "Go", why: "The image is missing.", control: "go" }] }, "Go");
    expect(screen.getByRole("listitem")).toHaveTextContent("Go: The image is missing.");
    await press("Go");
    expect(onClose).toHaveBeenCalledOnce();
    expect(useUIBuilderStore.getState()).toMatchObject({ selectedPageId: "home", selectedElementIds: ["go"] });
  });

  it("lists everything, and what each device is asked for as, for whoever opens it", async () => {
    const contents = [
      { kind: "macro" as const, id: "start", name: "Start", used_by: ["Go", "Night (step 2)"], without: [] },
      { kind: "script" as const, id: "room", name: "room.py", used_by: ["Go"], without: ["greet"] },
    ];
    await show({ contents }, "Go");
    await press("Also saved with it");
    expect(screen.getAllByRole("listitem").map((line) => line.textContent)).toEqual([
      "StartUsed by Go, Night (step 2)", "room.pyUsed by GoWithout greet, which nothing in this collection runs",
    ]);
    await press("What it asks when it is added");
    fireEvent.change(screen.getByLabelText(/Device name shown when adding \(Acme Mixer\)/), { target: { value: "Bar mixer" } });
    fireEvent.click(screen.getByLabelText("Always use Bar (zone 02), without asking"));
    await press("Save");
    expect(api.saveCollection.mock.lastCall![0]).toMatchObject({ devices: { mixer: "Bar mixer" }, fixed: { mixer: ["zone"] } });
  });

  it("does not name what was picked as saved with it, unless some of that stays behind", async () => {
    const macro = { kind: "macro" as const, id: "start", name: "Start", used_by: [], without: [] };
    const script = { kind: "script" as const, id: "room", name: "room.py", used_by: [], without: ["greet"] };
    api.previewCollection.mockResolvedValue(preview({ contents: [macro, script] }));
    const picked = { page: "", controls: null, macros: ["start"], scripts: ["room"], also: [] };
    await act(async () => { render(<SaveCollectionDialog saving={{ picked, name: "Start" }} onClose={vi.fn()} />); });
    await press("Also saved with it");
    expect(screen.getAllByRole("listitem").map((line) => line.textContent)).toEqual(["room.pyWithout greet, which nothing in this collection runs"]);
  });

  it("says that a page has nothing on it", async () => {
    const page = { id: "home", name: "Home", elements: [] } as unknown as UIPage;
    await show({ pages: [page] }, "Home");
    expect(screen.getByText("There is nothing on this page yet.")).toBeInTheDocument();
  });

  it("says why a zone that always stays the same does", async () => {
    const zone = { type: "zone", names: ["Bar (zone 02)"], fixed: "night.py is written for these." };
    await show({ devices: [{ ...summary().devices[0], children: [zone] }] }, "Go");
    await press("What it asks when it is added");
    const always = screen.getByRole("checkbox", { name: /Always use Bar/ });
    expect(always).toBeChecked();
    expect(always).toBeDisabled();
    expect(always).toHaveAccessibleName(/night\.py is written for these\./);
  });

  it("says what a script keeps as written, without anything being opened", async () => {
    await show({ to_check: [{ name: "night.py", note: "It has zone 02 of Mixer written in it. Check that it is right.", kind: "script", id: "night" }] }, "Go");
    expect(screen.getByRole("listitem")).toHaveTextContent("night.py: It has zone 02 of Mixer written in it. Check that it is right.");
  });

  it("has a picture only when there is something to see", async () => {
    await show({ pages: [] }, "Start");
    expect(screen.queryByTestId("picture")).toBeNull();
    expect(screen.getByText(/2 controls\. Made with Acme Mixer\./)).toBeInTheDocument();
  });
});

it("keeps the window and what was typed when saving fails", async () => {
  api.saveCollection.mockRejectedValue(refused(507, { detail: "The disk is full." }));
  const onClose = await show({}, "Go");
  await press("Save");
  expect(screen.getByText("The disk is full.")).toBeInTheDocument();
  expect(onClose).not.toHaveBeenCalled();
  expect(button("Save")).toBeEnabled();
});
