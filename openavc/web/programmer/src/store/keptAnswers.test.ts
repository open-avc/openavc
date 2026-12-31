import { afterEach, describe, expect, it, vi } from "vitest";
import { NO_DRAFT, type Draft } from "./collectionAnswers";
import { keepAnswers, readAnswers } from "./keptAnswers";

// What was picked in the windows of collection questions, from one load of the
// page to the next.

const KEY = "openavc_collection_answers";
const picked = (value: string): Draft => ({ ...NO_DRAFT, answers: { "device:amp": value } });

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("what has been picked", () => {
  it("is there when the page is loaded again", () => {
    keepAnswers({ "add c1": picked("bar") });
    expect(readAnswers()).toEqual({ "add c1": picked("bar") });
  });

  it("goes for the window used longest ago once there are many", () => {
    const many = Object.fromEntries(Array.from({ length: 31 }, (_, i) => [`add c${i}`, picked("bar")]));
    const kept = Object.keys(keepAnswers(many));
    expect([kept.length, kept[0], kept[29]]).toEqual([30, "add c1", "add c30"]);
    expect(Object.keys(readAnswers())).toEqual(kept);
  });

  it("is nothing when what is kept cannot be read", () => {
    for (const held of ["{", "null", "[1]", JSON.stringify({ "add c1": { answers: {} } })]) {
      localStorage.setItem(KEY, held);
      expect(readAnswers()).toEqual({});
    }
  });

  it("lasts as long as the page does when the browser keeps nothing", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("full"); });
    expect(keepAnswers({ "add c1": picked("bar") })).toEqual({ "add c1": picked("bar") });
  });
});
