// The cron corpus, the one `tests/test_cron_rule.py` holds the server's rule
// and the scheduler to: the editor calls a cron valid exactly when the
// scheduler runs it.

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { cronFault, isValidCron } from "./cronRule";

type Corpus = Record<"valid" | "unreadable" | "never_due" | "random", string[]>;

// Read off disk rather than imported: the corpus lives outside this Vite
// project, and vitest runs with openavc/web/programmer as the cwd.
const corpus: Corpus = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/cron_cases.json"), "utf-8"),
);

const GROUPS = ["valid", "unreadable", "never_due", "random"] as const;
const rows = GROUPS.flatMap((group) => corpus[group].map((cron) => ({ group, cron })));

describe("cron corpus", () => {
  it("has rows of every kind", () => {
    for (const group of GROUPS) expect(corpus[group].length).toBeGreaterThan(0);
  });

  it.each(rows)("sorts $cron as $group", ({ group, cron }) => {
    expect(cronFault(cron)).toBe(group === "valid" ? null : group);
    expect(isValidCron(cron)).toBe(group === "valid");
  });
});
