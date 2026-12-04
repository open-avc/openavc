/**
 * The IR Codes editor's rows: what the server read of a device's own IR codes
 * (`api.readOwnProtocol`, drivers/own_protocol_rows.py), as the form edits
 * them, and the code-set the form writes back.
 *
 * The server reads every code, its repeat by the one rule
 * (drivers/ir_code.py); this module never reads a code's settings itself.
 * What it writes back loses nothing:
 *  - a code the person did not touch is saved exactly as the device's
 *    settings held it (`written`), under its own name;
 *  - a code the person edited keeps its name and every key the form does not
 *    show, with the form's label, code and repeat over them;
 *  - a code added here is named from its label, clear of every other name.
 * `tests/fixtures/ir_code_rows_cases.json` holds both halves: the server to
 * the rows it reads, this module to the code-set it saves.
 */
import type { OwnProtocolRow } from "../../api/types";
import { IR_REPEAT_MAX, IR_REPEAT_MIN } from "../../api/types.gen";

export type IrRow = {
  key: string;
  /** The code's command name: what the server read, or "" for a code added
   *  here, which is named from its label when saved. */
  name: string;
  label: string;
  pronto: string;
  /** As typed: the repeat box's text. */
  repeat: string;
  /** What the server read of this code; null for one added here. */
  source: OwnProtocolRow | null;
  /** Changed here since the server read it (always true for an added code). */
  edited: boolean;
  /** What the server says of the code as saved. */
  problems: string[];
};

let keySeq = 0;
const nextKey = () => `ir${++keySeq}`;

const text = (value: unknown, fallback = ""): string =>
  value === undefined || value === null ? fallback : String(value);

export function newIrRow(patch: Partial<IrRow> = {}): IrRow {
  return {
    key: nextKey(), name: "", label: "", pronto: "", repeat: String(IR_REPEAT_MIN),
    source: null, edited: true, problems: [], ...patch,
  };
}

function irRow(row: OwnProtocolRow): IrRow {
  const f = row.fields;
  const name = String(row.key);
  return newIrRow({
    name,
    label: text(f.label, name),
    pronto: text(f.pronto),
    repeat: text(f.repeat, String(IR_REPEAT_MIN)),
    source: row,
    edited: false,
    problems: row.problems,
  });
}

/** The editor's rows for the codes the server read. */
export function irRowsFromServer(rows: OwnProtocolRow[]): IrRow[] {
  return rows.map(irRow);
}

/** What the form says of a repeat typed as `typed`, or null when the rule
 *  takes it: a whole number from IR_REPEAT_MIN to IR_REPEAT_MAX. */
export function repeatProblem(typed: string): string | null {
  // An empty box is no number (Number("") would read it as 0).
  const n = Number(typed.trim() || NaN);
  const whole = Number.isInteger(n) && n >= IR_REPEAT_MIN;
  return whole && n <= IR_REPEAT_MAX ? null : `A repeat is a whole number from ${IR_REPEAT_MIN} to ${IR_REPEAT_MAX}.`;
}

/** A code with a name but nothing to send yet, which Save waits on. A blank
 *  row added here (nothing typed) is not one: saving leaves it out. */
export function needsCode(r: IrRow): boolean {
  return Boolean((r.label || r.name).trim()) && !r.pronto.trim();
}

/** A code the server read that Save writes as it was. */
function keptAsWritten(r: IrRow): boolean {
  return r.source !== null && !r.edited;
}

function blank(r: IrRow): boolean {
  return !r.source && !(r.label || r.name).trim() && !r.pronto.trim();
}

/** What `label` names a new code: lower case words joined by underscores. */
export function slugify(label: string): string {
  return (
    label
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 48) || "code"
  );
}

/** A name no other code has: `base`, else `base_2`, `base_3`... */
function freeName(base: string, used: Set<string>): string {
  let name = base;
  for (let i = 2; used.has(name); i++) name = `${base}_${i}`;
  used.add(name);
  return name;
}

function codeWritten(r: IrRow, name: string): Record<string, unknown> {
  return {
    ...r.source?.kept,
    label: r.label.trim() || name,
    pronto: r.pronto.trim(),
    repeat: Number(r.repeat.trim()),
  };
}

export type BuiltIrCodes = {
  codes: Record<string, unknown>;
  /** Each row's code name in `codes`, by the row's key: where the server's
   *  answer about the saved codes lands. */
  names: Record<string, string>;
};

/** The device's own code-set the rows save as. */
export function buildIrCodes(rows: IrRow[]): BuiltIrCodes {
  const codes: Record<string, unknown> = {};
  const names: Record<string, string> = {};
  const used = new Set(rows.filter((r) => r.source).map((r) => r.name));
  for (const r of rows) {
    if (keptAsWritten(r)) {
      names[r.key] = r.name;
      codes[r.name] = r.source!.written;
    } else if (!blank(r)) {
      names[r.key] = r.source ? r.name : freeName(slugify(r.label || r.name), used);
      codes[names[r.key]] = codeWritten(r, names[r.key]);
    }
  }
  return { codes, names };
}

/** The rows with what the server said of the saved codes (`read`, the codes
 *  `built` saves, read back) in place of what each said before. */
export function withIrProblems(rows: IrRow[], read: OwnProtocolRow[], names: Record<string, string>): IrRow[] {
  const said = new Map(read.map((row) => [String(row.key), row.problems]));
  return rows.map((r) => ({ ...r, problems: said.get(names[r.key] ?? "") ?? [] }));
}
