import { describe, it, expect } from "vitest";
import { choice } from "../test/collectionFixtures";
import { answeredOver, forTheNext, NO_DRAFT, pickedDevice, pickedOn, stillMeant } from "./collectionAnswers";

// What is left of the answers in a window of collection questions when one of
// them is picked again, and what comes back with a device.

const AMP = choice({
  key: "device:amp", options: [
    { id: "bar", name: "Bar Amp", note: "Rival Amp. 0 of 2 match by name." },
    { id: "patio", name: "Patio Amp", note: "Rival Amp. 0 of 2 match by name." },
    { id: "hall", name: "Hall Amp", note: "Other Amp. 1 of 2 match by name." },
  ],
});
const MUTE = choice({ key: "do:amp:set_mute?muted=true", kind: "do" });
const ZONE = choice({ key: "child:amp:zone:02", kind: "child" });
const PAGE = choice({ key: "page:lobby", kind: "page" });
const onBar = [[MUTE, "mute_on"], [ZONE, "03"]] as const;
const answered = onBar.reduce((draft, [one, value]) => pickedOn(draft, one, value, AMP, "bar"), pickedDevice(pickedOn(NO_DRAFT, PAGE, "main"), AMP, "bar"));

describe("another device", () => {
  it("has none of what was picked on the last one, and the rest stays", () => {
    expect(pickedDevice(answered, AMP, "hall").answers).toEqual({ "page:lobby": "main", "device:amp": "hall" });
  });

  it("brings back everything that was picked on it", () => {
    expect(pickedDevice(pickedDevice(answered, AMP, "hall"), AMP, "bar").answers).toEqual(answered.answers);
  });

  it("of the same make has what was picked for that make, but not its child entities", () => {
    const patio = { "page:lobby": "main", "device:amp": "patio", [MUTE.key]: "mute_on" };
    expect(pickedDevice(answered, AMP, "patio").answers).toEqual(patio);
    expect(pickedDevice(forTheNext(answered), AMP, "patio").answers).toEqual({ "device:amp": "patio", [MUTE.key]: "mute_on" });
  });

  it("on another driver since has none of what was picked for the last one", () => {
    const changed = { ...AMP, options: AMP.options.map((option) => ({ ...option, note: "New Amp. Nothing matches by name." })) };
    expect(pickedDevice(answered, changed, "bar").answers).toEqual({ "page:lobby": "main", "device:amp": "bar" });
  });

  it("drops what was answered for the one before it, of that device alone", () => {
    const before = { "device:amp": "gone", [ZONE.key]: "05", [MUTE.key]: "x", "device:display": "wall", "do:display:on": "y" };
    expect(answeredOver(before, { "device:amp": "bar" })).toEqual({ "device:amp": "bar", "device:display": "wall", "do:display:on": "y" });
    expect(answeredOver(before, { "device:amp": "gone", [MUTE.key]: "z" })).toEqual({ ...before, [MUTE.key]: "z" });
  });
});

describe("a child entity that is another one now", () => {
  const called = (name: string) => [{ ...ZONE, options: [{ id: "03", name, note: "" }] }, { ...MUTE, options: [{ id: "mute_on", name, note: "" }] }];

  it("is asked again, on that device too when it is picked again", () => {
    const now = stillMeant(answered, called("Zone 03"), called("Output 03"));
    expect(now.answers).toEqual({ "page:lobby": "main", "device:amp": "bar", [MUTE.key]: "mute_on" });
    expect(pickedDevice(pickedDevice(now, AMP, "hall"), AMP, "bar").answers).toEqual(now.answers);
  });

  it("stays when it is the same one", () => {
    expect(stillMeant(answered, called("Zone 03"), called("Zone 03"))).toBe(answered);
  });
});
