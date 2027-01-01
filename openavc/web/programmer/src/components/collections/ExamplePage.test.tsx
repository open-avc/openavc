import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import type { CollectionSummary, DriverCollections } from "../../api/collectionsClient";
import type { ProjectConfig } from "../../api/types";
import { projectOf, summary } from "../../test/collectionFixtures";

// The pages a driver comes with, offered where a device on it is added.

const { api, addInTurn } = vi.hoisted(() => ({
  api: { listCollections: vi.fn(), getCollection: vi.fn(), listAddedCollections: vi.fn() },
  addInTurn: vi.fn(),
}));
vi.mock("../../api/collectionsClient", async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock("../../store/collectionChanges", async (orig) => ({ ...(await orig<object>()), addInTurn }));
vi.mock("./CollectionPicture", () => ({ CollectionPicture: () => <i data-testid="picture" /> }));

import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { ExamplePageOffer, useExampleChoice } from "./ExamplePage";

const SET = summary({ id: "acme_mixer.level", name: "Level", version: "s1" });
const PAGE = summary({
  id: "acme_mixer.page", name: "Acme Mixer Example", description: "Levels and presets.", version: "p1", counts: { ...SET.counts, page: 1, control: 0 },
});
const SECOND = { ...PAGE, id: "acme_mixer.other", name: "Presets Example", version: "p2" };
const inDriver = (collections: CollectionSummary[]): DriverCollections => (
  { driver: "acme_mixer", name: "Acme Mixer", can_change: true, changed_here: [], collections, unusable: [] }
);
const DEVICES = [{ id: "east", name: "East", driver: "acme_mixer" }, { id: "tv", name: "TV", driver: "acme_screen" }];
/** What the project keeps of the page once it is added, as the page `id`. */
const record = (id: string, over = {}) => ({ id: "a1", name: PAGE.name, collection: PAGE.id, parts: { page: { [id]: "page" } }, waiting: {}, ...over });
const withProject = (added: unknown[] = []) => useProjectStore.setState({
  project: projectOf({ home: [] }, { devices: DEVICES, added_collections: added } as unknown as Partial<ProjectConfig>),
});
const forEast = (...pages: CollectionSummary[]) => (
  [[pages.map((page) => [page, { page: "", container: "" }, { answers: { "device:mixer": "east" }, opens: true }])]]
);

async function show(what: React.ReactNode, collections = [SET, PAGE]) {
  api.listCollections.mockResolvedValue({ collections: [], unusable: [], drivers: [inDriver(collections)] });
  await act(async () => { render(what); });
}

beforeEach(() => {
  addInTurn.mockReset();
  api.getCollection.mockImplementation(async (id: string) => (
    { ...(id === SECOND.id ? SECOND : PAGE), pages: [], images: {}, themes: {}, state: {}, scripts: {}, runs: {} }
  ));
  useCollectionsStore.setState({ collections: [], unusable: [], drivers: [], contents: {}, busy: null });
  withProject();
});

describe("under the line that says a device was added", () => {
  it("is the driver's page, as a picture, its name, what is on it and one press that adds it for that device", async () => {
    await show(<ExamplePageOffer deviceId="east" />);
    expect(screen.getByTestId("picture")).toBeInTheDocument();
    expect(screen.getByText("Acme Mixer Example")).toBeInTheDocument();
    expect(screen.getByText("Levels and presets.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Add example page" }));
    expect(addInTurn.mock.calls).toEqual(forEast(PAGE));
  });

  it.each([
    ["the driver has none", "tv", [SET, PAGE], []],
    ["the driver only has controls", "east", [SET], []],
    ["it does not work with the driver as it is", "east", [{ ...PAGE, misfits: [{ name: "Mute", note: "It has no Mute." }] }], []],
    ["it is in the project", "east", [PAGE], [record("home")]],
  ])("is nothing when %s", async (_why, device, collections, added) => {
    withProject(added);
    await show(<ExamplePageOffer deviceId={device} />, collections);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it.each([
    ["its page was deleted since", record("gone")],
    ["it is only open to be changed", record("home", { editing: { id: PAGE.id, page: "home" } })],
  ])("is there again when %s", async (_why, added) => {
    withProject([added]);
    await show(<ExamplePageOffer deviceId="east" />);
    expect(screen.getByRole("button", { name: "Add example page" })).toBeEnabled();
  });
});

const tickOn = (page: string) => (
  fireEvent.click(within(screen.getByRole("group", { name: page })).getByRole("checkbox", { name: "Add this page" }))
);

describe("under that line, for a driver with several", () => {
  const add = (name: string) => screen.getByRole("button", { name });

  it("is each of them with a tick, and one press that adds those that are ticked", async () => {
    await show(<ExamplePageOffer deviceId="east" />, [SET, PAGE, SECOND]);
    expect(screen.getAllByTestId("picture")).toHaveLength(2);
    expect(add("Add example page")).toBeDisabled();
    tickOn("Presets Example");
    expect(add("Add example page")).toBeEnabled();
    tickOn("Acme Mixer Example");
    fireEvent.click(add("Add 2 example pages"));
    expect(addInTurn.mock.calls).toEqual(forEast(PAGE, SECOND));
  });

  it("is what is left of them, as one alone, when another is in the project", async () => {
    withProject([record("home")]);
    await show(<ExamplePageOffer deviceId="east" />, [PAGE, SECOND]);
    expect(screen.queryByText("Acme Mixer Example")).toBeNull();
    fireEvent.click(add("Add example page"));
    expect(addInTurn.mock.calls).toEqual(forEast(SECOND));
  });
});

describe("on the form a device is added with", () => {
  function Form({ driver = "acme_mixer" }: { driver?: string }) {
    const { choice, addWanted } = useExampleChoice(driver, false);
    return <>{choice}<button onClick={() => void addWanted("east")}>Saved</button></>;
  }
  const tick = () => fireEvent.click(screen.getByRole("checkbox", { name: "Add this page" }));
  const saved = () => fireEvent.click(screen.getByRole("button", { name: "Saved" }));

  it("is added only when it is ticked, once the device is there, and once", async () => {
    await show(<Form />);
    expect(screen.getByRole("region", { name: "Example page" })).toHaveTextContent("Acme Mixer Example");
    expect(screen.getByRole("checkbox")).not.toBeChecked();
    saved();
    expect(addInTurn).not.toHaveBeenCalled();
    tick();
    saved();
    saved();
    expect(addInTurn.mock.calls).toEqual(forEast(PAGE));
  });

  it("is each of several with a tick of its own", async () => {
    await show(<Form />, [PAGE, SECOND]);
    expect(screen.getByRole("region", { name: "Example pages" })).toBeInTheDocument();
    tickOn("Acme Mixer Example");
    tickOn("Presets Example");
    tickOn("Acme Mixer Example");
    saved();
    expect(addInTurn.mock.calls).toEqual(forEast(SECOND));
  });

  it("is not added for another driver than it was ticked for", async () => {
    api.listCollections.mockResolvedValue({ collections: [], unusable: [], drivers: [inDriver([PAGE])] });
    let form!: ReturnType<typeof render>;
    await act(async () => { form = render(<Form />); });
    tick();
    form.rerender(<Form driver="acme_screen" />);
    expect(screen.queryByRole("checkbox")).toBeNull();
    saved();
    expect(addInTurn).not.toHaveBeenCalled();
  });
});
