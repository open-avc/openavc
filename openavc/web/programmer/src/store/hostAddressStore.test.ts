import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ confirmHostNetwork: vi.fn() }));
vi.mock("../api/restClient", () => api);

import { ASK_EVERY_MS, useHostAddressStore } from "./hostAddressStore";

const NOTHING = { kept: null, went_back: null, changing: false };
const KEPT = "Kept: this device's address is 192.168.1.50.";
const store = () => useHostAddressStore.getState();
const MOVE = { device: "eth0", ip: "192.168.1.50", minutes: 10 };

beforeEach(() => {
  vi.useFakeTimers();
  api.confirmHostNetwork.mockReset().mockResolvedValue(NOTHING);
  store().stop();
  store().dismiss();
});
afterEach(() => vi.useRealTimers());

describe("hostAddressStore", () => {
  it("asks once as the Programmer connects, and says nothing when nothing was waiting", async () => {
    store().connected();
    await vi.advanceTimersByTimeAsync(10 * ASK_EVERY_MS);
    expect(api.confirmHostNetwork).toHaveBeenCalledTimes(1);
    expect(store().notice).toBeNull();
  });

  it("asks again while the change is still being made", async () => {
    // It reconnected by name before the network settings were finished.
    api.confirmHostNetwork.mockResolvedValueOnce({ ...NOTHING, changing: true })
      .mockResolvedValue({ ...NOTHING, kept: KEPT });
    store().connected();
    await vi.advanceTimersByTimeAsync(3 * ASK_EVERY_MS);
    expect(api.confirmHostNetwork).toHaveBeenCalledTimes(2);
    expect(store().notice).toEqual({ message: KEPT, wentBack: false });
  });

  it("keeps asking after a change until the device answers at its new address", async () => {
    api.confirmHostNetwork.mockRejectedValue(new TypeError("Failed to fetch"));
    store().follow(MOVE);
    expect(store().moving).toEqual(MOVE);
    await vi.advanceTimersByTimeAsync(4 * ASK_EVERY_MS);
    expect(store().moving).toEqual(MOVE);
    api.confirmHostNetwork.mockResolvedValue({ ...NOTHING, kept: KEPT });
    await vi.advanceTimersByTimeAsync(ASK_EVERY_MS);
    expect(store()).toMatchObject({ moving: null, notice: { message: KEPT, wentBack: false } });
    const asked = api.confirmHostNetwork.mock.calls.length;
    await vi.advanceTimersByTimeAsync(5 * ASK_EVERY_MS);
    expect(api.confirmHostNetwork).toHaveBeenCalledTimes(asked);
  });

  it("says the device went back, on the page still open at the old address", async () => {
    api.confirmHostNetwork.mockRejectedValue(new TypeError("Failed to fetch"));
    store().follow(MOVE);
    // The window passes, and the device takes a little longer to go back.
    await vi.advanceTimersByTimeAsync(10 * 60_000 + 20_000);
    api.confirmHostNetwork.mockResolvedValue({ ...NOTHING, went_back: "This device went back to 192.168.1.20." });
    await vi.advanceTimersByTimeAsync(ASK_EVERY_MS);
    expect(store()).toMatchObject({
      moving: null, notice: { message: "This device went back to 192.168.1.20.", wentBack: true },
    });
  });

  it("stops asking some time after the window, whatever happened", async () => {
    api.confirmHostNetwork.mockRejectedValue(new TypeError("Failed to fetch"));
    store().follow(MOVE);
    await vi.advanceTimersByTimeAsync(20 * 60_000);
    const asked = api.confirmHostNetwork.mock.calls.length;
    await vi.advanceTimersByTimeAsync(5 * 60_000);
    expect(api.confirmHostNetwork).toHaveBeenCalledTimes(asked);
    expect(store().moving).toEqual(MOVE); // where to look for it still stands
  });

  it("does not ask about a change that stays anyway", async () => {
    store().follow({ ...MOVE, minutes: null });
    await vi.advanceTimersByTimeAsync(5 * ASK_EVERY_MS);
    expect(store().moving).toEqual({ ...MOVE, minutes: null });
    expect(api.confirmHostNetwork).not.toHaveBeenCalled();
  });

  it("stops when the change was not made", async () => {
    store().follow(MOVE);
    store().stop();
    await vi.advanceTimersByTimeAsync(5 * ASK_EVERY_MS);
    expect(store().moving).toBeNull();
    expect(api.confirmHostNetwork).not.toHaveBeenCalled();
  });
});
