import { describe, expect, it } from "vitest";
import type { UIElement } from "../../api/types";
import { GALLERY_DEMO_STATE, galleryPage } from "./themeGallery";
import { matrixRouteMatches, resolveMatrixAxis } from "./matrixModel";

// The gallery shows a theme on one of every control, each fed a value from the
// demo state, so a key the demo sets that no control reads shows nothing, and
// a control reading a key the demo leaves out draws with no value at all.

/** Every state key a binding of the element reads, at any depth. */
function bindingKeys(value: unknown, into: Set<string>): Set<string> {
  if (Array.isArray(value)) value.forEach((v) => bindingKeys(v, into));
  else if (value && typeof value === "object") {
    for (const [k, v] of Object.entries(value)) {
      if (k === "key" && typeof v === "string") into.add(v);
      else bindingKeys(v, into);
    }
  }
  return into;
}

function elementsOf(type: string): UIElement[] {
  return galleryPage().elements.filter((el) => el.type === type);
}

function keysRead(): Set<string> {
  const keys = new Set<string>();
  for (const el of galleryPage().elements) {
    bindingKeys(el.bindings, keys);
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
