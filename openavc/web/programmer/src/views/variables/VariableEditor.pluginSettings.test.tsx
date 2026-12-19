import { describe, it, expect, vi, beforeEach } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";

// A plugin's settings can read a variable (a message bridge's row, a control
// surface's key), and only the platform can read them. Delete Unused swept a
// variable only a plugin read, and the delete warning and Used By never named
// the plugin. They read the plugins' saved settings now, and say so when those
// could not be checked.

const mocks = vi.hoisted(() => ({
  pluginReferences: vi.fn(),
}));

vi.mock("../../api/pluginReferences", () => ({ pluginReferences: mocks.pluginReferences }));
vi.mock("../../api/restClient", () => ({ getScriptReferences: vi.fn(async () => []) }));
vi.mock("../../api/stateClient", () => ({ setStateValue: vi.fn() }));
vi.mock("../../store/connectionStore", () => ({
  useConnectionStore: (selector: (s: unknown) => unknown) => selector({ liveState: {} }),
}));

import { useProjectStore } from "../../store/projectStore";
import { VariablesSubTab } from "./VariableEditor";

const BRIDGE_ROW = {
  plugin_id: "acme_bridge", plugin_name: "Acme Bridge", type: "state_key",
  value: "var.room_mode", place: "Outbound, row 1, State Key", field: "outbound[0].state_key",
};

function start() {
  useProjectStore.setState({
    project: {
      project: { id: "p", name: "P" },
      devices: [], macros: [], monitors: [], scripts: [],
      variables: [
        { id: "room_mode", type: "string", default: "", label: "Room Mode" },
        { id: "spare", type: "string", default: "", label: "Spare" },
      ],
      plugins: { acme_bridge: { enabled: true, config: {} } },
      ui: { pages: [], master_elements: [], settings: {} },
    } as never,
    debouncedSave: vi.fn(),
  } as never);
  render(<VariablesSubTab />);
}

async function deleteUnused() {
  await act(async () => { window.dispatchEvent(new CustomEvent("openavc:delete-unused-vars")); });
  return screen.getByRole("alertdialog");
}

describe("a variable only a plugin's settings read", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.pluginReferences.mockResolvedValue([BRIDGE_ROW]);
  });

  it("is not offered by Delete Unused", async () => {
    start();
    const dialog = await deleteUnused();
    expect(within(dialog).getByText("var.spare")).toBeTruthy();
    expect(within(dialog).queryByText("var.room_mode")).toBeNull();
  });

  it("is listed under Used By, with the plugin and the place", async () => {
    start();
    fireEvent.click((await screen.findAllByText("Room Mode"))[0]);
    expect(await screen.findByText("Acme Bridge")).toBeTruthy();
    expect(screen.getByText("Outbound, row 1, State Key")).toBeTruthy();
  });

  it("is named in the delete warning", async () => {
    start();
    fireEvent.click((await screen.findAllByText("Room Mode"))[0]);
    await screen.findByText("Acme Bridge");
    await act(async () => { fireEvent.click(screen.getAllByTitle("Delete variable")[0]); });
    expect(within(screen.getByRole("alertdialog")).getByText("Acme Bridge: Outbound, row 1, State Key")).toBeTruthy();
  });
});

describe("the delete warning, while the plugins' settings are on their way", () => {
  it("opens at once, says it is checking them, then names the plugin", async () => {
    vi.clearAllMocks();
    let answer: (settings: unknown) => void = () => {};
    mocks.pluginReferences.mockResolvedValueOnce([BRIDGE_ROW]);
    start();
    fireEvent.click((await screen.findAllByText("Room Mode"))[0]);
    await screen.findByText("Acme Bridge");
    mocks.pluginReferences.mockReturnValueOnce(new Promise((resolve) => { answer = resolve; }));
    fireEvent.click(screen.getAllByTitle("Delete variable")[0]);
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByText("Checking plugin settings...")).toBeTruthy();
    await act(async () => { answer([BRIDGE_ROW]); });
    expect(within(dialog).getByText("Acme Bridge: Outbound, row 1, State Key")).toBeTruthy();
    expect(within(dialog).queryByText("Checking plugin settings...")).toBeNull();
  });
});

describe("renaming a variable a plugin's settings read", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.pluginReferences.mockResolvedValue([BRIDGE_ROW]);
  });

  it("lists the plugin setting and says it is not changed by the rename", async () => {
    start();
    fireEvent.click((await screen.findAllByText("Room Mode"))[0]);
    await screen.findByText("Acme Bridge");
    fireEvent.click(screen.getByTitle("Rename variable (updates all references)"));
    expect(screen.getByText("Acme Bridge: Outbound, row 1, State Key")).toBeTruthy();
    expect(screen.getByText("Plugin settings must be updated manually.")).toBeTruthy();
  });
});

describe("when the plugins' settings could not be checked", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.pluginReferences.mockResolvedValue(undefined);
  });

  it("Delete Unused deletes nothing and says why", async () => {
    start();
    const dialog = await deleteUnused();
    expect(within(dialog).getByText("Plugin settings could not be checked, so nothing was deleted. Try again in a moment.")).toBeTruthy();
    expect(within(dialog).queryByText("var.spare")).toBeNull();
    expect(within(dialog).queryByRole("button", { name: /Delete/ })).toBeNull();
  });

  it("the delete warning says so", async () => {
    start();
    fireEvent.click((await screen.findAllByText("Room Mode"))[0]);
    await act(async () => { fireEvent.click(screen.getAllByTitle("Delete variable")[0]); });
    expect(within(screen.getByRole("alertdialog")).getByText("Could not check plugin settings.")).toBeTruthy();
  });
});
