// The closest icon a warning names, against the cases the server's
// `closest_icon` answers (tests/test_panel_icon_aliases.py).
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { closestIcon } from "./closestIcon";

const cases: Record<string, Record<string, string | null>> = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/closest_icon_cases.json"), "utf-8"),
);

describe.each(Object.entries(cases))("closestIcon: %s", (_, names) => {
  it.each(Object.entries(names))("%s", (name, closest) => {
    expect(closestIcon(name)).toBe(closest);
  });
});
