/**
 * The Commands & Responses editor's rows: what the server read of a device's
 * own protocol (`api.readOwnProtocol`, drivers/own_protocol_rows.py), as the
 * form edits it, and the settings the form writes back.
 *
 * The server reads every row; this module never reads a row's grammar
 * itself. What it writes back loses nothing:
 *  - a row the person did not touch is saved exactly as the device's settings
 *    held it (`written`);
 *  - a row the form cannot show (a reply written in the driver format, a row
 *    the server cannot read) is saved as written, or removed;
 *  - a row the person edited is its kept keys (a command's params and
 *    headers, a reply's value map) with the form's fields over them.
 * `tests/fixtures/own_protocol_rows_cases.json` holds both halves: the server
 * to the rows it reads, this module to the settings it saves.
 */
import type { OwnProtocolRow, OwnProtocolRows } from "../../api/types";

export type RespMode = "contains" | "prefix_number" | "prefix_text" | "regex" | "json";

/** The fields each reply mode writes, as the server reads them
 *  (inline_protocol.RESPONSE_FIELDS). */
export const RESPONSE_FIELDS: Record<RespMode, readonly string[]> = {
  contains: ["text", "state", "value", "type"],
  prefix_number: ["prefix", "state", "type"],
  prefix_text: ["prefix", "state", "type"],
  regex: ["pattern", "group", "state", "type"],
  json: ["field", "state", "type"],
};

export type CommandRow = {
  key: string;
  name: string;
  label: string;
  send: string;
  method: string;
  path: string;
  body: string;
  poll: boolean;
  /** What the server read of this row; null for one added here. */
  source: OwnProtocolRow | null;
  /** Changed here since the server read it (always true for an added row). */
  edited: boolean;
  problems: string[];
};

export type ResponseRow = {
  key: string;
  /** null: a row the form cannot show, saved as written. */
  mode: RespMode | null;
  state: string;
  type: string;
  text: string;
  /** As read (a reply may set true or a number); text once typed over. */
  value: unknown;
  prefix: string;
  pattern: string;
  /** As read (a number, or what was written in its place); a number once typed. */
  group: unknown;
  field: string;
  source: OwnProtocolRow | null;
  edited: boolean;
  problems: string[];
};

let keySeq = 0;
export const nextKey = () => `row${++keySeq}`;

export function slugify(s: string): string {
  return (
    s
      .toLowerCase()
      .trim()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 48) || "command"
  );
}

const text = (value: unknown, fallback = ""): string =>
  value === undefined || value === null ? fallback : String(value);

export function newCommandRow(patch: Partial<CommandRow> = {}): CommandRow {
  return {
    key: nextKey(), name: "", label: "", send: "", method: "GET", path: "", body: "",
    poll: false, source: null, edited: true, problems: [], ...patch,
  };
}

export function newResponseRow(): ResponseRow {
  return {
    key: nextKey(), mode: "contains", state: "", type: "string", text: "", value: "",
    prefix: "", pattern: "", group: 1, field: "", source: null, edited: true, problems: [],
  };
}

function commandRow(row: OwnProtocolRow): CommandRow {
  const f = row.fields;
  const name = String(row.key);
  return newCommandRow({
    name,
    label: text(f.label, name),
    send: text(f.send),
    method: text(f.method, "GET").toUpperCase(),
    path: text(f.path),
    body: text(f.body),
    poll: f.poll === true,
    source: row,
    edited: false,
    problems: row.problems,
  });
}

function responseRow(row: OwnProtocolRow): ResponseRow {
  const f = row.fields;
  const mode = row.form && row.form in RESPONSE_FIELDS ? (row.form as RespMode) : null;
  return {
    ...newResponseRow(),
    mode,
    state: text(f.state),
    type: text(f.type, mode === "prefix_number" ? "number" : "string"),
    text: text(f.text),
    value: f.value ?? "",
    prefix: text(f.prefix),
    pattern: text(f.pattern),
    group: f.group ?? 1,
    field: text(f.field),
    source: row,
    edited: false,
    problems: row.problems,
  };
}

/** The editor's rows for what the server read. */
export function rowsFromServer(rows: OwnProtocolRows): {
  commands: CommandRow[];
  responses: ResponseRow[];
} {
  return { commands: rows.commands.map(commandRow), responses: rows.responses.map(responseRow) };
}

/** A row added here that nothing was typed into, which saving leaves out. */
function blankCommand(r: CommandRow): boolean {
  return !r.source && !(r.name || r.label).trim();
}

function blankResponse(r: ResponseRow): boolean {
  if (r.source) return false;
  return ![r.state, r.text, text(r.value), r.prefix, r.pattern, r.field].some((v) => v.trim());
}

/** A row the server read that Save writes as it was: one not changed
 *  here, or one the form cannot show. */
function keptAsWritten(r: CommandRow | ResponseRow): boolean {
  if (!r.source) return false;
  return !r.edited || r.source.form === null;
}

/** An HTTP command's request, as the form edits it. */
function requestFields(r: CommandRow): Record<string, unknown> {
  return { method: r.method || "GET", path: r.path || "/", ...(r.body.trim() ? { body: r.body } : {}) };
}

function commandWritten(r: CommandRow, name: string, isHttp: boolean): Record<string, unknown> {
  const { poll: _poll, ...held } = { ...r.source?.kept, ...r.source?.fields };
  // The form edits an HTTP command's body (a blank one is left out); any
  // other command keeps one as it was.
  if (isHttp) delete held.body;
  return {
    ...held,
    label: r.label || name,
    ...(isHttp ? requestFields(r) : { send: r.send }),
    ...(r.poll ? { poll: true } : {}),
  };
}

function responseWritten(r: ResponseRow & { mode: RespMode }): Record<string, unknown> {
  const fields: Record<string, unknown> = {
    text: r.text, state: r.state, value: r.value, type: r.type,
    prefix: r.prefix, pattern: r.pattern, group: r.group, field: r.field,
  };
  const out: Record<string, unknown> = { ...r.source?.kept, mode: r.mode };
  for (const f of RESPONSE_FIELDS[r.mode]) out[f] = fields[f];
  return out;
}

export type BuiltProtocol = {
  commands: Record<string, unknown>;
  responses: unknown[];
  /** Each command row's name in `commands`, and each reply row's place in
   *  `responses`, by the row's key: where the server's answer about the
   *  saved rows lands. */
  commandNames: Record<string, string>;
  responsePlaces: Record<string, number>;
};

/** A name no other command has: `base`, else `base_2`, `base_3`... */
function freeName(base: string, used: Set<string>): string {
  let name = base;
  for (let i = 2; used.has(name); i++) name = `${base}_${i}`;
  used.add(name);
  return name;
}

function buildCommands(rows: CommandRow[], isHttp: boolean) {
  const commands: Record<string, unknown> = {};
  const commandNames: Record<string, string> = {};
  const used = new Set(rows.filter(keptAsWritten).map((r) => String(r.source!.key)));
  for (const r of rows) {
    if (keptAsWritten(r)) {
      commandNames[r.key] = String(r.source!.key);
      commands[commandNames[r.key]] = r.source!.written;
    } else if (!blankCommand(r)) {
      commandNames[r.key] = freeName((r.name || slugify(r.label)).trim(), used);
      commands[commandNames[r.key]] = commandWritten(r, commandNames[r.key], isHttp);
    }
  }
  return { commands, commandNames };
}

function buildResponses(rows: ResponseRow[]) {
  const responses: unknown[] = [];
  const responsePlaces: Record<string, number> = {};
  for (const r of rows) {
    const written = keptAsWritten(r) ? r.source!.written : r.mode && !blankResponse(r) ? responseWritten({ ...r, mode: r.mode }) : undefined;
    if (written !== undefined) responsePlaces[r.key] = responses.push(written) - 1;
  }
  return { responses, responsePlaces };
}

/** The device's own commands and replies the rows save as. */
export function buildProtocol(
  commandRows: CommandRow[],
  responseRows: ResponseRow[],
  isHttp: boolean
): BuiltProtocol {
  return { ...buildCommands(commandRows, isHttp), ...buildResponses(responseRows) };
}

/** The rows with what the server said of the saved ones (`read`, the rows
 *  `built` saves as, read back) in place of what each said before. */
export function withProblems<T extends CommandRow | ResponseRow>(
  rows: T[],
  read: OwnProtocolRow[],
  placeOf: Record<string, string | number>
): T[] {
  const said = new Map(read.map((row) => [String(row.key), row.problems]));
  return rows.map((r) => {
    const place = placeOf[r.key];
    return { ...r, problems: place === undefined ? [] : said.get(String(place)) ?? [] };
  });
}
