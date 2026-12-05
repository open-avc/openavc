// The sentence under a schedule and on its trigger card: it says only what the
// cron says, and shows the cron as written when it cannot put it in words.

import { describe, it, expect } from "vitest";
import { describeCron } from "./triggerHelpers";

describe("describeCron", () => {
  it.each([
    ["", "No schedule"],
    ["0 * * * *", "Every hour"],
    ["0 0 * * *", "Every day at 00:00"],
    ["5 9 * * *", "Every day at 09:05"],
    ["0 8 * * 1-5", "Weekdays at 08:00"],
    ["0 12 * * 0,6", "Weekends at 12:00"],
    ["0 9 * * 1,3", "Mon, Wed at 09:00"],
    ["0 9 * * 5,7", "Fri, Sun at 09:00"],
    ["@daily", "Every day at 00:00"],
    ["@hourly", "Every hour"],
  ])("words %j as %j", (cron, words) => {
    expect(describeCron(cron)).toBe(words);
  });

  it.each([
    ["0 9 1 * *", "The 1st of every month at 09:00"],
    ["0 9 2 * *", "The 2nd of every month at 09:00"],
    ["0 9 3 * *", "The 3rd of every month at 09:00"],
    ["0 9 11 * *", "The 11th of every month at 09:00"],
    ["0 9 22 * *", "The 22nd of every month at 09:00"],
    ["0 9 31 * *", "The 31st of every month at 09:00"],
    ["0 9 L * *", "The last day of every month at 09:00"],
    ["0 8 * * 1#1", "The first Monday of every month at 08:00"],
    ["0 8 * * 5#3", "The third Friday of every month at 08:00"],
    ["@monthly", "The 1st of every month at 00:00"],
  ])("names the day of the month in %j", (cron, words) => {
    expect(describeCron(cron)).toBe(words);
  });

  it.each([
    "0 0 1 jan *",
    "0 9 1 6 *",
    "@yearly",
    "*/15 8-17 * * 1-5",
    "0 8-17 * * *",
    "0 8 1-7 * 1",
    "0 9 1,15 * *",
    "0 8 * * mon-fri",
    "0 8 * * * 30",
  ])("shows %j as written, since it says more than the sentence would", (cron) => {
    expect(describeCron(cron)).toBe(cron);
  });
});
