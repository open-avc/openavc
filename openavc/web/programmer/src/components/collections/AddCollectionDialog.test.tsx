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

import { useCollectionsStore } from "../../store/collectionsStore";
import { AddCollectionDialog } from "./AddCollectionDialog";

const SPOT = { page: "home", container: "" };
const ZONE = choice({
  key: "child:mixer:zone:02", kind: "child", name: "Bar (zone 02)", chosen: "02",
  options: [{ id: "02", name: "Bar (zone 02)", note: "" }, { id: "03", name: "Patio (zone 03)", note: "" }],
});
const add = () => fireEvent.click(screen.getByRole("button", { name: "Add" }));

async function show(over: Partial<PendingAdd>) {
  const pending: PendingAdd = { collection: summary(), spot: SPOT, questions: null, failure: null, ...over };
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
