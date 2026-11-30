import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, it, expect } from "vitest";

import { commandResultText } from "./commandParams";

/** The line for the server's whole reply to Send, as the device page hands it over. */
const sent = (label: string, reply: { success: boolean; result?: unknown }) =>
  commandResultText(label, reply);

// What the device page says after Send: the command went out, and what the
// device answered when the driver hands an answer back. It used to print the
// server's reply as it came, {"success": true, "result": true}.
describe("commandResultText", () => {
  it("says the command was sent when there is no answer to show", () => {
    expect(sent("Power On", { success: true, result: true })).toEqual({ text: "Power On sent." });
    expect(sent("Power On", { success: true, result: null })).toEqual({ text: "Power On sent." });
    expect(sent("Power On", { success: true })).toEqual({ text: "Power On sent." });
  });

  it("adds a short answer in words", () => {
    expect(sent("Get Level", { success: true, result: -12.5 })).toEqual({
      text: "Get Level sent. The device answered: -12.5",
    });
    expect(sent("Get Name", { success: true, result: "Lobby" })).toEqual({
      text: "Get Name sent. The device answered: Lobby",
    });
    expect(sent("Is Muted", { success: true, result: false })).toEqual({
      text: "Is Muted sent. The device answered: No",
    });
  });

  it("shows a structured answer below the line", () => {
    const out = sent("Status", { success: true, result: { power: "on", input: 2 } });
    expect(out.text).toBe("Status sent. The device answered:");
    expect(out.detail).toBe(JSON.stringify({ power: "on", input: 2 }, null, 2));
  });
});

// The server writes the same line for a command sent from the cloud
// (api/error_messages.command_sent_text). Read off disk rather than imported:
// the corpus lives outside this Vite project, and vitest runs with
// openavc/web/programmer as its cwd.
interface SentCase {
  name: string;
  label: string;
  result: unknown;
  text: string;
}
const sentCases: SentCase[] = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/command_sent_cases.json"), "utf-8"),
);

describe("the line the server writes for a command sent from the cloud", () => {
  it("has cases", () => {
    expect(sentCases.length).toBeGreaterThan(0);
  });

  it.each(sentCases.map((c) => [c.name, c] as const))("%s", (_name, c) => {
    expect(commandResultText(c.label, { result: c.result }).text).toBe(c.text);
  });
});
