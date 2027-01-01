import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { AddedCollection, DriverCollections } from "../../api/collectionsClient";
import type { CommunityDriver, InstalledDriver, ProjectConfig, UIPage } from "../../api/types";
import { added, projectOf, refused, summary } from "../../test/collectionFixtures";

// The collections in the drivers: listed under the drivers this project uses,
// put in and taken out, kept up to date with the driver library, on a device's
// page, and exported with their driver.

const { api, changes, drivers } = vi.hoisted(() => ({
  api: {
    listCollections: vi.fn(), getCollection: vi.fn(), copyCollection: vi.fn(), deleteCollection: vi.fn(), downloadCollection: vi.fn(),
    getDriverCollections: vi.fn(), putBackDriverCollections: vi.fn(), listAddedCollections: vi.fn(),
  },
  changes: { addCollection: vi.fn(), showAdded: vi.fn() },
  drivers: { listInstalledDrivers: vi.fn() },
}));
vi.mock("../../api/collectionsClient", async (orig) => ({ ...(await orig<object>()), ...api }));
vi.mock("../../api/restClient", async (orig) => ({ ...(await orig<object>()), ...drivers }));
vi.mock("../../store/collectionChanges", async (orig) => ({ ...(await orig<object>()), ...changes }));
vi.mock("./CollectionPicture", () => ({ CollectionPicture: () => null }));

import { useCollectionsStore } from "../../store/collectionsStore";
import { useBuilderSidebarStore } from "../../store/builderSidebarStore";
import { useConnectionStore } from "../../store/connectionStore";
import { useDriverBuilderStore } from "../../store/driverBuilderStore";
import { useNavigationStore } from "../../store/navigationStore";
import { useProjectStore } from "../../store/projectStore";
import { useToastStore } from "../../store/toastStore";
import { CollectionsTab } from "./CollectionsTab";
import { DeviceCollections, type DeviceCollectionsProps } from "./DeviceCollections";
import { DriverCollectionsSection } from "./DriverCollectionsSection";
import { HasCollections } from "./HasCollections";
import { useDriverExport } from "./useDriverExport";

const MIXER = { id: "acme_mixer", name: "Acme Mixer" };
const THEIRS = summary({ id: "acme_mixer.d1", name: "Level", version: "d1" });
const inDriver = (over: Partial<DriverCollections> = {}): DriverCollections => ({
  driver: MIXER.id, name: MIXER.name, can_change: true, changed_here: [], collections: [THEIRS], unusable: [], ...over,
});
const installed = (over: Partial<InstalledDriver> = {}): InstalledDriver => ({
  ...MIXER, format: "avcdriver", filename: "acme_mixer.avcdriver", version: "1.0.0", collections_hash: "old", ...over,
});
const inLibrary = (over: Partial<CommunityDriver> = {}) => ({
  ...MIXER, file: "audio/acme_mixer.avcdriver", version: "1.0.0", files: { "audio/acme_mixer_collections.json": "new" }, ...over,
}) as CommunityDriver;
const withDevices = (...of: [string, string][]) => ({
  project: { ...projectOf({ home: ["go"] }), devices: of.map(([name, driver]) => ({ id: name, name, driver })) } as unknown as ProjectConfig,
});
const PAGE = projectOf({ home: ["go"] }).ui.pages[0] as UIPage;

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const press = async (name: string | RegExp) => { await act(async () => { fireEvent.click(button(name)); }); };
const menuOf = async (name: string) => { await press(`More for ${name}`); return screen.getByRole("menu"); };
async function rowsOf(name: string) {
  const rows = within(await menuOf(name)).getAllByRole("button").map((row) => row.textContent?.trim());
  await press(`More for ${name}`);
  return rows;
}
const said = () => useToastStore.getState().toasts.map((toast) => toast.message);

async function show(what: React.ReactNode, { own = [summary()], held = [inDriver()] } = {}) {
  api.listCollections.mockResolvedValue({ collections: own, unusable: [], drivers: held });
  await act(async () => { render(what); });
}

beforeEach(() => {
  localStorage.clear();
  for (const fn of [...Object.values(api), ...Object.values(changes)]) fn.mockReset();
  drivers.listInstalledDrivers.mockResolvedValue([installed()]);
  api.getCollection.mockResolvedValue({ ...summary(), pages: [], images: {}, themes: {}, state: {}, scripts: {}, runs: {} });
  useCollectionsStore.setState({ collections: [], unusable: [], drivers: [], loaded: false, error: null, contents: {}, added: [], cameFrom: "" });
  useProjectStore.setState(withDevices(["East Mixer", "acme_mixer"], ["Screen", "acme_screen"]));
  useDriverBuilderStore.setState({ installedDrivers: [installed()], communityDrivers: [], communityLoaded: true });
  useConnectionStore.setState({ liveState: { "system.version": "1.0.0" } });
  useToastStore.setState({ toasts: [] });
});

describe("on the Collections tab", () => {
  const tab = <CollectionsTab page={PAGE} />;

  it("has them under the driver, with the device they are for, after your own", async () => {
    await show(tab);
    expect(screen.getAllByRole("heading").map((one) => one.textContent)).toEqual(["My collections", "Acme Mixer"]);
    const section = screen.getByRole("region", { name: "Acme Mixer" });
    expect(within(section).getByText("For East Mixer")).toBeInTheDocument();
    fireEvent.click(within(section).getByRole("button", { name: "Add" }));
    expect(changes.addCollection).toHaveBeenCalledWith(THEIRS, { page: "home", container: "" });
  });

  it("does not say who they are for twice, when the device has the driver's name", async () => {
    useProjectStore.setState(withDevices(["Acme Mixer", "acme_mixer"]));
    await show(tab);
    expect(screen.queryByText(/^For /)).toBeNull();
  });

  it("lists a driver once however many devices use it", async () => {
    useProjectStore.setState(withDevices(...["A", "B", "C", "D", "E"].map((name): [string, string] => [name, "acme_mixer"])));
    await show(tab);
    expect(screen.getByText("For A, B, C and 2 more")).toBeInTheDocument();
  });

  it("leaves out those of a driver that nothing in the project uses, and the headings with them", async () => {
    await show(tab, { held: [inDriver({ driver: "rival_mixer", name: "Rival Mixer" })] });
    expect(screen.queryByText("Rival Mixer")).toBeNull();
    expect(screen.queryByText("My collections")).toBeNull();
  });

  it("offers those in the driver library that a driver here is without", async () => {
    useDriverBuilderStore.setState({ communityDrivers: [inLibrary({ collections: ["Level", "Presets"] })] });
    await show(tab, { own: [], held: [] });
    const section = screen.getByRole("region", { name: "Acme Mixer" });
    expect(within(section).getByText("The driver library has 2 collections for this driver: Level, Presets.")).toBeInTheDocument();
    api.getDriverCollections.mockResolvedValue({ stayed: [], problem: "" });
    api.listCollections.mockResolvedValue({ collections: [], unusable: [], drivers: [inDriver()] });
    drivers.listInstalledDrivers.mockResolvedValue([installed({ collections_hash: "new" })]);
    await press("Get them");
    expect(within(section).getByRole("button", { name: "Add" })).toBeInTheDocument();
    expect(within(section).queryByText(/The driver library has/)).toBeNull();
  });

  it("offers nothing from the library for a driver that nothing here uses", async () => {
    useProjectStore.setState(withDevices(["Screen", "acme_screen"]));
    useDriverBuilderStore.setState({ communityDrivers: [inLibrary({ collections: ["Level"] })] });
    await show(tab);
    expect(screen.queryByText("Acme Mixer")).toBeNull();
  });

  it("says how to make your own while only a driver has any", async () => {
    await show(tab, { own: [] });
    expect(screen.getByText(/None yet\. Select controls on the page/)).toBeInTheDocument();
    expect(button("Add")).toBeInTheDocument();
  });

  it("finds one by its driver", async () => {
    await show(tab, { own: [summary({ devices: [] })] });
    fireEvent.change(screen.getByPlaceholderText("Search collections..."), { target: { value: "acme mixer" } });
    expect(screen.getAllByRole("button", { name: /^More for/ })).toHaveLength(1);
  });

  it("offers for each what can be done with it where it is", async () => {
    await show(tab, { held: [inDriver(), inDriver({ driver: "acme_screen", name: "Acme Screen", can_change: false, collections: [{ ...THEIRS, id: "acme_screen.s", name: "Shipped" }] })] });
    const own = ["Choose devices, then add", "Edit", "Rename or describe", "Add to a driver", "Download", "Delete"];
    expect(await rowsOf("Zone audio")).toEqual(own);
    expect(await rowsOf("Level")).toEqual(["Choose devices, then add", "Edit", "Rename or describe", "Save to my collections", "Download", "Remove from the driver"]);
    expect(await rowsOf("Shipped")).toEqual(["Choose devices, then add", "Save to my collections", "Download"]);
  });

  it("says what does not work with the driver any more", async () => {
    await show(tab, { held: [inDriver({ collections: [{ ...THEIRS, misfits: [{ name: "Mute", note: "It has no Mute." }] }] })] });
    expect(screen.getByText("Mute: It has no Mute.")).toBeInTheDocument();
  });

  it("removes one from the driver, saying where from", async () => {
    await show(tab);
    api.deleteCollection.mockResolvedValue(undefined);
    await menuOf("Level");
    await press("Remove from the driver");
    expect(screen.getByText(/It is removed from the Acme Mixer driver on this system/)).toBeInTheDocument();
    await press("Remove");
    expect(api.deleteCollection).toHaveBeenCalledWith("acme_mixer.d1");
  });

  it("saves one as your own, asking about one of the same name", async () => {
    await show(tab);
    api.copyCollection.mockRejectedValueOnce(refused(409, { detail: "Taken.", code: "name_taken" })).mockResolvedValue({ ...THEIRS, name: "Level 2" });
    await menuOf("Level");
    await press("Save to my collections");
    await press("Keep both");
    expect(api.copyCollection.mock.calls).toEqual([["acme_mixer.d1", "", ""], ["acme_mixer.d1", "", "keep_both"]]);
    expect(said()).toEqual(["Level 2 is in your collections."]);
  });
});

describe("putting one in a driver", () => {
  const start = async () => {
    await show(<CollectionsTab page={PAGE} />, { held: [] });
    await menuOf("Zone audio");
    await press("Add to a driver");
  };
  const add = async () => { await act(async () => { fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add" })); }); };
  const picker = () => screen.getByRole("combobox") as HTMLSelectElement;

  it("starts at the driver it was made with, and lists every other", async () => {
    drivers.listInstalledDrivers.mockResolvedValue([installed({ id: "rival", name: "Rival" }), installed()]);
    await start();
    expect(picker().value).toBe("acme_mixer");
    expect([...picker().options].map((option) => option.text)).toEqual(["Acme Mixer", "Rival"]);
    api.copyCollection.mockResolvedValue(summary());
    await add();
    expect(api.copyCollection).toHaveBeenCalledWith("c1", "acme_mixer", "");
    expect(said()).toEqual(["Zone audio is in Acme Mixer."]);
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("offers the driver it was made with when that came with OpenAVC, which says what to do", async () => {
    drivers.listInstalledDrivers.mockResolvedValue([]);
    await start();
    expect(picker().value).toBe("acme_mixer");
    api.copyCollection.mockRejectedValue(refused(409, { detail: "Customize a copy of it first.", code: "cannot_change" }));
    await add();
    expect(screen.getByRole("alert")).toHaveTextContent("Customize a copy of it first.");
  });

  it("says what does not fit, until another driver is chosen", async () => {
    drivers.listInstalledDrivers.mockResolvedValue([installed({ id: "rival", name: "Rival" }), installed()]);
    await start();
    api.copyCollection.mockRejectedValue(refused(422, { detail: "It cannot be in Acme Mixer.", code: "not_for_driver", others: [{ name: "Mute", note: "It uses Screen." }] }));
    await add();
    expect(screen.getByRole("alert")).toHaveTextContent("It cannot be in Acme Mixer.Mute: It uses Screen.");
    expect(within(screen.getByRole("dialog")).getByRole("button", { name: "Add" })).toBeDisabled();
    fireEvent.change(picker(), { target: { value: "rival" } });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("asks about one of the same name in the same window", async () => {
    await start();
    api.copyCollection.mockRejectedValueOnce(refused(409, { detail: "Taken.", code: "name_taken" })).mockResolvedValue(summary());
    await add();
    await press("Replace it");
    expect(api.copyCollection).toHaveBeenLastCalledWith("c1", "acme_mixer", "replace");
  });

  it("starts from the driver too, with those made with it first", async () => {
    await show(<DriverCollectionsSection driver={MIXER} installed={installed()} />, { own: [summary({ id: "z", name: "Lights", devices: [] }), summary()] });
    await press("Add a collection to this driver");
    expect([...picker().options].map((option) => option.text)).toEqual(["Zone audio", "Lights"]);
    api.copyCollection.mockResolvedValue(summary());
    await add();
    expect(api.copyCollection).toHaveBeenCalledWith("c1", "acme_mixer", "");
  });

  it("says how to make one when there are none of your own", async () => {
    await show(<DriverCollectionsSection driver={MIXER} installed={installed()} />, { own: [] });
    await press("Add a collection to this driver");
    expect(screen.getByText(/You have no collections of your own yet/)).toBeInTheDocument();
    expect(within(screen.getByRole("dialog")).getByRole("button", { name: "Add" })).toBeDisabled();
  });
});

describe("in Browse Community", () => {
  const COMES_WITH = inLibrary({ collections: ["Level"] });

  it.each([
    ["to get, when the driver is here without them", [installed()], 1],
    ["and no more, when they are here", [installed({ collections_hash: "new" })], 0],
    ["and no more, when the driver is not installed", [], 0],
  ])("names those a driver comes with, %s", async (_when, here, offers) => {
    useDriverBuilderStore.setState({ installedDrivers: here, communityDrivers: [COMES_WITH] });
    const open = vi.fn();
    await show(<div onClick={open}><HasCollections driver={COMES_WITH} /></div>);
    expect(screen.getByText(/Comes with a collection: Level/)).toBeInTheDocument();
    expect(screen.queryAllByRole("button", { name: "Get it" })).toHaveLength(offers);
    if (offers) await press("Get it");
    expect(api.getDriverCollections).toHaveBeenCalledTimes(offers);
    expect(open).not.toHaveBeenCalled();
  });
});

describe("on the driver's page", () => {
  const section = <DriverCollectionsSection driver={MIXER} installed={installed()} />;

  it("has nothing for a driver that came with OpenAVC and has none", async () => {
    await show(<DriverCollectionsSection driver={MIXER} installed={null} />, { held: [] });
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("offers what the library has now, for the version that is here", async () => {
    useDriverBuilderStore.setState({ communityDrivers: [inLibrary()] });
    await show(section);
    expect(screen.getByText("The driver library has new or changed collections for this driver.")).toBeInTheDocument();
    api.getDriverCollections.mockResolvedValue({ stayed: ["Level"], problem: "", new: [] });
    await press("Get them");
    expect(api.getDriverCollections).toHaveBeenCalledWith("acme_mixer", expect.stringMatching(/main\/audio\/acme_mixer\.avcdriver$/));
    expect(said()[0]).toMatch(/^You changed Level, so yours was kept\. To have the one Acme Mixer came with instead/);
  });

  it.each([
    ["it is what is here", { files: { "audio/acme_mixer_collections.json": "old" } }],
    ["the driver has an update, which brings them", { version: "1.1.0" }],
    ["it has none", { files: {} }],
    ["it needs a newer OpenAVC", { min_platform_version: "2.0.0" }],
  ])("offers nothing when %s", async (_why, over) => {
    useDriverBuilderStore.setState({ communityDrivers: [inLibrary(over)] });
    await show(section);
    expect(screen.queryByRole("button", { name: "Get them" })).toBeNull();
  });

  it.each([
    ["every one", section, "Use the ones it came with", ["Level", "Mute"], undefined, "The collections Acme Mixer came with are back."],
    ["the only one", section, "Use the one it came with", ["Level"], undefined, "Level is the one Acme Mixer came with again."],
    ["one from its menu", section, "Use the one it came with", ["Level", "Mute"], THEIRS.id, "Level is the one Acme Mixer came with again."],
  ])("puts back %s that was changed here, once that is confirmed", async (_which, page, says, changed, one, done) => {
    await show(page, { held: [inDriver({ changed_here: changed, collections: [{ ...THEIRS, changed_here: true }] })] });
    expect(screen.getByText(`You changed or removed ${changed.join(", ")}.`)).toBeInTheDocument();
    expect(screen.getByText(/^Changed on this system/)).toBeInTheDocument();
    api.putBackDriverCollections.mockResolvedValue({ stayed: [], problem: "", new: one || changed.length === 1 ? ["Level"] : changed });
    if (one) await menuOf("Level");
    await press(says);
    expect(api.putBackDriverCollections).not.toHaveBeenCalled();
    const asked = screen.getByRole("alertdialog");
    expect(asked).toHaveTextContent(one || changed.length === 1 ? "Level is put back as Acme Mixer came with it" : "Level, Mute are put back as Acme Mixer came with them");
    await act(async () => { fireEvent.click(within(asked).getByRole("button", { name: says })); });
    expect(api.putBackDriverCollections).toHaveBeenCalledExactlyOnceWith("acme_mixer", one);
    expect(said()).toEqual([done]);
  });

  it("offers to put back none that is as it came", async () => {
    await show(section);
    expect(await rowsOf("Level")).not.toContain("Use the one it came with");
    expect(screen.queryByText(/You changed or removed/)).toBeNull();
  });

  it("takes the message that yours was kept away once it is not", async () => {
    useDriverBuilderStore.setState({ communityDrivers: [inLibrary()] });
    await show(section, { held: [inDriver({ changed_here: ["Level"] })] });
    api.getDriverCollections.mockResolvedValue({ stayed: ["Level"], problem: "", new: [] });
    await press("Get them");
    api.putBackDriverCollections.mockResolvedValue({ stayed: [], problem: "", new: ["Level"] });
    await press("Use the one it came with");
    await act(async () => { fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Use the one it came with" })); });
    expect(said()).toEqual(["Level is the one Acme Mixer came with again."]);
  });

  it("goes to where they are added to a page, once a device here is on the driver", async () => {
    await show(section);
    await press("Show them there");
    expect(useBuilderSidebarStore.getState().tab).toBe("collections");
    cleanup();
    useProjectStore.setState(withDevices(["Screen", "acme_screen"]));
    await show(section);
    expect(screen.queryByRole("button", { name: "Show them there" })).toBeNull();
    expect(screen.getByText(/^Once a device in this project uses this driver/)).toBeInTheDocument();
  });

  it("does not offer to delete a damaged file of a driver that came with OpenAVC", async () => {
    await show(<DriverCollectionsSection driver={MIXER} installed={null} />, { held: [inDriver({ can_change: false, unusable: [{ id: "acme_mixer.", name: "", why: "It is damaged." }] })] });
    expect(screen.getByText("It is damaged.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });
});

describe("on a device's page", () => {
  const controls = (over: Partial<DeviceCollectionsProps> = {}) => <DeviceCollections driverId="acme_mixer" deviceId="East Mixer" {...over} />;
  const WHOLE = summary({
    id: "acme_mixer.d2", name: "Mixer page", description: "Levels and presets.", version: "d2", counts: { ...THEIRS.counts, page: 1, control: 0 },
    devices: [{ ...THEIRS.devices[0], id: "desk" }],
  });
  const withPage = { held: [inDriver({ collections: [THEIRS, WHOLE] })] };
  const ITS = added({ id: "a1", collection: WHOLE.id, devices: ["East Mixer"], parts: { page: ["home"] } });
  const inProject = (...here: AddedCollection[]) => {
    api.listAddedCollections.mockResolvedValue({ added: here, open: [] });
    const { project } = withDevices(["East Mixer", "acme_mixer"]);
    useProjectStore.setState({ project: { ...project, added_collections: here.map(({ id, name, collection }) => ({ id, name, collection, parts: {}, waiting: {} })) } });
  };

  it("says that the driver has some, until it is put away for good", async () => {
    await show(controls());
    expect(screen.getByText(/This driver has a collection of ready-made controls/)).toBeInTheDocument();
    await press("Not now");
    expect(screen.queryByText(/ready-made controls/)).toBeNull();
    cleanup();
    await show(controls());
    expect(screen.queryByText(/ready-made controls/)).toBeNull();
  });

  it("goes to them for that device, until the tab is left", async () => {
    await show(controls());
    await press("Show in the UI Builder");
    expect([useBuilderSidebarStore.getState().tab, useCollectionsStore.getState().cameFrom]).toEqual(["collections", "East Mixer"]);
    const { unmount } = render(<CollectionsTab page={PAGE} />);
    await act(async () => undefined);
    expect(useCollectionsStore.getState().cameFrom).toBe("East Mixer");
    unmount();
    expect(useCollectionsStore.getState().cameFrom).toBe("");
  });

  it("says nothing of a driver that has none", async () => {
    await show(controls({ driverId: "acme_screen", deviceId: "Screen" }));
    expect(screen.queryByText(/ready-made/)).toBeNull();
  });

  it("offers the whole page it has, and adds it for this device", async () => {
    await show(controls(), withPage);
    const offer = within(screen.getByRole("region", { name: "Ready-made page" }));
    expect(offer.getByText("Mixer page")).toBeInTheDocument();
    expect(offer.getByText(/Levels and presets/)).toBeInTheDocument();
    await press("Show all 2 collections in the UI Builder");
    expect(useCollectionsStore.getState().cameFrom).toBe("East Mixer");
    await press("Add this page");
    expect(changes.addCollection).toHaveBeenCalledWith(WHOLE, { page: "", container: "" }, { first: "East Mixer", answers: { "device:desk": "East Mixer" } });
  });

  it("puts the offer away for every device on that driver, and no other", async () => {
    await show(controls(), withPage);
    await press("Not now");
    expect(said()).toEqual(["Hidden here. It stays on the UI Builder's Collections tab."]);
    cleanup();
    await show(controls({ deviceId: "West Mixer" }), withPage);
    expect(screen.queryByRole("region")).toBeNull();
    await show(controls({ driverId: "acme_screen" }), { held: [inDriver({ driver: "acme_screen", collections: [WHOLE] })] });
    expect(screen.getByRole("region", { name: "Ready-made page" })).toBeInTheDocument();
  });

  it("says where the page is once it is in the project, put away or not, and opens it", async () => {
    localStorage.setItem("openavc-collections-note-acme_mixer", "1");
    inProject(ITS);
    await show(controls(), withPage);
    expect(screen.getByText("Its ready-made page is in this project: home.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add this page" })).toBeNull();
    await press("Open page");
    expect(changes.showAdded).toHaveBeenCalledWith(ITS);
    expect(useNavigationStore.getState().activeView).toBe("ui-builder");
  });

  it.each([
    ["it is another device's", added({ ...ITS, devices: ["West Mixer"] })],
    ["its page was deleted", added({ ...ITS, parts: { page: ["gone"] } })],
    ["it is another collection", added({ ...ITS, collection: THEIRS.id })],
  ])("offers it when %s", async (_why, one) => {
    inProject(one);
    await show(controls(), withPage);
    expect(button("Add this page")).toBeEnabled();
  });

  it("offers nothing until it is known whether the page is there", async () => {
    inProject(ITS);
    api.listAddedCollections.mockReturnValue(new Promise(() => undefined));
    await show(controls(), withPage);
    expect(screen.queryByRole("button", { name: "Add this page" })).toBeNull();
  });
});

describe("exporting a driver", () => {
  const save = vi.fn();
  function Export() {
    const { start, asking } = useDriverExport();
    return <><button onClick={() => void start({ id: "acme_mixer", save })}>Go</button>{asking}</>;
  }
  beforeEach(() => { save.mockReset().mockResolvedValue(undefined); });

  it("asks nothing of one with no collections", async () => {
    await show(<Export />, { held: [] });
    await press("Go");
    expect(save).toHaveBeenCalledWith(false);
  });

  it.each([["With its collections", true], ["Driver only", false]])("asks of one that has some: %s", async (answer, withThem) => {
    await show(<Export />);
    await press("Go");
    expect(save).not.toHaveBeenCalled();
    await press(answer);
    expect(save).toHaveBeenCalledWith(withThem);
  });

  it("says why it could not", async () => {
    await show(<Export />, { held: [] });
    save.mockRejectedValue(refused(500, { detail: "The disk is full." }));
    await press("Go");
    expect(said()).toEqual(["Export failed: The disk is full."]);
  });
});
