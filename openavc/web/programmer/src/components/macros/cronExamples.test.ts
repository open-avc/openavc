// The schedule editor's common examples run as their labels say.

import { describe, it, expect } from "vitest";
import { CRON_EXAMPLES, CRON_PRESETS, isValidCron } from "./triggerHelpers";

const restricted = (field: string) => field !== "*" && field !== "?";

describe("the schedule editor's examples", () => {
  it.each(CRON_EXAMPLES)("$label is a cron the scheduler runs", ({ cron }) => {
    expect(isValidCron(cron)).toBe(true);
  });

  // A cron that sets both runs on either: 0 8 1-7 * 1 runs on the 1st to the
  // 7th and on every Monday, which no example's label means.
  it.each(CRON_EXAMPLES)("$label does not set both the day of the month and the weekday", ({ cron }) => {
    const [, , dom, , dow] = cron.split(" ");
    expect(restricted(dom) && restricted(dow)).toBe(false);
  });

  it("names the first Monday with the nth-weekday form", () => {
    const first = CRON_EXAMPLES.find((ex) => ex.label.startsWith("First Monday"));
    expect(first?.cron).toBe("0 8 * * 1#1");
  });

  it.each(CRON_PRESETS.filter((p) => p.label !== "Custom"))("the $label preset makes a cron the scheduler runs", (preset) => {
    expect(isValidCron(preset.make(18, 30))).toBe(true);
  });
});
