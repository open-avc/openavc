import { describe, it, expect } from "vitest";
import type { MacroStep } from "../../api/types";
import { getStepType, macroLabel } from "../macros/macroHelpers";
import { commandWords, isNotConnected, saidName } from "./notConnected";

// The name something of a collection has while it is not connected or chosen,
// as a person reads it wherever the Programmer names things.

const said = (step: Partial<MacroStep>) => getStepType(step.action!)!.summary(step as MacroStep, [], [], { groups: [] } as never);

it("says what it was, and any other name as it is", () => {
  expect(saidName("not_connected_set_mute")).toBe("Not chosen yet (was set mute)");
  expect(saidName("set_mute")).toBe("set_mute");
  expect(saidName("device.not_connected_room_audio.zone.not_connected_2.level")).toBe("Not chosen yet (was room audio zone 2 level)");
  expect(saidName("device.amp.zone.2.level")).toBe("device.amp.zone.2.level");
  expect([commandWords("amp", "mute_on"), commandWords("amp", "not_connected_set_mute")]).toEqual(["amp.mute_on", "amp → Not chosen yet (was set mute)"]);
  expect([isNotConnected("not_connected_1"), isNotConnected("amp"), isNotConnected(undefined)]).toEqual([true, false, false]);
});

describe("a macro", () => {
  it.each([
    [{ action: "device.command", device: "not_connected_amp", command: "not_connected_set_mute" }, "Not chosen yet (was amp) → Not chosen yet (was set mute)"],
    [{ action: "group.command", group: "not_connected_all", command: "off" }, "Not chosen yet (was all) → off"],
    [{ action: "ui.navigate", page: "not_connected_lobby" }, "Go to Not chosen yet (was lobby)"],
  ])("says what each step waits for", (step, words) => {
    expect(said(step as Partial<MacroStep>)).toBe(words);
  });

  it("is not called missing where it is only not connected", () => {
    expect(macroLabel("not_connected_start", [])).toBe("Not chosen yet (was start)");
    expect(macroLabel("start", [])).toBe("start (missing)");
  });
});
