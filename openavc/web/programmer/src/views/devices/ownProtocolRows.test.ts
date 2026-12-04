import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { OwnProtocolRows } from "../../api/types";
import {
  RESPONSE_FIELDS,
  type RespMode,
  buildProtocol,
  newCommandRow,
  newResponseRow,
  rowsFromServer,
  withProblems,
} from "./ownProtocolRows";

// The editor's write-back, held to the same case file the server's reading is
// (tests/test_own_protocol_rows.py): the rows the server reads, saved with
// none edited, are the settings as written.
type Case = {
  name: string;
  transport: string;
  config: Record<string, unknown>;
  rows: OwnProtocolRows;
  saved: Record<string, unknown>;
};

// Read off disk rather than imported: the corpus lives outside this Vite
// project, and vitest runs with openavc/web/programmer as its cwd.
const corpusPath = resolve(process.cwd(), "../../../tests/fixtures/own_protocol_rows_cases.json");
const cases: Case[] = JSON.parse(readFileSync(corpusPath, "utf-8")).cases;

const byName = (name: string) => cases.find((c) => c.name === name)!;

describe("own protocol rows corpus", () => {
  it("has cases", () => {
    expect(cases.length).toBeGreaterThan(3);
  });

  for (const c of cases) {
    it(`saves what it read: ${c.name}`, () => {
      const rows = rowsFromServer(c.rows);
      const built = buildProtocol(rows.commands, rows.responses, c.transport === "http");
      expect(built.commands).toEqual(c.saved.commands ?? {});
      expect(built.responses).toEqual(c.saved.responses ?? []);
    });
  }

  it("writes each reply mode's fields as the server reads them", () => {
    for (const c of cases) {
      for (const row of c.rows.responses) {
        if (row.form && row.form in RESPONSE_FIELDS) {
          expect(Object.keys(row.fields).sort()).toEqual([...RESPONSE_FIELDS[row.form as RespMode]].sort());
        }
      }
    }
  });
});

describe("an edited row keeps what the form does not show", () => {
  const handWritten = byName("written by hand or by the AI, beyond what the form shows");

  it("a command's params and help", () => {
    const rows = rowsFromServer(handWritten.rows);
    const commands = rows.commands.map((r) => (r.name === "set_input" ? { ...r, label: "Choose Input", edited: true } : r));
    const built = buildProtocol(commands, rows.responses, false);
    expect(built.commands.set_input).toEqual({
      label: "Choose Input",
      send: "IN {n}",
      params: { n: { type: "integer", min: 1, max: 4 } },
      help: "Picks an input",
    });
    // The text shorthand it did not touch stays as written.
    expect(built.commands.legacy).toBe("PWR ON");
  });

  it("a reply's value map, read under its other spelling", () => {
    const rows = rowsFromServer(handWritten.rows);
    const responses = rows.responses.map((r, i) => (i === 0 ? { ...r, state: "busy", edited: true } : r));
    const built = buildProtocol(rows.commands, responses, false);
    expect(built.responses[0]).toEqual({
      map: { "1": true },
      mode: "json",
      field: "inUse",
      state: "busy",
      type: "boolean",
    });
    // A reply in the driver format cannot be edited here, and is kept.
    expect(built.responses[4]).toEqual(handWritten.config.responses && (handWritten.config.responses as unknown[])[4]);
  });

  it("a text-after reply's type", () => {
    const rows = rowsFromServer(handWritten.rows);
    const responses = rows.responses.map((r, i) => (i === 2 ? { ...r, prefix: "LVL ", edited: true } : r));
    const built = buildProtocol(rows.commands, responses, false);
    expect(built.responses[2]).toEqual({ mode: "prefix_text", prefix: "LVL ", state: "level", type: "integer" });
  });

  it("a section written as JSON text saves as its value", () => {
    const c = byName("sections written as JSON text");
    const rows = rowsFromServer(c.rows);
    const built = buildProtocol(rows.commands, rows.responses, false);
    expect(built.commands).toEqual({ power_on: { label: "Power On", send: "PWR ON" } });
  });
});

describe("rows added here", () => {
  it("one with nothing typed is left out; one partly filled is saved for the server to judge", () => {
    const blank = newResponseRow();
    const partial = { ...newResponseRow(), text: "PWR OFF" };
    const built = buildProtocol([newCommandRow()], [blank, partial], false);
    expect(built.commands).toEqual({});
    expect(built.responses).toEqual([{ mode: "contains", text: "PWR OFF", state: "", value: "", type: "string" }]);
    expect(built.responsePlaces).toEqual({ [partial.key]: 0 });
  });

  it("a name already taken gets a number", () => {
    const c = byName("every row the form builds, on a line protocol");
    const rows = rowsFromServer(c.rows);
    const added = newCommandRow({ name: "power_on", label: "Power On", send: "PWR ON 2" });
    const built = buildProtocol([...rows.commands, added], rows.responses, false);
    expect(built.commandNames[added.key]).toBe("power_on_2");
    expect(built.commands.power_on).toEqual(c.config.commands && (c.config.commands as Record<string, unknown>).power_on);
  });

  it("the server's answer about the saved rows lands on the row it is about", () => {
    const partial = { ...newResponseRow(), text: "PWR OFF" };
    const good = { ...newResponseRow(), text: "PWR ON", state: "power" };
    const built = buildProtocol([], [good, partial], false);
    const marked = withProblems([good, partial], [
      { key: 0, written: {}, form: "contains", fields: {}, kept: {}, problems: [] },
      { key: 1, written: {}, form: "contains", fields: {}, kept: {}, problems: ["Response 2 sets no variable."] },
    ], built.responsePlaces);
    expect(marked.map((r) => r.problems)).toEqual([[], ["Response 2 sets no variable."]]);
  });
});

describe("a field the form does not show on this transport", () => {
  it("is kept on an edited command", () => {
    const rows = rowsFromServer({
      commands: [{
        key: "odd", written: { send: "X", body: "{}" }, form: "command",
        fields: { send: "X", body: "{}" }, kept: {}, problems: [],
      }],
      responses: [], state_variables: [], ir_codes: [], problems: [],
    });
    const built = buildProtocol([{ ...rows.commands[0], label: "Odd", edited: true }], [], false);
    expect(built.commands.odd).toEqual({ send: "X", body: "{}", label: "Odd" });
  });
});
