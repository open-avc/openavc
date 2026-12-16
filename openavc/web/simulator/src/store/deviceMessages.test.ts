import { describe, expect, it } from "vitest";
import type { DeviceInfo } from "./api";
import { deviceUpdate, type SimMessage } from "./deviceMessages";

const device = {
  device_id: "dsp_1",
  state: { power: "off" },
  active_errors: ["no_signal"],
  capacity: { enabled: false, rx_buffer: 4096, bytes_lost: 0 },
  single_client: { mode: null, open: 1 },
} as unknown as DeviceInfo;

function applied(msg: Partial<SimMessage>): DeviceInfo | null {
  const update = deviceUpdate({ timestamp: 1, device_id: "dsp_1", type: "", ...msg } as SimMessage);
  return update ? update(device) : null;
}

describe("deviceUpdate", () => {
  it("sets one state key", () => {
    expect(applied({ type: "state", key: "power", value: "on" })?.state).toEqual({ power: "on" });
  });

  it("replaces the controls with the list sent", () => {
    const controls = [{ type: "toggle", key: "line_17", label: "Line 17 (input)" }];
    expect(applied({ type: "controls", controls })?.controls).toEqual(controls);
    expect(applied({ type: "controls", controls: "not a list" })).toBeNull();
  });

  it("turns an error mode on and off", () => {
    expect(applied({ type: "error", mode: "lamp_failure", active: true })?.active_errors).toEqual(["no_signal", "lamp_failure"]);
    expect(applied({ type: "error", mode: "no_signal", active: false })?.active_errors).toEqual([]);
  });

  it("takes the capacity and connection fields it knows", () => {
    const capacity = applied({ type: "capacity", enabled: true, bytes_lost: 12, transport: "tcp" })?.capacity;
    expect(capacity).toEqual({ enabled: true, rx_buffer: 4096, bytes_lost: 12 });
    expect(applied({ type: "single_client", mode: "newest", open: 2 })?.single_client).toEqual({ mode: "newest", open: 2 });
  });

  it("leaves a device without capacity or connections settings as it is", () => {
    const bare = { device_id: "io_1", state: {}, active_errors: [] } as unknown as DeviceInfo;
    const update = deviceUpdate({ type: "capacity", timestamp: 1, device_id: "io_1", enabled: true });
    expect(update?.(bare)).toBe(bare);
  });

  it("changes no device for the protocol log, an unknown type or no device", () => {
    expect(applied({ type: "protocol" })).toBeNull();
    expect(applied({ type: "constructor" })).toBeNull();
    expect(deviceUpdate({ type: "state", timestamp: 1, key: "power", value: "on" })).toBeNull();
  });
});
