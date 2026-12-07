import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { configValueAt, schemaFields, withConfigValueAt } from "./pluginSchemaFields";

/**
 * The settings form walks a plugin's CONFIG_SCHEMA as the platform does
 * (`plugin_config.schema_fields`): the same fields, by their path through
 * groups, the same groups and logins, and each value read where the
 * platform reads it. One case file holds both.
 */
type Case = {
  name: string;
  schema: unknown;
  config: Record<string, unknown>;
  fields: { path: string[]; group: boolean; login: boolean }[];
  values: Record<string, unknown>;
};

// Read off disk: the case file lives outside this Vite project, and vitest
// runs with openavc/web/programmer as its cwd.
const { cases }: { cases: Case[] } = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/plugin_schema_field_cases.json"), "utf-8"),
);

describe("schemaFields", () => {
  it.each(cases.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    const fields = schemaFields(c.schema);
    expect(fields.map((f) => ({ path: f.path, group: f.isGroup, login: f.isLogin }))).toEqual(c.fields);

    const values: Record<string, unknown> = {};
    for (const f of fields.filter((f) => !f.isGroup)) {
      const value = configValueAt(c.config, f.path);
      if (value !== undefined) values[f.path.join(".")] = value;
    }
    expect(values).toEqual(c.values);
  });
});

describe("withConfigValueAt", () => {
  it("sets a value inside a group and leaves the rest as it was", () => {
    const config = { host: "h", connection: { port: 1, api_key: "old" } };
    expect(withConfigValueAt(config, ["connection", "api_key"], "k")).toEqual({
      host: "h",
      connection: { port: 1, api_key: "k" },
    });
    expect(config.connection.api_key).toBe("old");
  });

  it("makes a group that is not saved as an object", () => {
    expect(withConfigValueAt({ connection: "10.0.0.5" }, ["connection", "host"], "h")).toEqual({
      connection: { host: "h" },
    });
    expect(withConfigValueAt({}, ["a", "b", "c"], true)).toEqual({ a: { b: { c: true } } });
  });
});
