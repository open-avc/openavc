import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// Present picks a new display's id from its name: a second "Lobby" is
// lobby_2, and a name that is one of its reserved words ("Status") is
// status_2. Add Display sends the name and a blank id unless one was typed,
// and says the id the plugin picked.

const LOBBY = {
  id: "lobby",
  label: "Lobby",
  kind: "browser",
  display_key: "k",
  display_path: "/present/display/lobby?key=k",
  source: "auto",
  showing: "",
  output_state: "idle",
};

vi.mock("../../api/presentClient", () => ({
  listDisplays: vi.fn(),
  getStatus: vi.fn(async () => ({ sources: [], presenters: [], join_url: "", code: "" })),
  getOutputs: vi.fn(async () => ({ supported: false, reason: "", outputs: [] })),
  createDisplay: vi.fn(),
  updateDisplay: vi.fn(async () => ({})),
  deleteDisplay: vi.fn(),
  regenerateKey: vi.fn(),
  regenerateStreamKey: vi.fn(),
  routeDisplay: vi.fn(),
  errorMessage: (e: unknown) => String(e),
}));
vi.mock("../../api/systemClient", () => ({
  getTlsStatus: vi.fn(async () => ({ enabled: true })),
}));
vi.mock("../../store/projectStore", () => ({
  useProjectStore: { getState: () => ({ load: vi.fn(async () => {}) }) },
}));
vi.mock("../../store/toastStore", () => ({ showError: vi.fn(), showSuccess: vi.fn() }));

import * as presentApi from "../../api/presentClient";
import { showSuccess } from "../../store/toastStore";
import { PresentManagementPanel } from "./PresentManagementPanel";

beforeEach(() => {
  vi.mocked(presentApi.listDisplays).mockResolvedValue([{ ...LOBBY }]);
  vi.mocked(presentApi.createDisplay).mockReset();
  vi.mocked(presentApi.updateDisplay).mockClear();
  vi.mocked(showSuccess).mockClear();
});

/** The dialog, once the frame in which it puts focus in its first field has
 *  run: a click into another field before then is undone by that frame, and
 *  what is typed next lands in the first field. */
async function openedDialog() {
  const dialog = screen.getByRole("dialog");
  await new Promise<void>((done) => requestAnimationFrame(() => done()));
  return dialog;
}

async function openAdd(name: string) {
  render(<PresentManagementPanel running />);
  await screen.findByText("lobby");
  await userEvent.click(screen.getByRole("button", { name: /Add Display/ }));
  const dialog = await openedDialog();
  await userEvent.type(within(dialog).getByPlaceholderText("Main Screen"), name);
  return dialog;
}

const added = () => vi.mocked(presentApi.createDisplay).mock.calls[0][0];

describe("Add Display", () => {
  it("sends the name and a blank id, and says the id Present picked", async () => {
    vi.mocked(presentApi.createDisplay).mockResolvedValue({ ...LOBBY, id: "lobby_2" });
    const dialog = await openAdd("Lobby");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add Display" }));
    await waitFor(() => expect(presentApi.createDisplay).toHaveBeenCalledTimes(1));
    expect(added().label).toBe("Lobby");
    expect(added().display_id).toBe("");
    expect(showSuccess).toHaveBeenCalledWith("Display added. Its ID is lobby_2.");
  });

  it("a reserved name is sent as typed, for Present to name", async () => {
    vi.mocked(presentApi.createDisplay).mockResolvedValue({ ...LOBBY, id: "status_2", label: "Status" });
    const dialog = await openAdd("Status");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add Display" }));
    await waitFor(() => expect(presentApi.createDisplay).toHaveBeenCalledTimes(1));
    expect(added().display_id).toBe("");
    expect(showSuccess).toHaveBeenCalledWith("Display added. Its ID is status_2.");
  });

  it("sends an id the integrator typed", async () => {
    vi.mocked(presentApi.createDisplay).mockResolvedValue({ ...LOBBY, id: "lobby_west" });
    const dialog = await openAdd("Lobby");
    const idBox = within(dialog).getByPlaceholderText("Made from the name");
    expect((idBox as HTMLInputElement).value).toBe("");
    await userEvent.type(idBox, "lobby_west");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add Display" }));
    await waitFor(() => expect(presentApi.createDisplay).toHaveBeenCalledTimes(1));
    expect(added().display_id).toBe("lobby_west");
  });
});

describe("Edit Display", () => {
  it("an id box left empty keeps the id, with no warning that it changes", async () => {
    render(<PresentManagementPanel running />);
    await userEvent.click(await screen.findByTitle("Edit"));
    const dialog = await openedDialog();
    const idBox = within(dialog).getByDisplayValue("lobby");
    await userEvent.clear(idBox);
    expect((idBox as HTMLInputElement).placeholder).toBe("lobby");
    expect(within(dialog).queryByText(/Changing the display ID/)).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(presentApi.updateDisplay).toHaveBeenCalledTimes(1));
    expect(vi.mocked(presentApi.updateDisplay).mock.calls[0]).toEqual([
      "lobby",
      { label: "Lobby", display_id: "", kind: "browser", local_output: "" },
    ]);
  });

  it("warns when a new id is typed", async () => {
    render(<PresentManagementPanel running />);
    await userEvent.click(await screen.findByTitle("Edit"));
    const dialog = await openedDialog();
    const idBox = within(dialog).getByDisplayValue("lobby");
    await userEvent.clear(idBox);
    await userEvent.type(idBox, "foyer");
    expect(within(dialog).getByText(/Changing the display ID/)).toBeTruthy();
  });
});
