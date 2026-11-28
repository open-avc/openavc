/**
 * @vitest-environment jsdom
 * @vitest-environment-options { "url": "http://localhost:8080/tunnel/t1/programmer/" }
 *
 * A Programmer opened through Remote Access says when somebody touches or
 * types on it, at most once a minute, and so does a panel it frames; the
 * session's idle time is counted from the last one. On the system's own
 * address it says nothing.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  PERSON_HERE,
  PERSON_HERE_EVERY_MS,
  PERSON_HERE_FROM_PANEL,
  startPersonHere,
  watchForPerson,
} from "./personHere";
import * as ws from "./wsClient";

let stops: Array<() => void> = [];

afterEach(() => {
  for (const stop of stops) stop();
  stops = [];
  vi.restoreAllMocks();
  window.history.replaceState({}, "", "/tunnel/t1/programmer/");
});

/** A watch on this window with its own clock; `told` counts the notes. */
function watching(answer = () => true) {
  const clock = { now: 1_000_000 };
  const told = { count: 0 };
  stops.push(watchForPerson(window, () => {
    const left = answer();
    if (left) told.count += 1;
    return left;
  }, () => clock.now));
  return { clock, told };
}

function press() {
  window.dispatchEvent(new Event("pointerdown"));
}

function fromPanel(data: unknown, origin = window.location.origin) {
  const frame = { postMessage() {} } as unknown as Window;
  window.dispatchEvent(new MessageEvent("message", { data, origin, source: frame }));
}

describe("a person's input", () => {
  it("tells at the first input and not again within the minute", () => {
    const { clock, told } = watching();
    press();
    expect(told.count).toBe(1);
    clock.now += PERSON_HERE_EVERY_MS - 1;
    press();
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
    expect(told.count).toBe(1);
  });

  it("tells again at the first input after a quiet minute", () => {
    const { clock, told } = watching();
    press();
    clock.now += PERSON_HERE_EVERY_MS;
    window.dispatchEvent(new WheelEvent("wheel"));
    expect(told.count).toBe(2);
  });

  it("tries again at the next input when the note could not leave", () => {
    let open = false;
    const { told } = watching(() => open);
    press();
    expect(told.count).toBe(0);
    open = true;
    press();
    expect(told.count).toBe(1);
  });

  it("is not a pointer moving over the page", () => {
    const { told } = watching();
    window.dispatchEvent(new Event("pointermove"));
    window.dispatchEvent(new Event("mousemove"));
    expect(told.count).toBe(0);
  });

  it("stops when the watch is stopped", () => {
    const told = { count: 0 };
    const stop = watchForPerson(window, () => { told.count += 1; return true; });
    stop();
    press();
    expect(told.count).toBe(0);
  });
});

describe("a panel this page frames", () => {
  it("counts its word, posted from this origin", () => {
    const { told } = watching();
    fromPanel({ type: PERSON_HERE_FROM_PANEL });
    expect(told.count).toBe(1);
  });

  it("does not count another origin's, nor another message", () => {
    const { told } = watching();
    fromPanel({ type: PERSON_HERE_FROM_PANEL }, "http://elsewhere.example");
    fromPanel({ type: "openavc:editor-ready" });
    fromPanel("openavc:person-here");
    fromPanel(null);
    expect(told.count).toBe(0);
  });
});

describe("where it runs", () => {
  it("sends person.here on the socket through Remote Access", () => {
    const send = vi.spyOn(ws, "send").mockReturnValue(true);
    const stop = startPersonHere();
    expect(stop).not.toBeNull();
    stops.push(stop!);
    press();
    expect(send).toHaveBeenCalledWith({ type: PERSON_HERE });
  });

  it("says nothing on the system's own address", () => {
    window.history.replaceState({}, "", "/programmer/");
    const send = vi.spyOn(ws, "send").mockReturnValue(true);
    expect(startPersonHere()).toBeNull();
    press();
    expect(send).not.toHaveBeenCalled();
  });
});
