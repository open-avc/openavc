import { describe, expect, it } from "vitest";
import type { UIElement } from "../../api/types";
import { HONORED_SHOW_SLOTS } from "../../api/uiBindingReach.gen";
import { GALLERY_DEMO_STATE, galleryPage } from "./themeGallery";
import { matrixRouteMatches, resolveMatrixAxis } from "./matrixModel";
import { showOf } from "./reviewFinding";

// The gallery shows a theme on one of every control, each fed a value from the
// demo state, so a key the demo sets that no control reads shows nothing, and
// a control reading a key the demo leaves out draws with no value at all.
// What a control reads is what the panel's renderer for its type reads: each
// `show` slot the binding-reach table says it honours, and a matrix
// destination's route key. A binding in any other shape the panel never sees.

function elementsOf(type: string): UIElement[] {
  return galleryPage().elements.filter((el) => el.type === type);
}

/** The state key a `show` slot reads, or null for none. */
function slotKey(slot: unknown): string | null {
  const key = slot && typeof slot === "object" ? (slot as Record<string, unknown>).key : undefined;
  return typeof key === "string" && key ? key : null;
}

function keysRead(): Set<string> {
  const keys = new Set<string>();
  for (const el of galleryPage().elements) {
    const show = showOf(el) ?? {};
    for (const slot of HONORED_SHOW_SLOTS[el.type] ?? []) {
      const key = slotKey(show[slot]);
      if (key) keys.add(key);
    }
    for (const dest of resolveMatrixAxis(el.matrix_config, "destinations")) {
      if (dest.route_key) keys.add(dest.route_key);
    }
  }
  return keys;
}

describe("the gallery's demo state", () => {
  it("sets every key a gallery control reads, and no key none reads", () => {
    expect([...Object.keys(GALLERY_DEMO_STATE)].sort()).toEqual([...keysRead()].sort());
  });

  it("binds every control the panel draws a value or a look for in the shape the panel reads", () => {
    for (const el of galleryPage().elements) {
      expect(Object.keys(el.bindings ?? {}).filter((slot) => slot !== "show"), el.id).toEqual([]);
    }
    const reading = galleryPage().elements.filter((el) => (HONORED_SHOW_SLOTS[el.type] ?? []).some((slot) => showOf(el)?.[slot]));
    expect(reading.map((el) => el.id).sort()).toEqual([
      "g_fader", "g_gauge", "g_led_ok", "g_led_warn", "g_list", "g_meter", "g_select", "g_slider", "g_text",
    ]);
  });

  it("routes each of the matrix's destinations to a different one of its sources", () => {
    const [matrix] = elementsOf("matrix");
    const sources = resolveMatrixAxis(matrix.matrix_config, "sources");
    const routed = resolveMatrixAxis(matrix.matrix_config, "destinations").map((dest) => {
      const value = GALLERY_DEMO_STATE[dest.route_key!];
      return sources.findIndex((source) => matrixRouteMatches(source.value, value));
    });
    expect(routed.every((index) => index >= 0)).toBe(true);
    expect(new Set(routed).size).toBe(routed.length);
  });
});
