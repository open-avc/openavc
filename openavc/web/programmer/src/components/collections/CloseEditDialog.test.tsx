import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ProjectConfig } from "../../api/types";
import { projectOf } from "../../test/collectionFixtures";

// What is asked before a collection that is open is closed.

const { edits } = vi.hoisted(() => ({ edits: { cancelEdit: vi.fn(), saveEdit: vi.fn(), saveEditAsMine: vi.fn() } }));
vi.mock("../../store/collectionEdits", async (orig) => ({ ...(await orig<object>()), ...edits }));

import { useCollectionsStore, type Closing } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { CloseEditDialog } from "./CloseEditDialog";

const DROP: Closing = { id: "a1", name: "Zone audio", look: null, also: [], stays: [] };
const LOOK = { news: [], left_out: [], offers: [], stays: [], changed_since: false };
const LEFT_OUT = { where: "Level", why: "It is a plugin's." };
const NEWS = { where: "Lamp (Rival Lamp)", why: "Adding it asks for both." };
const EXTRA = { kind: "macro", id: "extra", name: "Extra", why: "You made it while this was open." };
const STAYS = { kind: "macro" as const, name: "Zone audio", why: "Go uses it." };

const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const buttons = () => screen.getAllByRole("button").map((button) => button.textContent);

function ask(closing: Partial<Closing>, pages: Record<string, string[]> = { zone: ["level"] }) {
  const editing = { id: "c1", page: "zone", names: { control: { level: "level" } } };
  const added = [{ id: "a1", name: "Zone audio", parts: { page: { zone: "m" } }, waiting: {}, editing }] as ProjectConfig["added_collections"];
  useProjectStore.setState({ project: projectOf(pages, { added_collections: added }) });
  useCollectionsStore.setState({ closing: { ...DROP, ...closing } });
  render(<CloseEditDialog />);
}

beforeEach(() => {
  for (const fn of Object.values(edits)) fn.mockReset();
});

describe("before the changes to one are dropped", () => {
  it("drops them only once that is chosen", () => {
    ask({});
    expect(screen.getByRole("alertdialog")).toHaveTextContent("Drop your changes to Zone audio?The collection stays as it was before you opened it.Keep");
    press("Drop changes");
    expect(edits.cancelEdit).toHaveBeenCalledExactlyOnceWith(DROP, true);
  });

  it("says why it can only be closed once its page is gone", () => {
    ask({}, { home: [] });
    expect(screen.getByText(/The page its controls were on was deleted, so it can only be closed\./)).toBeInTheDocument();
  });

  it("says what stays in the project, and what uses it", () => {
    ask({ stays: [STAYS] });
    expect(screen.getByRole("listitem")).toHaveTextContent("Zone audioGo uses it.");
  });
});

describe("one that is in a driver and does something the driver does not", () => {
  const refused = { why: "It cannot be in Acme Mixer.", places: [{ name: "Mute", note: "It uses Screen." }] };

  it("says what, and is saved as one of your own when that is chosen", () => {
    ask({ refused });
    expect(screen.getByRole("alert")).toHaveTextContent("It cannot be in Acme Mixer.Mute: It uses Screen.");
    press("Save to my collections");
    expect(edits.saveEditAsMine).toHaveBeenCalledExactlyOnceWith({ ...DROP, refused });
  });

  it("says what else there is to know with that still chosen", () => {
    ask({ look: LOOK, asMine: true });
    press("Save collection");
    expect(edits.saveEdit).toHaveBeenCalledExactlyOnceWith(expect.anything(), { look: LOOK, also: [], clash: "", as_mine: true });
  });
});

describe("before one is saved", () => {
  it("says what is not saved with it and what stays in the project", () => {
    const look = { ...LOOK, news: [NEWS], left_out: [LEFT_OUT], stays: [STAYS] };
    ask({ look });
    expect(screen.getAllByRole("listitem").map((line) => line.textContent)).toEqual(["Lamp (Rival Lamp): Adding it asks for both.", "Level: It is a plugin's.", "Zone audioGo uses it."]);
    expect(buttons()).toEqual(["Keep editing", "Save collection"]);
    press("Save collection");
    expect(edits.saveEdit).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: "a1" }), { look, also: [], clash: "" });
  });

  it("offers what could be saved too, and saves what was ticked", () => {
    const look = { ...LOOK, offers: [EXTRA] };
    ask({ look });
    fireEvent.click(screen.getByRole("checkbox", { name: /Extra\s*You made it while this was open\./ }));
    expect(screen.getByRole("checkbox")).toBeChecked();
    press("Save collection");
    expect(edits.saveEdit).toHaveBeenCalledExactlyOnceWith(expect.anything(), { look, also: [["macro", "extra"]], clash: "" });
  });

  it.each([["Save as a new one", "keep_both"], ["Replace it", "replace"]])("asks what to do about one that was changed since: %s", (name, clash) => {
    const look = { ...LOOK, changed_since: true };
    ask({ look });
    expect(screen.getByRole("alert")).toHaveTextContent("Zone audio was changed after you opened it here.");
    expect(buttons()).toEqual(["Keep editing", "Replace it", "Save as a new one"]);
    press(name);
    expect(edits.saveEdit).toHaveBeenCalledExactlyOnceWith(expect.anything(), { look, also: [], clash });
  });
});

it.each([[null], [{ ...LOOK, left_out: [LEFT_OUT] }]])("goes on editing", (look) => {
  ask({ look });
  press("Keep editing");
  expect(useCollectionsStore.getState().closing).toBeNull();
  expect(edits.cancelEdit).not.toHaveBeenCalled();
  expect(edits.saveEdit).not.toHaveBeenCalled();
});
