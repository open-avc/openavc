import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { OwnProtocolRow } from "../../api/types";
import { IR_REPEAT_MAX, IR_REPEAT_MIN } from "../../api/types.gen";
import {
  buildIrCodes,
  irRowsFromServer,
  needsCode,
  newIrRow,
  repeatProblem,
  withIrProblems,
} from "./irCodeRows";

// The IR Codes editor's write-back, held to the same case file the server's
// reading is (tests/test_ir_code_rule.py): the codes the server reads, saved
// with none edited, are the code-set as written.
type Case = {
  name: string;
  config: Record<string, unknown>;
  rows: OwnProtocolRow[];
  problems: string[];
  saved: Record<string, unknown>;
};

// Read off disk rather than imported: the corpus lives outside this Vite
// project, and vitest runs with openavc/web/programmer as its cwd.
const corpusPath = resolve(process.cwd(), "../../../tests/fixtures/ir_code_rows_cases.json");
const cases: Case[] = JSON.parse(readFileSync(corpusPath, "utf-8")).cases;

const byName = (name: string) => cases.find((c) => c.name === name)!;
const PRONTO = "0000 006D 0000 0001 0060 0018";

describe("IR code rows corpus", () => {
  it("has cases", () => {
    expect(cases.length).toBeGreaterThan(3);
  });

  for (const c of cases) {
    it(`saves what it read: ${c.name}`, () => {
      expect(buildIrCodes(irRowsFromServer(c.rows)).codes).toEqual(c.saved);
    });
  }

  it("shows the server's reasons on each code", () => {
    const rows = irRowsFromServer(byName("codes the device cannot use as written").rows);
    expect(rows.map((r) => r.problems.length)).toEqual([1, 1, 1, 1, 1]);
    // A repeat the rule reads differently shows as it is read.
    expect(rows[0].repeat).toBe("2");
    expect(rows[1].repeat).toBe(String(IR_REPEAT_MAX));
  });
});

describe("IR code rows the form edits", () => {
  const written = byName("written by hand or by the AI, beyond what the form shows");

  it("keeps a code's name and every key it does not show when its label is edited", () => {
    const rows = irRowsFromServer(written.rows);
    rows[0] = { ...rows[0], label: "Power On", edited: true };
    const { codes } = buildIrCodes(rows);
    expect(Object.keys(codes)).toEqual(["PowerOn", "input_hdmi", "mute"]);
    expect(codes.PowerOn).toEqual({ note: "front panel", label: "Power On", pronto: PRONTO, repeat: 1 });
    // The codes not edited are saved exactly as written.
    expect(codes.input_hdmi).toEqual(written.config.ir_codes && (written.config.ir_codes as Record<string, unknown>).input_hdmi);
  });

  it("writes an edited repeat as a number", () => {
    const rows = irRowsFromServer(written.rows);
    rows[1] = { ...rows[1], repeat: " 4 ", edited: true };
    expect(buildIrCodes(rows).codes.input_hdmi).toEqual({ label: "HDMI", pronto: PRONTO, repeat: 4 });
  });

  it("names an added code from its label, clear of the names there are", () => {
    const rows = [
      ...irRowsFromServer(byName("codes the form builds").rows),
      newIrRow({ label: "Power On", pronto: PRONTO }),
      newIrRow(),
    ];
    const built = buildIrCodes(rows);
    expect(Object.keys(built.codes)).toEqual(["power_on", "vol_up", "power_on_2"]);
    expect(built.codes.power_on_2).toEqual({ label: "Power On", pronto: PRONTO, repeat: IR_REPEAT_MIN });
    expect(built.names[rows[2].key]).toBe("power_on_2");
    expect(built.names[rows[3].key]).toBeUndefined();
  });

  it("drops a code removed from the rows", () => {
    const rows = irRowsFromServer(byName("codes the form builds").rows).slice(1);
    expect(Object.keys(buildIrCodes(rows).codes)).toEqual(["vol_up"]);
  });

  it("marks a code with a name and no code to send, and not a blank one", () => {
    expect(needsCode(newIrRow({ label: "Mute" }))).toBe(true);
    expect(needsCode(newIrRow())).toBe(false);
    expect(needsCode(newIrRow({ label: "Mute", pronto: PRONTO }))).toBe(false);
  });

  it("takes a repeat only as a whole number in the range", () => {
    for (const ok of ["1", "50", " 7 "]) expect(repeatProblem(ok)).toBeNull();
    for (const bad of ["", "0", "51", "2.5", "-1", "a", "1e1000"]) {
      expect(repeatProblem(bad)).toBe("A repeat is a whole number from 1 to 50.");
    }
  });

  it("puts what the server says of the saved codes on each row", () => {
    const rows = [newIrRow({ label: "Volume Up", pronto: PRONTO })];
    const built = buildIrCodes(rows);
    const read: OwnProtocolRow[] = [{
      key: "volume_up", written: built.codes.volume_up, form: "ir_code",
      fields: {}, kept: {}, problems: ["IR code 'volume_up' is odd."],
    }];
    expect(withIrProblems(rows, read, built.names)[0].problems).toEqual(["IR code 'volume_up' is odd."]);
  });
});
