import { describe, expect, it } from "vitest";
import type { UIElement } from "../../api/types";
import { besideNames, liveNameKey, liveNameKeys, namedRows, withRowName } from "./liveName";

const ONE = "device.switch.input.001.name";
const TWO = "device.switch.input.002.name";
const el = (over: Record<string, unknown> = {}) => ({ id: "pick", type: "select", label: "Pick", ...over }) as unknown as UIElement;
const showing = (key: unknown) => ({ show: { label: { source: "state", key }, look: { key: "var.on" } } });
const ROWS = [{ label: "One", value: "1", label_key: ONE }, { label: "Two", value: "2" }];

describe("where a live name is kept", () => {
  it.each([[showing(ONE), ONE], [showing(""), ""], [showing(4), ""], [{ show: {} }, ""], [{}, ""], [undefined, ""]])(
    "%j has the key %j", (bindings, key) => expect(liveNameKey(el({ bindings }))).toBe(key),
  );

  it("finds each row that has one, with its list, and every key of the control", () => {
    const both = el({ bindings: showing(TWO), options: ROWS, items: [{ label: "A", value: "a", label_key: TWO }] });
    expect(namedRows(both)).toEqual([["options", ONE], ["items", TWO]]);
    expect(liveNameKeys(both)).toEqual([TWO, ONE, TWO]);
    expect(namedRows(el({ options: [null, { label: "x", value: "x", label_key: 4 }], items: "not rows" }))).toEqual([]);
  });

  it("is put on a row and taken off it, leaving the rest of the row", () => {
    expect(withRowName(ROWS[1], ONE)).toEqual({ label: "Two", value: "2", label_key: ONE });
    expect(withRowName(ROWS[0], "")).toEqual({ label: "One", value: "1" });
  });
});

describe("what is put beside each live name for a panel to draw", () => {
  it("goes on the control's own and on each row with one, and changes nothing it was given", () => {
    const was = el({ bindings: showing(TWO), options: ROWS });
    const before = structuredClone(was);
    const sent = besideNames(was, (key) => ({ typed: `${key} typed` }));
    expect(sent.bindings).toEqual({ show: { label: { source: "state", key: TWO, typed: `${TWO} typed` }, look: { key: "var.on" } } });
    expect(sent.options).toEqual([{ ...ROWS[0], typed: `${ONE} typed` }, ROWS[1]]);
    expect(was).toEqual(before);
  });

  it("leaves a control without one as it is", () => {
    const plain = el({ options: [ROWS[1]] });
    expect(besideNames(plain, () => ({ typed: "x" }))).toBe(plain);
  });
});
