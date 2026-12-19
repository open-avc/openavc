import { describe, expect, it } from "vitest";
import {
  answerFromDeviceList,
  answerFromDeviceRead,
  mayManageDevice,
} from "./deviceManagement";

describe("which devices the Programmer may edit, duplicate or delete", () => {
  it("none until the running system answers", () => {
    expect(mayManageDevice({ kind: "waiting" })).toBe(false);
  });

  it("a device the running system runs", () => {
    expect(mayManageDevice({ kind: "running" })).toBe(true);
  });

  it("never product hardware", () => {
    expect(mayManageDevice({ kind: "running", ownership: "manufacturer" })).toBe(false);
  });

  it("a device the running system does not have, so it can be fixed or removed", () => {
    expect(mayManageDevice({ kind: "not_running" })).toBe(true);
  });

  it("any device when the running system cannot be asked", () => {
    expect(mayManageDevice({ kind: "read_failed" })).toBe(true);
  });
});

describe("the device page's answer, from its read of the device", () => {
  it("is the device's ownership once it has it", () => {
    expect(answerFromDeviceRead({ ownership: "manufacturer" }, false, true))
      .toEqual({ kind: "running", ownership: "manufacturer" });
    expect(answerFromDeviceRead({}, false, true)).toEqual({ kind: "running", ownership: undefined });
  });

  it("is not running on a 404", () => {
    expect(answerFromDeviceRead(null, true, true)).toEqual({ kind: "not_running" });
  });

  it("is a failed read when the read settled with neither", () => {
    expect(answerFromDeviceRead(null, false, true)).toEqual({ kind: "read_failed" });
  });

  it("is waiting until the read settles", () => {
    expect(answerFromDeviceRead(null, false, false)).toEqual({ kind: "waiting" });
  });
});

describe("one device's answer, from the device list's read", () => {
  const read = new Map<string, string | undefined>([
    ["amp", undefined],
    ["panel", "manufacturer"],
  ]);

  it("is waiting until the list's read settles", () => {
    expect(answerFromDeviceList(null, "amp")).toEqual({ kind: "waiting" });
  });

  it("is a failed read when the list could not be read", () => {
    expect(answerFromDeviceList("failed", "amp")).toEqual({ kind: "read_failed" });
  });

  it("is the device's ownership when the list has it", () => {
    expect(answerFromDeviceList(read, "amp")).toEqual({ kind: "running", ownership: undefined });
    expect(answerFromDeviceList(read, "panel")).toEqual({ kind: "running", ownership: "manufacturer" });
  });

  it("is not running when the list does not have it", () => {
    expect(answerFromDeviceList(read, "projector")).toEqual({ kind: "not_running" });
  });
});
