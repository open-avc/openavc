/** Saying in the Driver Builder that a state variable named like a password
 *  holds no secret, and which variables are asked. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { DriverDefinition } from "../../api/types";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";
import { ChildEntityTypesEditor } from "./ChildEntityTypesEditor";
import { StateVariableEditor } from "./StateVariableEditor";
import { maskedByName, offersNotSecret } from "./maskedReading";

// The platform's case table (tests/test_reading_marked_not_secret.py runs it
// against utils/secret_exits.py). Read off disk: it lives outside this project.
type Case = { name: string; masked: boolean };
const corpusPath = resolve(process.cwd(), "../../../tests/fixtures/masked_state_name_cases.json");
const cases: Case[] = JSON.parse(readFileSync(corpusPath, "utf-8")).cases;

let draft: DriverDraft;
function Builder({ start, editor: Editor }: { start: Partial<DriverDefinition>; editor: typeof StateVariableEditor }) {
  const [held, setHeld] = useState({ id: "acme", state_variables: {}, ...start } as unknown as DriverDraft);
  draft = held;
  return <Editor draft={held} onUpdate={(partial) => setHeld({ ...held, ...partial } as DriverDraft)} />;
}

const box = (name: string) => screen.queryByTestId(`variable-not-secret-${name}`) as HTMLInputElement | null;

describe("the names whose value is masked", () => {
  it.each(cases)("$name: $masked", ({ name, masked }) => {
    expect(maskedByName(name)).toBe(masked);
  });

  it("asks nothing of a yes/no, which always shows, and keeps a mark that is there", () => {
    expect(offersNotSecret("token", { type: "string" })).toBe(true);
    expect(offersNotSecret("private", { type: "boolean" })).toBe(false);
    expect(offersNotSecret("preset", { type: "string", secret: false })).toBe(true);
  });
});

describe("the box", () => {
  it("is offered on a masked name alone, and writes and removes the mark", () => {
    render(
      <Builder
        editor={StateVariableEditor}
        start={{ state_variables: { token: { type: "string", label: "Token" }, mode: { type: "string", label: "Mode" } } }}
      />,
    );
    expect(box("mode")).toBeNull();
    expect(box("token")!.checked).toBe(false);
    expect(screen.getByText(/show this value as \*\*\* because of its name/)).toBeTruthy();
    fireEvent.click(box("token")!);
    expect(draft.state_variables.token).toEqual({ type: "string", label: "Token", secret: false });
    expect(box("token")!.checked).toBe(true);
    expect(screen.getByText(/problem reports show this value\. Clear this/)).toBeTruthy();
    fireEvent.click(box("token")!);
    expect(draft.state_variables.token).toEqual({ type: "string", label: "Token" });
  });

  it("is on a child type's variables too", () => {
    render(
      <Builder
        editor={ChildEntityTypesEditor as typeof StateVariableEditor}
        start={{ child_entity_types: { preset: { label: "Preset", state_variables: { token: { type: "string" } } } } }}
      />,
    );
    fireEvent.click(box("token")!);
    expect(draft.child_entity_types!.preset.state_variables!.token).toEqual({ type: "string", secret: false });
  });
});
