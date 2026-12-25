// Pure helpers behind the binding editor's "Test this action now" button.
//
// Command params can hold $-references. At runtime the engine resolves
// them per param (openavc/core/value_resolver.py): the UI-event tokens
// ($value, $input, $output, $mute, a picked color's) come from the firing interaction, and
// any other $ref reads the state store. A Test click has no firing
// interaction, so sending params raw would put the literal "$value" string
// on the wire — for a text-protocol driver that's a malformed command
// hitting real AV hardware. Instead: resolve state refs from the IDE's
// live state mirror, and refuse to send when a param needs an event token
// (no value exists to send) or names a state key with no current value
// (the runtime would send None) — with a message saying which param and
// why. A control whose values come with an example (a Color Picker's color)
// sends that instead: a test shows the command works, and says what it sent.

import { readableKey } from "../../shared/paramLabel";
import { COLOR_FIELDS, type EventToken } from "./eventTokens";

/** The interaction-scoped tokens resolve_ref takes from the UI event. */
const EVENT_TOKENS = new Set(["value", "input", "output", "mute", ...COLOR_FIELDS].map((name) => `$${name}`));

export type TestParamsResult =
  /** `example` says what was sent in place of the control's own value, when something was. */
  | { ok: true; params: Record<string, unknown>; example?: string }
  | { ok: false; param: string; token: string; reason: "event" | "no_value" };

export function resolveTestParams(
  params: Record<string, unknown>,
  liveState: Record<string, unknown>,
  eventTokens: readonly EventToken[] = [],
): TestParamsResult {
  const resolved: Record<string, unknown> = {};
  const examples = new Map(eventTokens.map((token) => [`$${token.key}`, token.example]));
  const exampleWords = eventTokens.find((token) => token.exampleWords)?.exampleWords;
  let said: string | undefined;
  for (const [name, value] of Object.entries(params)) {
    if (typeof value !== "string" || !value.startsWith("$")) {
      resolved[name] = value;
      continue;
    }
    const example = examples.get(value);
    if (example !== undefined) {
      resolved[name] = example;
      said = exampleWords;
      continue;
    }
    if (EVENT_TOKENS.has(value)) {
      return { ok: false, param: name, token: value, reason: "event" };
    }
    const key = value.slice(1);
    if (!(key in liveState) || liveState[key] === undefined) {
      return { ok: false, param: name, token: value, reason: "no_value" };
    }
    resolved[name] = liveState[key];
  }
  return { ok: true, params: resolved, ...(said ? { example: said } : {}) };
}

/** Human message for a refused test, naming the param and the fix. `name` is
 *  the param as its form shows it (`paramLabel`); without one, its key made
 *  readable. */
export function testBlockedMessage(
  blocked: Extract<TestParamsResult, { ok: false }>,
  name: string = readableKey(blocked.param),
): string {
  if (blocked.reason === "event") {
    return (
      `Can't test: "${name}" uses ${blocked.token}, which only has a ` +
      `value when the panel control fires. Enter a fixed value to test.`
    );
  }
  return (
    `Can't test: "${name}" references ${blocked.token}, ` +
    `which has no current value.`
  );
}
