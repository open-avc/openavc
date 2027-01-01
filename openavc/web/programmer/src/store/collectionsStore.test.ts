import { describe, it, expect, vi, beforeEach } from "vitest";
import type { CollectionContents } from "../api/collectionsClient";
import { added, listed, refused, summary } from "../test/collectionFixtures";

// The collections kept on this system and what has been added, as the tab
// reads them: a list that cannot be read keeps the last one and says why, and
// what a collection holds is read once for each version of it.

const api = vi.hoisted(() => ({ listCollections: vi.fn(), getCollection: vi.fn(), listAddedCollections: vi.fn() }));
vi.mock("../api/collectionsClient", () => api);

import { useCollectionsStore } from "./collectionsStore";

const store = () => useCollectionsStore.getState();
const whole = (version: string) => ({ ...summary({ version }), pages: [], images: {}, themes: {}, state: {}, scripts: {}, runs: {} }) as CollectionContents;

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  useCollectionsStore.setState({ collections: [], unusable: [], drivers: [], loaded: false, error: null, contents: {}, added: [], saving: null });
});

describe("the collections kept here", () => {
  it("keeps the last list and says why when it cannot be read again", async () => {
    api.listCollections.mockResolvedValueOnce({ collections: [summary()], unusable: [{ id: "x", name: "Bar", why: "It is damaged." }], drivers: [] });
    await store().load();
    expect(store()).toMatchObject({ loaded: true, error: null, unusable: [{ id: "x", name: "Bar", why: "It is damaged." }] });
    api.listCollections.mockRejectedValueOnce(refused(500, { detail: "The folder cannot be read." }));
    await store().load();
    expect(store()).toMatchObject({ collections: [summary()], error: "The folder cannot be read." });
  });

  it("reads what one holds once, and forgets the version it was before", async () => {
    api.getCollection.mockResolvedValueOnce(whole("v1"));
    expect(await store().loadContents(summary())).toEqual(whole("v1"));
    expect(await store().loadContents(summary())).toEqual(whole("v1"));
    expect(api.getCollection).toHaveBeenCalledExactlyOnceWith("c1");
    api.listCollections.mockResolvedValue({ collections: [summary({ version: "v2" })], unusable: [], drivers: [] });
    await store().load();
    expect(store().contents).toEqual({});
  });
});

it("keeps the list of what was added while the project cannot be read", async () => {
  api.listAddedCollections.mockResolvedValueOnce(listed([added()])).mockRejectedValueOnce(new TypeError("Failed to fetch"));
  await store().loadAdded();
  await store().loadAdded();
  expect(store().added).toEqual([added()]);
});

it("keeps the last list of what was added that was asked for, whichever answer comes first", async () => {
  let answerFirst!: (list: ReturnType<typeof listed>) => void;
  api.listAddedCollections
    .mockReturnValueOnce(new Promise((resolve) => { answerFirst = resolve; }))
    .mockResolvedValueOnce(listed([added({ name: "Now" })]));
  const first = store().loadAdded();
  await store().loadAdded();
  answerFirst(listed([added({ name: "Before" })]));
  await first;
  expect(store().added.map((one) => one.name)).toEqual(["Now"]);
});

it("starts saving with nothing else picked", () => {
  store().startSaving({ macros: ["start"] }, "Start");
  expect(store().saving).toEqual({ picked: { page: "", controls: null, macros: ["start"], scripts: [], also: [] }, name: "Start" });
});
