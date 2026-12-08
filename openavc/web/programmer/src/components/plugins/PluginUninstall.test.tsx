import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// The Uninstall control, on a plugin's page and on its Browse card. Whether
// the plugin may be uninstalled is the server's answer, which the lists carry
// as `uninstall_refusal`: the control is held back by that sentence and says
// it, a plugin that is part of the system has no Uninstall, and the confirm
// step uninstalls with or without the plugin's data.

const ENABLED = "Plugin 'acme_widget' is currently enabled in the project. Disable it before uninstalling.";
const IN_USE =
  "Hall Display uses a driver that is part of this plugin. Open the device and choose another driver, or delete it, first.";
const PART_OF_SYSTEM = "This plugin is part of this system and cannot be uninstalled. Disable it to stop it.";

const mocks = vi.hoisted(() => ({
  uninstall: vi.fn(async (_id: string, _options?: { removeData?: boolean }) => undefined),
  dataInfo: vi.fn(async (id: string) => ({ plugin_id: id, exists: true, size_bytes: 2048 })),
  listPlugins: vi.fn(async () => []),
  listInstalled: vi.fn(async () => ({ plugins: [] })),
}));

vi.mock("../../api/restClient", () => ({
  uninstallPlugin: mocks.uninstall,
  getPluginDataInfo: mocks.dataInfo,
  listPlugins: mocks.listPlugins,
  listInstalledPlugins: mocks.listInstalled,
  getPluginExtensions: vi.fn(async () => ({
    views: [], device_panels: [], status_cards: [], context_actions: [], panel_elements: [],
  })),
}));
vi.mock("../../store/projectStore", () => ({
  useProjectStore: Object.assign(
    (selector: (s: unknown) => unknown) => selector({ project: null }),
    { getState: () => ({ load: vi.fn(async () => {}) }) },
  ),
}));

import { CardUninstall, PluginUninstall } from "./PluginUninstall";

type Props = Parameters<typeof PluginUninstall>[0];

function control(props: Partial<Props> = {}) {
  const onError = vi.fn();
  const onUninstalled = vi.fn();
  const all: Props = { pluginId: "acme_widget", partOfSystem: false, onError, onUninstalled, ...props };
  const { rerender } = render(<PluginUninstall {...all} />);
  return {
    onError,
    onUninstalled,
    /** The same control once the lists carry another answer. */
    answered: (refusal: string | undefined) => rerender(<PluginUninstall {...all} refusal={refusal} />),
  };
}

const uninstallButton = () => screen.getByRole("button", { name: "Uninstall" });

beforeEach(() => {
  mocks.uninstall.mockClear();
  mocks.dataInfo.mockClear();
  mocks.listPlugins.mockClear();
  mocks.listInstalled.mockClear();
});

describe("a plugin's Uninstall", () => {
  it("is not offered for a plugin that is part of the system", () => {
    control({ partOfSystem: true, refusal: PART_OF_SYSTEM });
    expect(screen.getByText("Part of this system").title).toBe(PART_OF_SYSTEM);
    expect(screen.queryByRole("button", { name: "Uninstall" })).toBeNull();
  });

  it.each([ENABLED, IN_USE])("is held back by the server's sentence, and says it: %s", async (sentence) => {
    const { onError } = control({ refusal: sentence });
    expect(uninstallButton().title).toBe(sentence);

    fireEvent.click(uninstallButton());

    expect(onError).toHaveBeenLastCalledWith(sentence);
    expect(screen.queryByText("Yes, Uninstall")).toBeNull();
    expect(mocks.uninstall).not.toHaveBeenCalled();
    // A held-back button asks the server again: both lists are read.
    await waitFor(() => expect(mocks.listPlugins).toHaveBeenCalled());
    expect(mocks.listInstalled).toHaveBeenCalled();
  });

  it("does not go by whether the plugin is running", () => {
    control();
    fireEvent.click(uninstallButton());
    expect(screen.getByText("Yes, Uninstall")).toBeTruthy();
  });

  it("takes back what it said once the server's answer changes", () => {
    const { onError, answered } = control({ refusal: ENABLED });
    fireEvent.click(uninstallButton());
    expect(onError).toHaveBeenLastCalledWith(ENABLED);

    answered(undefined);

    expect(onError).toHaveBeenLastCalledWith(null);
  });

  it("never clears a message it did not put there", () => {
    const { onError, answered } = control({ refusal: ENABLED });
    answered(undefined);
    answered(IN_USE);
    expect(onError).not.toHaveBeenCalled();
  });

  it("uninstalls after the confirm, discarding the data only when asked", async () => {
    const { onError, onUninstalled } = control();
    fireEvent.click(uninstallButton());
    expect(onError).toHaveBeenCalledWith(null);
    fireEvent.click(await screen.findByLabelText("Also discard 2.0 KB of plugin data"));
    fireEvent.click(screen.getByText("Yes, Uninstall"));
    await waitFor(() => expect(onUninstalled).toHaveBeenCalled());
    expect(mocks.uninstall).toHaveBeenCalledWith("acme_widget", { removeData: true });
    expect(mocks.listPlugins).toHaveBeenCalled();
    expect(mocks.listInstalled).toHaveBeenCalled();
  });

  it("shows the server's refusal of the uninstall itself, closes the confirm and reads the lists again", async () => {
    mocks.uninstall.mockRejectedValueOnce(new Error(IN_USE));
    const { onError, onUninstalled } = control();
    fireEvent.click(uninstallButton());
    fireEvent.click(screen.getByText("Yes, Uninstall"));
    await waitFor(() => expect(onError).toHaveBeenLastCalledWith(IN_USE));
    expect(onUninstalled).not.toHaveBeenCalled();
    expect(screen.queryByText("Yes, Uninstall")).toBeNull();
    expect(mocks.listPlugins).toHaveBeenCalled();
    expect(mocks.listInstalled).toHaveBeenCalled();
  });

  it("goes back to the button on Cancel", () => {
    control();
    fireEvent.click(uninstallButton());
    fireEvent.click(screen.getByText("Cancel"));
    expect(uninstallButton()).toBeTruthy();
    expect(mocks.uninstall).not.toHaveBeenCalled();
  });
});

describe("a Browse card's Uninstall", () => {
  it("is the same control as an icon, with the same confirm", async () => {
    const { onUninstalled } = control({ look: "card" });
    expect(uninstallButton().textContent).toBe("");

    fireEvent.click(uninstallButton());
    expect(mocks.uninstall).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Yes, Uninstall"));

    await waitFor(() => expect(onUninstalled).toHaveBeenCalled());
    expect(mocks.uninstall).toHaveBeenCalledWith("acme_widget", { removeData: false });
  });

  it("is held back by the server's sentence too", () => {
    const { onError } = control({ look: "card", refusal: ENABLED });
    expect(uninstallButton().title).toBe(ENABLED);
    fireEvent.click(uninstallButton());
    expect(onError).toHaveBeenLastCalledWith(ENABLED);
    expect(screen.queryByText("Yes, Uninstall")).toBeNull();
  });

  const installed = { id: "acme_widget", name: "Acme Widget", version: "1.0.0", source: "community" };

  it("is there for the plugin the card installed, held back by its answer", () => {
    render(<CardUninstall installed={{ ...installed, uninstall_refusal: IN_USE }} onError={vi.fn()} />);
    expect(uninstallButton().title).toBe(IN_USE);
  });

  it("shows nothing for a plugin that is part of the system, or a card that installed none", () => {
    const system = { ...installed, part_of_system: true, uninstall_refusal: PART_OF_SYSTEM };
    expect(render(<CardUninstall installed={system} onError={vi.fn()} />).container.innerHTML).toBe("");
    expect(render(<CardUninstall onError={vi.fn()} />).container.innerHTML).toBe("");
  });
});
