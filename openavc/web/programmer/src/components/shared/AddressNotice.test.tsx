import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ confirmHostNetwork: vi.fn() }));
vi.mock("../../api/restClient", () => api);
const navigateTo = vi.fn();
vi.mock("../../store/navigationStore", () => ({
  useNavigationStore: { getState: () => ({ navigateTo }) },
}));

import { useConnectionStore } from "../../store/connectionStore";
import { useHostAddressStore } from "../../store/hostAddressStore";
import { AddressNotice } from "./AddressNotice";

const NOTHING = { kept: null, went_back: null, changing: false };
const connect = (up: boolean) => act(async () => useConnectionStore.getState().setConnected(up));

beforeEach(() => {
  vi.clearAllMocks();
  api.confirmHostNetwork.mockResolvedValue(NOTHING);
  useConnectionStore.setState({ connected: false });
  useHostAddressStore.getState().dismiss();
});
afterEach(cleanup);

describe("AddressNotice", () => {
  it("asks on every connect, and shows nothing when nothing was waiting", async () => {
    render(<AddressNotice />);
    expect(api.confirmHostNetwork).not.toHaveBeenCalled();
    await connect(true);
    await connect(false);
    await connect(true);
    expect(api.confirmHostNetwork).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId("address-notice")).toBeNull();
  });

  it("says the address was kept until it is dismissed, signing in again included", async () => {
    api.confirmHostNetwork.mockResolvedValueOnce({ ...NOTHING, kept: "Kept: this device's address is 192.168.1.50." });
    const first = render(<AddressNotice />);
    await connect(true);
    expect((await screen.findByTestId("address-notice")).textContent).toContain("Kept: this device's address is 192.168.1.50.");
    first.unmount();
    render(<AddressNotice />);
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByTestId("address-notice")).toBeNull();
  });

  it("says the device went back, with the way to Settings", async () => {
    api.confirmHostNetwork.mockResolvedValueOnce({ ...NOTHING, went_back: "This device went back to 192.168.1.20." });
    render(<AddressNotice />);
    await connect(true);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    expect(navigateTo).toHaveBeenCalledWith("settings");
  });
});
