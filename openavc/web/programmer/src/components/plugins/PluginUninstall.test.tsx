import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

// The Installed tab's Uninstall control: a plugin that is part of the system
// has no Uninstall, a running plugin is told to disable first, and the confirm
// step uninstalls with or without the plugin's data.

const mocks = vi.hoisted(() => ({
  uninstall: vi.fn(async (_id: string, _options?: { removeData?: boolean }) => undefined),
  dataInfo: vi.fn(async (id: string) => ({ plugin_id: id, exists: true, size_bytes: 2048 })),
}));

vi.mock("../../api/restClient", () => ({
  uninstallPlugin: mocks.uninstall,
  getPluginDataInfo: mocks.dataInfo,
}));

import { PluginUninstall } from "./PluginUninstall";
import { uninstallFor } from "./BrowseUninstall";

function control(props: Partial<Parameters<typeof PluginUninstall>[0]> = {}) {
  const onError = vi.fn();
  const onUninstalled = vi.fn();
  render(
    <PluginUninstall
      pluginId="acme_widget"
      partOfSystem={false}
      isRunning={false}
      onError={onError}
      onUninstalled={onUninstalled}
      {...props}
    />,
  );
  return { onError, onUninstalled };
}

beforeEach(() => {
  mocks.uninstall.mockClear();
  mocks.dataInfo.mockClear();
});

describe("the Installed tab's Uninstall", () => {
  it("is not offered for a plugin that is part of the system", () => {
    control({ partOfSystem: true });
    expect(screen.getByText("Part of this system")).toBeTruthy();
    expect(screen.queryByText("Uninstall")).toBeNull();
  });

  it("tells a running plugin's owner to disable it first", () => {
    const { onError } = control({ isRunning: true });
    fireEvent.click(screen.getByText("Uninstall"));
    expect(onError).toHaveBeenCalledWith("Disable the plugin before uninstalling.");
    expect(screen.queryByText("Yes, Uninstall")).toBeNull();
  });

  it("takes back what it said once the plugin stops or starts", () => {
    const onError = vi.fn();
    const props = { pluginId: "acme_widget", partOfSystem: false, onError, onUninstalled: vi.fn() };
    const { rerender } = render(<PluginUninstall {...props} isRunning />);
    fireEvent.click(screen.getByText("Uninstall"));
    expect(onError).toHaveBeenLastCalledWith("Disable the plugin before uninstalling.");

    rerender(<PluginUninstall {...props} isRunning={false} />);
    expect(onError).toHaveBeenLastCalledWith(null);

    onError("A refusal shown while it was stopped.");
    rerender(<PluginUninstall {...props} isRunning />);
    expect(onError).toHaveBeenLastCalledWith(null);
  });

  it("uninstalls after the confirm, discarding the data only when asked", async () => {
    const { onError, onUninstalled } = control();
    fireEvent.click(screen.getByText("Uninstall"));
    expect(onError).toHaveBeenCalledWith(null);
    fireEvent.click(await screen.findByLabelText("Also discard 2.0 KB of plugin data"));
    fireEvent.click(screen.getByText("Yes, Uninstall"));
    await waitFor(() => expect(onUninstalled).toHaveBeenCalled());
    expect(mocks.uninstall).toHaveBeenCalledWith("acme_widget", { removeData: true });
  });

  it("shows a refusal and closes the confirm", async () => {
    mocks.uninstall.mockRejectedValueOnce(new Error("The plugin could not be removed."));
    const { onError, onUninstalled } = control();
    fireEvent.click(screen.getByText("Uninstall"));
    fireEvent.click(screen.getByText("Yes, Uninstall"));
    await waitFor(() => expect(onError).toHaveBeenLastCalledWith("The plugin could not be removed."));
    expect(onUninstalled).not.toHaveBeenCalled();
    expect(screen.queryByText("Yes, Uninstall")).toBeNull();
  });

  it("goes back to the button on Cancel", () => {
    control();
    fireEvent.click(screen.getByText("Uninstall"));
    fireEvent.click(screen.getByText("Cancel"));
    expect(screen.getByText("Uninstall")).toBeTruthy();
    expect(mocks.uninstall).not.toHaveBeenCalled();
  });
});

describe("a Browse card's uninstall", () => {
  const installed = { id: "acme_widget", name: "Acme Widget", version: "1.0.0", source: "community" };

  it("is there for an installed plugin and not for one that is part of the system", () => {
    const uninstall = vi.fn();
    uninstallFor(installed, uninstall)?.();
    expect(uninstall).toHaveBeenCalledWith("acme_widget");
    expect(uninstallFor({ ...installed, part_of_system: true }, uninstall)).toBeUndefined();
    expect(uninstallFor(undefined, uninstall)).toBeUndefined();
  });
});
