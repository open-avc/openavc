/**
 * @vitest-environment jsdom
 * @vitest-environment-options { "url": "http://localhost:8080/tunnel/t1/simulator/" }
 *
 * The Simulator opened through Remote Access says when somebody touches or
 * types on it, at most once a minute; on the system's own address it says
 * nothing.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { PERSON_HERE, PERSON_HERE_EVERY_MS, startPersonHere, watchForPerson } from "./personHere";
import * as sim from "./useSimStore";

let stops: Array<() => void> = [];

afterEach(() => {
  for (const stop of stops) stop();
  stops = [];
  vi.restoreAllMocks();
});

function press() {
  window.dispatchEvent(new Event("pointerdown"));
}

describe("a person's input", () => {
  it("tells once a minute, and again at the next input when a note could not leave", () => {
    const clock = { now: 1_000_000 };
    let open = false;
    let told = 0;
    stops.push(watchForPerson(window, () => { if (open) told += 1; return open; }, () => clock.now));
    press();
    expect(told).toBe(0);
    open = true;
    press();
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
    expect(told).toBe(1);
    clock.now += PERSON_HERE_EVERY_MS;
    window.dispatchEvent(new WheelEvent("wheel"));
    expect(told).toBe(2);
    window.dispatchEvent(new Event("pointermove"));
    clock.now += PERSON_HERE_EVERY_MS;
    window.dispatchEvent(new Event("pointermove"));
    expect(told).toBe(2);
  });
});

describe("where it runs", () => {
  it("sends person.here on the Simulator's socket through Remote Access", () => {
    const send = vi.spyOn(sim, "sendIfOpen").mockReturnValue(true);
    const stop = startPersonHere("/tunnel/t1");
    expect(stop).not.toBeNull();
    stops.push(stop!);
    press();
    expect(send).toHaveBeenCalledWith({ type: PERSON_HERE });
  });

  it("says nothing on the system's own address", () => {
    const send = vi.spyOn(sim, "sendIfOpen").mockReturnValue(true);
    expect(startPersonHere("")).toBeNull();
    press();
    expect(send).not.toHaveBeenCalled();
  });
});
