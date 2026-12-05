import { describe, expect, it } from "vitest";
import { infoScreenMode } from "./deckHelpers";

// The Info Screen editor opens on what the deck draws (deckReaders'
// infoIdleMode, held to the plugin), and keeps the kind of content the author
// picked while it is still empty and the deck still shows the clock, so
// picking "A live state value" or "Static text" stays picked until it is
// filled in.
describe("the Info Screen editor's mode", () => {
  const cases: [string, unknown, string][] = [
    ["nothing set", undefined, "clock"],
    ["the clock asked for, with a key beside it", { source: "clock", key: "var.x" }, "clock"],
    ["blank", { source: "blank", key: "var.x" }, "blank"],
    ["a label source alone, which the deck draws", { label_source: "var.x" }, "state"],
    ["a value source alone, which the deck draws", { value_source: "var.x" }, "state"],
    ["a meter turned on, which the deck draws", { meter: true }, "state"],
    ["a state picked and not filled in", { source: "state", key: "" }, "state"],
    ["text picked and not filled in", { source: "text" }, "text"],
    ["text", { source: "text", text: "Hi" }, "text"],
    ["two items", { items: [{}, {}] }, "items"],
    ["items that are not objects", { items: ["a"] }, "items"],
    ["an item list emptied beside an icon, which the deck draws as one", { items: [], icon: "mic" }, "state"],
    ["an unknown source", { source: "weird" }, "clock"],
  ];
  for (const [name, info, mode] of cases) {
    it(name, () => expect(infoScreenMode(info)).toBe(mode));
  }
});
