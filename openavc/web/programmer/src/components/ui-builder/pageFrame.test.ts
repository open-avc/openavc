// How large a page is drawn: the box the page review measures its controls
// in. The project and its numbers are the ones `tests/test_page_frame.py` holds
// the server to, so a warning that says "Measured at 640x400px" says it from
// both sides.

import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pageFrames } from "./pageFrame";
import { reviewWarningsByElement } from "./pageReview";
import { referenceParentBox } from "./touchTarget";
import type { MacroConfig, MasterElement, UIPage } from "../../api/types";

interface Corpus {
  ui: { pages: UIPage[]; master_elements: MasterElement[] };
  macros: MacroConfig[];
  frames: Record<string, Record<string, { width: number; height: number; said: string }>>;
  themed: {
    theme_defaults: Record<string, Record<string, unknown>>;
    frames: Record<string, { width: number; height: number; said: string }>;
  };
}

// Read off disk rather than imported: the corpus lives outside this Vite
// project, and vitest runs with openavc/web/programmer as the cwd.
const corpus: Corpus = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/page_frame_cases.json"), "utf-8"),
);

const frames = pageFrames(corpus.ui, corpus.macros);
const pageOf = (id: string) => corpus.ui.pages.find((p) => p.id === id) as UIPage;

describe("pageFrames: the corpus the server measures too", () => {
  it("measures every page of the project", () => {
    expect(Object.keys(corpus.frames).sort()).toEqual(corpus.ui.pages.map((p) => p.id).sort());
  });

  it.each(corpus.ui.pages.map((p) => p.id))("%s", (id) => {
    for (const [orientation, written] of Object.entries(corpus.frames[id])) {
      const frame = frames.of(pageOf(id))(orientation);
      expect(frame.widthPx, `${id} ${orientation} width`).toBeCloseTo(written.width, 9);
      expect(frame.heightPx, `${id} ${orientation} height`).toBeCloseTo(written.height, 9);
      expect(frame.said, `${id} ${orientation}`).toBe(written.said);
    }
  });
});

describe("pageFrames: under a theme that gives every container a border", () => {
  const themed = pageFrames(corpus.ui, corpus.macros, () => corpus.themed.theme_defaults);
  it.each(Object.entries(corpus.themed.frames))("%s", (id, written) => {
    const frame = themed.of(pageOf(id))("landscape");
    expect(frame).toEqual({ widthPx: written.width, heightPx: written.height, said: written.said });
  });
});

describe("pageFrames: the answers written out", () => {
  const size = (id: string, orientation = "landscape") => {
    const frame = frames.of(pageOf(id))(orientation);
    return [frame.widthPx, frame.heightPx];
  };

  it("fills the screen for a regular page, and says nothing", () => {
    expect(size("main")).toEqual([1280, 800]);
    expect(size("main", "portrait")).toEqual([800, 1280]);
    expect(frames.of(pageOf("main"))("landscape").said).toBe("");
  });

  it("measures a dialog and a sidebar in their own box", () => {
    expect(size("dlg")).toEqual([640, 480]);
    expect(frames.of(pageOf("dlg"))("landscape").said).toBe(" Measured at 640x480px, the box this dialog draws in.");
    expect(size("side_wide")).toEqual([512, 800]);
  });

  it("measures a sub-page in the smallest container that shows it", () => {
    expect(size("sub_half")).toEqual([640, 400]);
    expect(size("sub_two")).toEqual([320, 240]);
    expect(size("sub_tie")).toEqual([128, 160]);
    expect(frames.of(pageOf("sub_tie"))("landscape").said).toBe(
      " Measured at 128x160px, as Sub-page Container 'tie_a' draws this sub-page (the smallest box that shows it).",
    );
  });

  it("keeps the screen's shape inside a container set to", () => {
    expect(size("sub_fit")).toEqual([320, 200]);
    expect(size("sub_tall_fit")).toEqual([128, 80]);
  });

  it("takes a container's border off its box and leaves its padding", () => {
    expect(size("sub_framed")).toEqual([626, 226]);
    expect(size("sub_framed_fit")).toEqual([306, 191.25]);
    expect(size("sub_framed_none")).toEqual([320, 240]);
  });

  it("measures a sub-page nothing draws against the screen", () => {
    for (const id of ["sub_unshown", "sub_hidden", "sub_no_box", "sub_zero", "sub_master_hidden", "sub_self"]) {
      expect(size(id), id).toEqual([1280, 800]);
    }
  });

  it("reads a project that is not there as all screen", () => {
    const none = pageFrames(undefined, undefined);
    const frame = none.of(pageOf("sub_half"))("landscape");
    expect([frame.widthPx, frame.heightPx, frame.said]).toEqual([1280, 800, ""]);
  });
});

// The two places the Builder measures a control outside Validate: the canvas
// badge and the Layout section's touch warning. Each is handed the page's box.
describe("a control on a sub-page, as the Builder measures it", () => {
  const sub = {
    id: "sub_half", name: "Half", page_type: "subpage",
    elements: [{ id: "play", type: "button", label: "Play", bindings: {} }],
    layouts: [{
      id: "landscape", orientation: "landscape", primary: true, hidden: [],
      placements: { play: { x: 0, y: 0, w: 10, h: 10 } },
    }],
  } as unknown as UIPage;
  const frame = frames.of(sub);

  it("badges a button that is large enough on the screen and too small in its container", () => {
    expect(reviewWarningsByElement(sub, "landscape").has("play")).toBe(false);
    expect(reviewWarningsByElement(sub, "landscape", { frame }).get("play")).toBe(
      "play (button) is about 64x40px, roughly 10.9x6.8mm on a 10-inch panel -- under the 9mm " +
        "comfortable touch minimum on height (53px). Measured at 640x400px, as Sub-page Container " +
        "'half' draws this sub-page (the smallest box that shows it).",
    );
  });

  it("gives the Layout section the container's pixels for a control's percentages", () => {
    expect(referenceParentBox(sub, "play", "landscape")).toEqual({ width: 1280, height: 800 });
    expect(referenceParentBox(sub, "play", "landscape", frame)).toEqual({ width: 640, height: 400 });
  });
});
