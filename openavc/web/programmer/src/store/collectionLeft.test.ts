import { describe, expect, it } from "vitest";
import { added, choice, leftToDo } from "../test/collectionFixtures";
import { firstControl, howMuch, leftInWords, leftOn } from "./collectionLeft";

// What is left to do, and the controls it is on.

const START = leftToDo("Start (step 1)", { kind: "macro", id: "start", note: "Choose what Dim does.", controls: ["go", "again"] });
const LAMP = { ...choice({ name: "Lamp (Acme Lamp)" }), controls: ["go"] };

describe("what is left to do", () => {
  it("is counted, and found on each control that runs what it is in", () => {
    const one = added({ waiting: [LAMP], problems: [START], to_check: [leftToDo("Level")] });
    expect(howMuch(one)).toBe(3);
    expect(leftOn(one, "again")).toEqual({ waiting: [], problems: [START], to_check: [] });
    expect(howMuch(leftOn(one, "other"))).toBe(0);
    expect(firstControl(one)).toBe("go");
    expect(firstControl(added({ problems: [leftToDo("Zone", { controls: [] })] }))).toBeUndefined();
  });

  it("is said of each control once, in words", () => {
    const words = leftInWords([added({ waiting: [LAMP], problems: [START, { ...START, name: "Start (step 2)" }] }), added({ id: "a2", to_check: [leftToDo("Level")] })]);
    expect([...words]).toEqual([
      ["go", "Left to do:\nChoose what Lamp (Acme Lamp) is here.\nChoose what Dim does."],
      ["again", "Left to do:\nChoose what Dim does."],
      ["level", "Left to do:\nLevel is not set yet."],
    ]);
  });
});
