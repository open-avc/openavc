import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AuthEditor } from "./AuthEditor";
import type { DriverAuthDef, DriverDefinition } from "../../api/types";

// The Driver Builder half of `prompt_optional`: whether a sign-in prompt that
// never comes fails the connection or leaves the sign-in out. The default is
// written as no key at all.

const LABEL = "If the Username Prompt Never Comes";

function edited(auth: DriverAuthDef, choice: string) {
  const onUpdate = vi.fn();
  const draft = { id: "acme_widget", transport: "tcp", auth } as unknown as DriverDefinition;
  render(<AuthEditor draft={draft} onUpdate={onUpdate} />);
  const picker = screen.getByLabelText(LABEL) as HTMLSelectElement;
  const shown = picker.selectedOptions[0].text;
  return userEvent.selectOptions(picker, choice).then(() => ({
    shown,
    auth: (onUpdate.mock.calls.at(-1)?.[0] as { auth: DriverAuthDef }).auth,
  }));
}

describe("AuthEditor: a prompt that may not come", () => {
  it("shows the default and writes the option, keeping the rest of the block", async () => {
    const got = await edited({ username_prompt: "Password:", timeout_seconds: 5 }, "Connect without signing in");
    expect(got.shown).toBe("Fail the connection");
    expect(got.auth).toEqual({ username_prompt: "Password:", timeout_seconds: 5, prompt_optional: true });
  });

  it("shows the option a driver has and takes it out again", async () => {
    const got = await edited({ username_prompt: "Password:", prompt_optional: true }, "Fail the connection");
    expect(got.shown).toBe("Connect without signing in");
    expect(got.auth.prompt_optional).toBeUndefined();
  });
});
