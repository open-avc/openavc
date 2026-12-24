import { describe, it, expect, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

// Whether a reply rule's pattern is valid is the platform's call: the driver
// runs it through Python's regular expressions, and the editor shows what the
// platform's check says (the validate route) in the rule's own card. The
// browser's regular expressions read some patterns differently, an inline
// flag or a (?P<name>...) group, so they judge nothing here.

import { ResponseBuilder } from "./ResponseBuilder";
import type { ValidationIssue } from "./validateDriver";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

function draft(patterns: string[], json: number[] = []): DriverDraft {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    state_variables: { level: { type: "integer", label: "Level" } },
    commands: {},
    responses: patterns.map((match, i) =>
      json.includes(i)
        ? { json: true, set: { level: "level" } }
        : { match, set: { level: "$1" } },
    ),
    polling: {},
  } as unknown as DriverDraft;
}

function issue(
  field: string,
  message: string,
  severity: ValidationIssue["severity"] = "error",
): ValidationIssue {
  return { severity, section: "behavior", field, message };
}

const card = (n: number) => screen.getByRole("group", { name: `Response Rule ${n}` });
const patternBox = (n: number) => within(card(n)).getByPlaceholderText("e.g., In(\\d+) All");

describe("A reply rule's pattern", () => {
  it("that the platform reads is not called invalid", () => {
    render(
      <ResponseBuilder
        draft={draft(["(?i)lvl=(\\d+)", "(?P<v>\\d+)"])}
        onUpdate={vi.fn()}
        issues={[]}
      />,
    );
    expect(screen.queryByText(/invalid/i)).toBeNull();
    expect(patternBox(1)).not.toHaveAttribute("aria-invalid", "true");
    expect(patternBox(2)).not.toHaveAttribute("aria-invalid", "true");
  });

  it("shows what the platform says about its rule in that rule's card", () => {
    const words = "Response Rule 2: throttle must be a positive number of seconds";
    render(
      <ResponseBuilder
        draft={draft(["OK", "LVL=(\\d+)"])}
        onUpdate={vi.fn()}
        issues={[issue("responses[1]", words)]}
      />,
    );
    expect(within(card(2)).getByText(words)).toBeInTheDocument();
    expect(within(card(1)).queryByText(words)).toBeNull();
    expect(patternBox(2)).not.toHaveAttribute("aria-invalid", "true");
  });

  it("is marked, with the words beside it, when the platform's issue is the pattern's", () => {
    const words = "Response Rule 1: invalid regex '(?<n>\\d+)': unknown extension ?<n at position 1";
    render(
      <ResponseBuilder
        draft={draft(["(?<n>\\d+)", "OK"])}
        onUpdate={vi.fn()}
        issues={[issue("responses[0].match", words)]}
      />,
    );
    expect(patternBox(1)).toHaveAttribute("aria-invalid", "true");
    expect(within(card(1)).getByText(words)).toBeInTheDocument();
    expect(patternBox(2)).not.toHaveAttribute("aria-invalid", "true");
  });

  it("is not marked for a warning, which still shows", () => {
    const words = "this pattern also matches an empty reply";
    render(
      <ResponseBuilder
        draft={draft(["(\\d*)"])}
        onUpdate={vi.fn()}
        issues={[issue("responses[0].match", words, "warning")]}
      />,
    );
    expect(patternBox(1)).not.toHaveAttribute("aria-invalid", "true");
    expect(within(card(1)).getByText(words)).toBeInTheDocument();
  });

  it("keeps a rule's issue in its card when the rule has no pattern box", () => {
    const words = "Response Rule 1: a JSON rule has nothing to read";
    render(
      <ResponseBuilder
        draft={draft([""], [0])}
        onUpdate={vi.fn()}
        issues={[issue("responses[0].match", words)]}
      />,
    );
    expect(within(card(1)).getByText(words)).toBeInTheDocument();
  });

  it("takes no issue from a rule whose number only starts the same", () => {
    const patterns = Array.from({ length: 11 }, (_, i) => `R${i}=(\\d+)`);
    const words = "Response Rule 11: invalid regex";
    render(
      <ResponseBuilder
        draft={draft(patterns)}
        onUpdate={vi.fn()}
        issues={[issue("responses[10]", words)]}
      />,
    );
    expect(within(card(11)).getByText(words)).toBeInTheDocument();
    expect(within(card(2)).queryByText(words)).toBeNull();
  });
});
