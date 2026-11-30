import { describe, expect, it } from "vitest";

import type { DriverCommandDef, DriverDefinition } from "../../api/types";
import { validateDriverSafely } from "./validateDriver";

function draft(
  commands: Record<string, DriverCommandDef>,
  extra: Partial<DriverDefinition> = {},
): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    manufacturer: "Acme",
    category: "utility",
    version: "1.0.0",
    author: "Acme",
    description: "An Acme widget.",
    transport: "tcp",
    commands,
    ...extra,
  };
}

const said = (d: DriverDefinition, token: string) =>
  validateDriverSafely(d, [], d.id)
    .filter((i) => i.message.includes(`{${token}}`))
    .map((i) => i.message);

describe("a command's placeholders are the platform's to judge", () => {
  // The validate route says them (openavc/drivers/unjudged_placeholders.py
  // for a command with no params, the checker for one with params), so the
  // Builder adds nothing of its own for any command.
  it("adds nothing for a command with params or without", () => {
    expect(
      said(
        draft({
          set_level: { send: "LVL {param1}\r", params: { lvl: { type: "integer" } } },
          sign_in: { send: "AUTH {param1}\r" },
          fetch: { method: "GET", path: "/level", query_params: { v: "{param1}" } },
          gain: { address: "/gain", args: [{ type: "f", value: "{param1}" }] },
        }),
        "param1",
      ),
    ).toEqual([]);
  });
});

describe("a computed field is worked out from the device's running config", () => {
  it("reads a connection field the driver does not declare", () => {
    // The project's connections table layers host, port and the login over
    // the driver's config before the computed fields are worked out.
    expect(
      said(draft({}, { config_derived: { login: "{username}:{password}" } }), "password"),
    ).toEqual([]);
  });

  it("says a name that is neither a config field nor a connection field is empty", () => {
    expect(said(draft({}, { config_derived: { key: "K{api_key}" } }), "api_key")).toHaveLength(1);
  });

  it("says a computed field named after a connection field replaces it", () => {
    const issues = validateDriverSafely(
      draft({}, { config_derived: { password: "{host}" } }),
      [],
      "acme_widget",
    ).filter((i) => i.field === "config_derived.password");
    expect(issues.map((i) => i.message)).toEqual([
      'Computed field "password" has the same name as a config field. The computed value silently replaces the configured one when the device connects. Rename one of them.',
    ]);
  });
});

describe("a link URL is filled from the device's running config", () => {
  it("reads a connection field, and says a name the config cannot hold", () => {
    const d = draft({}, {
      actions: [{ id: "open_ui", kind: "link", label: "Open", url: "https://{username}@{host}/{token}" }],
    });
    expect(said(d, "username")).toEqual([]);
    expect(said(d, "token")).toHaveLength(1);
  });
});
