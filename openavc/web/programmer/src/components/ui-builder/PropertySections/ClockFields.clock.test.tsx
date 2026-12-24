import { render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import type { UIElement } from "../../../api/types";
import { ClockFields } from "./ClockFields";

// The Format box's placeholder is the format the panel draws for a clock left
// blank: the project schema's, by the clock's mode. The three durations read no
// format at all, so they offer no Format box and none of its token help.

type Case = { name: string; mode?: unknown; expected: string | null; timezone: boolean };

// The same table tests/test_clock_format_parity.py runs through the project
// schema and the panel. Read off disk: it lives outside this Vite project, and
// vitest runs with openavc/web/programmer as the cwd.
const casesPath = resolve(process.cwd(), "../../../tests/fixtures/clock_format_cases.json");
const cases: Case[] = JSON.parse(readFileSync(casesPath, "utf-8")).cases;

function drawn(element: UIElement): { box: HTMLInputElement | null; tokens: boolean } {
  const { container } = render(<ClockFields element={element} onChange={() => {}} />);
  const label = [...container.querySelectorAll("label")].find((n) => n.textContent === "Format");
  const box = label?.parentElement?.querySelector("input") ?? null;
  return { box, tokens: container.textContent?.includes("Tokens:") ?? false };
}

describe("the clock's Format box", () => {
  it.each(cases)("$name", ({ mode, expected }) => {
    const element = { id: "c", type: "clock", ...(mode === undefined ? {} : { clock_mode: mode }) } as UIElement;
    const { box, tokens } = drawn(element);
    // A mode that reads no format has no box to type one in.
    expect(box?.getAttribute("placeholder") ?? null).toBe(expected);
    expect(box !== null).toBe(expected !== null);
    expect(tokens).toBe(expected !== null);
    expect(box?.value ?? "").toBe("");
  });

  it("is a format the author wrote, shown as written", () => {
    const { box } = drawn({ id: "c", type: "clock", clock_mode: "date", format: "D MMM" } as UIElement);
    expect(box?.value).toBe("D MMM");
  });
});

// The panel reads a clock's timezone for the time, the date and a countdown's
// target, and the box is offered in those modes only.
describe("the clock's Timezone box", () => {
  it.each(cases)("$name", ({ mode, timezone }) => {
    const element = {
      id: "c", type: "clock", timezone: "Asia/Tokyo", ...(mode === undefined ? {} : { clock_mode: mode }),
    } as UIElement;
    const { container } = render(<ClockFields element={element} onChange={() => {}} />);
    const label = [...container.querySelectorAll("label")].find((n) => n.textContent === "Timezone");
    expect(label?.parentElement?.querySelector("input")?.value).toBe(timezone ? "Asia/Tokyo" : undefined);
    expect(container.textContent?.includes("IANA timezone names")).toBe(timezone);
  });
});
