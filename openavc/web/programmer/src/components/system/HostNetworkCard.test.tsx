import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getHostNetwork: vi.fn(), setHostIpv4: vi.fn(), confirmHostNetwork: vi.fn(),
}));
vi.mock("../../api/restClient", () => api);
const toasts = vi.hoisted(() => ({ showError: vi.fn(), showSuccess: vi.fn() }));
vi.mock("../../store/toastStore", () => toasts);
const remote = vi.hoisted(() => ({ on: false }));
vi.mock("../../api/auth", () => ({ inRemoteSession: () => remote.on }));

import { useHostAddressStore } from "../../store/hostAddressStore";
import { HostNetworkCard } from "./HostNetworkCard";

const status = (ipv4_apply: "live" | "reboot" = "live") => ({
  backend: "stand-in", hostname: "acme-room",
  capabilities: { ipv4: true, wifi: false, hostname: false, ipv4_apply },
  interfaces: [{
    device: "eth0", type: "ethernet", state: "connected", connection: "Wired connection 1", mac: null,
    ip4: { addresses: ["192.168.1.20/24"], gateway: "192.168.1.1", dns: [] },
    config: { method: "manual", addresses: ["192.168.1.20/24"], gateway: "192.168.1.1", dns: [] },
  }],
});
const KEEP_ANYWAY = /Keep the new address anyway/;
const moving = () => screen.queryByTestId("address-moving")?.textContent ?? null;

/** The dry run answers `minutes`; the change itself answers `change()`. */
function answers(minutes: number | null, change: () => Promise<unknown>) {
  api.setHostIpv4.mockImplementation((body: { confirmed: boolean }) =>
    body.confirmed ? change() : Promise.resolve({ success: true, warnings: [], goes_back_after_minutes: minutes }));
}
const never = () => new Promise(() => {});
const sent = () => api.setHostIpv4.mock.calls.map(([body]) => body).find((body) => body.confirmed);

async function askFor(address: string) {
  render(<HostNetworkCard />);
  const field = await screen.findByPlaceholderText("192.168.1.50/24");
  await userEvent.clear(field);
  await userEvent.type(field, address);
  await userEvent.click(screen.getByRole("button", { name: "Apply to eth0" }));
  return screen.findByRole("alertdialog");
}
const apply = () => userEvent.click(screen.getByRole("button", { name: "Apply" }));

beforeEach(() => {
  vi.clearAllMocks();
  remote.on = false;
  api.getHostNetwork.mockResolvedValue(status());
  api.confirmHostNetwork.mockResolvedValue({ kept: null, went_back: null, changing: false });
  useHostAddressStore.getState().stop();
});
afterEach(() => {
  cleanup();
  useHostAddressStore.getState().stop();
});

describe("HostNetworkCard: an address nobody may be able to reach", () => {
  it("says the device goes back, then where to open the Programmer to keep it", async () => {
    answers(10, never);
    const dialog = await askFor("192.168.1.50/24");
    expect(dialog.textContent).toContain(
      "If nobody opens the Programmer at the new address within 10 minutes, the device goes back to its current settings.",
    );
    await apply();
    expect(sent()).toMatchObject({ address: "192.168.1.50/24", confirmed: true, go_back_unless_opened: true });
    // Said at once: the answer may never come.
    expect(moving()).toContain("eth0 is changing to 192.168.1.50. Open the Programmer there to keep the address.");
    const link = screen.getByRole("link", { name: /Open the Programmer at 192\.168\.1\.50/ });
    expect(new URL(link.getAttribute("href")!).hostname).toBe("192.168.1.50");
  });

  it("keeps an address set for another network", async () => {
    answers(10, never);
    const dialog = await askFor("10.0.0.9/24");
    await userEvent.click(screen.getByRole("checkbox", { name: KEEP_ANYWAY }));
    expect(dialog.textContent).toContain("The new address stays, even if nobody can reach the device there.");
    expect(dialog.textContent).not.toContain("goes back to its current settings");
    await apply();
    expect(sent()).toMatchObject({ go_back_unless_opened: false });
    expect(moving()).not.toContain("goes back");
  });

  it("promises nothing where the device cannot go back", async () => {
    answers(null, async () => ({ success: true, applied: true }));
    const dialog = await askFor("192.168.1.50/24");
    expect(dialog.textContent).not.toContain("goes back");
    expect(screen.queryByRole("checkbox", { name: KEEP_ANYWAY })).toBeNull();
    await apply();
    expect(sent()).toMatchObject({ go_back_unless_opened: false });
    await waitFor(() => expect(toasts.showSuccess).toHaveBeenCalledWith("eth0: network change applied"));
    expect(moving()).toBeNull();
  });

  it("still says the change was not made, and follows nothing", async () => {
    answers(10, async () => ({ success: false, applied: true, rolled_back: true, error: "No link." }));
    await askFor("192.168.1.50/24");
    await apply();
    await waitFor(() => expect(toasts.showError).toHaveBeenCalledWith(
      "eth0: the change failed to activate and the previous settings were restored. No link.",
    ));
    expect(moving()).toBeNull();
  });

  it("leaves where to go on screen when the answer is lost", async () => {
    answers(10, () => Promise.reject(new TypeError("Failed to fetch")));
    await askFor("192.168.1.50/24");
    await apply();
    await waitFor(() => expect(screen.getByRole("button", { name: "Apply to eth0" })).toHaveProperty("disabled", false));
    expect(moving()).toContain("192.168.1.50");
    expect(toasts.showError).not.toHaveBeenCalled();
  });

  it("sends a Remote Access session back to OpenAVC Cloud, not to an address it cannot open", async () => {
    remote.on = true;
    answers(10, never);
    const dialog = await askFor("192.168.1.50/24");
    expect(dialog.textContent).toContain("open the system again from OpenAVC Cloud");
    expect(dialog.textContent).not.toContain("http");
    await apply();
    expect(moving()).toContain("open the system again from OpenAVC Cloud");
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("keeps a device that restarts to apply as it was", async () => {
    api.getHostNetwork.mockResolvedValue(status("reboot"));
    answers(null, async () => ({ success: true, applied: true, reboot: true }));
    const dialog = await askFor("192.168.1.50/24");
    expect(dialog.textContent).toContain("The device restarts to apply the change.");
    await apply();
    await waitFor(() => expect(toasts.showSuccess).toHaveBeenCalledWith(
      "eth0: settings saved. The device is restarting to apply them.",
    ));
    expect(moving()).toBeNull();
    expect(api.getHostNetwork).toHaveBeenCalledTimes(1);
  });
});
