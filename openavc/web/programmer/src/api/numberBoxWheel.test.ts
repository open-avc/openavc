/**
 * @vitest-environment jsdom
 *
 * A wheel turned over a number box that has the cursor takes the cursor from
 * it, so the browser scrolls instead of stepping the number. This DOM does
 * not step a number on a wheel at all; tests/e2e/test_number_box_wheel.py
 * holds the stepping itself in Chromium.
 */
import { afterEach, describe, expect, it } from "vitest";
import { keepNumbersStillOnWheel } from "./numberBoxWheel";

let stops: Array<() => void> = [];

afterEach(() => {
  for (const stop of stops) stop();
  stops = [];
  document.body.innerHTML = "";
});

function box(type: string): HTMLInputElement {
  const input = document.createElement("input");
  input.type = type;
  document.body.appendChild(input);
  return input;
}

function wheelOver(target: Element): void {
  target.dispatchEvent(new WheelEvent("wheel", { deltaY: 100, bubbles: true }));
}

describe("keepNumbersStillOnWheel", () => {
  it("takes the cursor from the number box the wheel turns over", () => {
    stops.push(keepNumbersStillOnWheel(document));
    const port = box("number");
    port.focus();
    wheelOver(port);
    expect(document.activeElement).not.toBe(port);
  });

  it("commits a number still being typed, as a click elsewhere would", () => {
    stops.push(keepNumbersStillOnWheel(document));
    const port = box("number");
    const committed: string[] = [];
    port.addEventListener("blur", () => committed.push(port.value));
    port.focus();
    port.value = "23";
    wheelOver(port);
    expect(committed).toEqual(["23"]);
  });

  it("leaves the cursor in a number box when the wheel turns over something else", () => {
    stops.push(keepNumbersStillOnWheel(document));
    const port = box("number");
    const elsewhere = document.createElement("div");
    document.body.appendChild(elsewhere);
    port.focus();
    wheelOver(elsewhere);
    expect(document.activeElement).toBe(port);
  });

  it("leaves a text box alone", () => {
    stops.push(keepNumbersStillOnWheel(document));
    const name = box("text");
    name.focus();
    wheelOver(name);
    expect(document.activeElement).toBe(name);
  });

  it("covers a number box added after it started", () => {
    stops.push(keepNumbersStillOnWheel(document));
    const later = box("number");
    later.focus();
    wheelOver(later);
    expect(document.activeElement).not.toBe(later);
  });

  it("does nothing once stopped", () => {
    keepNumbersStillOnWheel(document)();
    const port = box("number");
    port.focus();
    wheelOver(port);
    expect(document.activeElement).toBe(port);
  });
});
