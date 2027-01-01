import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { useConnectionStore } from "../../store/connectionStore";
import { useLiveCanvas, whatMoved } from "./useLiveCanvas";

const store = () => useConnectionStore.getState();
let frames: FrameRequestCallback[] = [];
const nextFrame = () => { const due = frames; frames = []; due.forEach((run) => run(0)); };

function canvas(designing = true) {
  const sent: unknown[] = [];
  const frame = { current: { contentWindow: { postMessage: (message: unknown) => { sent.push(message); } } } };
  const shown = renderHook((props: { designing: boolean }) => useLiveCanvas(frame as never, props.designing), { initialProps: { designing } });
  return { sent, shown, allValues: () => shown.result.current() };
}

beforeEach(() => {
  frames = [];
  vi.stubGlobal("requestAnimationFrame", (run: FrameRequestCallback) => frames.push(run));
  vi.stubGlobal("cancelAnimationFrame", (id: number) => { frames.splice(id - 1, 1); });
  store().setFullState({ "device.amp.level": 10, "device.amp.name": "Amp" });
});
afterEach(() => vi.unstubAllGlobals());

describe("what moved", () => {
  it("is the values that differ, the ones that are new and the ones that went away", () => {
    expect(whatMoved({ a: 1, b: 2, c: 3 }, { a: 1, b: 5, d: null })).toEqual({ changes: { b: 5, d: null }, gone: ["c"] });
    expect(whatMoved({ a: 1 }, { a: 1 })).toBeNull();
    expect(whatMoved({}, { a: undefined })).toEqual({ changes: { a: undefined }, gone: [] });
  });
});

describe("the design canvas", () => {
  it("is told what moved since its definition, once a frame", () => {
    const { sent, shown, allValues } = canvas();
    expect(allValues()).toEqual({ "device.amp.level": 10, "device.amp.name": "Amp" });
    act(() => {
      store().applyStateUpdate({ "device.amp.level": 20 });
      store().applyStateUpdate({ "device.amp.level": 30, "device.amp.mute": true });
      store().applyStateDelete(["device.amp.name"]);
    });
    expect(sent).toEqual([]);
    nextFrame();
    expect(sent).toEqual([{ type: "openavc:editor-state", changes: { "device.amp.level": 30, "device.amp.mute": true }, gone: ["device.amp.name"] }]);

    act(() => store().applyStateUpdate({ "device.amp.level": 40 }));
    nextFrame();
    expect(sent[1]).toEqual({ type: "openavc:editor-state", changes: { "device.amp.level": 40 }, gone: [] });
    shown.unmount();
    act(() => store().applyStateUpdate({ "device.amp.level": 50 }));
    nextFrame();
    expect(sent).toHaveLength(2);
  });

  it("is told nothing a definition already brought, nor anything that did not move", () => {
    const { sent, allValues } = canvas();
    act(() => store().applyStateUpdate({ "device.amp.level": 20 }));
    nextFrame();
    expect(sent).toEqual([]); // no definition yet: the first brings every value

    act(() => store().applyStateUpdate({ "device.amp.level": 30 }));
    allValues();
    nextFrame();
    act(() => store().applyStateUpdate({ "device.amp.level": 30 }));
    nextFrame();
    expect(sent).toEqual([]);
  });

  it("is left alone in Preview, which hears the devices itself", () => {
    const { sent, allValues } = canvas(false);
    allValues();
    act(() => store().applyStateUpdate({ "device.amp.level": 20 }));
    nextFrame();
    expect(sent).toEqual([]);
  });
});
