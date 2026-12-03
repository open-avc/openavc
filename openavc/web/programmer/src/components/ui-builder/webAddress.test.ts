// The Web Page address rule's cases, the ones tests/test_web_frame.py runs
// against the panel's own rule (openavc/web/panel/modules/web.js).

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { ADDRESS_REFUSAL_WORDS, addressRefusal, type AddressRefusal } from "./webAddress";

type Case = { address: unknown; page: string; refusal: AddressRefusal | null };

// Read off disk rather than imported: the cases live outside this Vite
// project, and vitest runs with openavc/web/programmer as the cwd.
const { cases }: { cases: Case[] } = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/web_address_cases.json"), "utf-8"),
);

describe("the Web Page address rule", () => {
  it("has cases of every kind", () => {
    for (const kind of ["none", "not_web", "own", null]) {
      expect(cases.some((c) => c.refusal === kind)).toBe(true);
    }
  });

  it.each(cases)("$address at $page is $refusal", ({ address, page, refusal }) => {
    expect(addressRefusal(address, page)).toBe(refusal);
  });

  it("says why for each address the field can hold and a panel will not show", () => {
    expect(Object.keys(ADDRESS_REFUSAL_WORDS).sort()).toEqual(["not_web", "own"]);
  });
});
