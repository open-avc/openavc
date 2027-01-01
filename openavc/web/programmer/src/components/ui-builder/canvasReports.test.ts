import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("../../store/toastStore", () => ({ showError: vi.fn(), showInfo: vi.fn() }));

import { showError, showInfo } from "../../store/toastStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { takeCanvasReport } from "./canvasReports";

const commitText = vi.fn();
const say = (data: unknown) => takeCanvasReport(data, commitText);
afterEach(() => vi.clearAllMocks());

describe("what the panel in the canvas tells the Builder", () => {
  it("is left alone when it is nothing it knows", () => {
    for (const data of [null, undefined, "text", 3, {}, { type: "openavc:editor-ready" }]) say(data);
    for (const acted of [commitText, showError, showInfo]) expect(acted).not.toHaveBeenCalled();
  });

  it("writes typed words with a control, a path and words, blank ones too", () => {
    const type = "openavc:editor-text-commit";
    say({ type, path: ["label"], value: "Start" });
    say({ type, elementId: "go", path: "label", value: "Start" });
    say({ type, elementId: "go", path: ["label"], value: 3 });
    expect(commitText).not.toHaveBeenCalled();
    say({ type, elementId: "go", path: ["label"], value: "" });
    expect(commitText).toHaveBeenCalledExactlyOnceWith("go", ["label"], "");
  });

  it("keeps the sizes and the words that can be typed over", () => {
    const type = "openavc:editor-text-defaults";
    say({ type, fontSizeRem: { go: 1.5 }, editableText: ["go"], textRefusals: { name: "From the device" } });
    say({ type, fontSizeRem: "no", editableText: "no" });
    const kept = useUIBuilderStore.getState();
    expect(kept.textDefaultsRem).toEqual({ go: 1.5 });
    expect([...kept.editableTextIds]).toEqual(["go"]);
    expect(kept.textRefusals).toEqual({ name: "From the device" });
  });

  it("says why words could not be opened, and that a control failed", () => {
    say({ type: "openavc:editor-text-refused", reason: "The device names this." });
    say({ type: "openavc:editor-text-refused" });
    expect(showInfo).toHaveBeenCalledExactlyOnceWith("The device names this.");
    say({ type: "openavc:element-error", elementId: "dial", message: "x is not defined" });
    say({ type: "openavc:element-error" });
    expect(vi.mocked(showError).mock.calls).toEqual([["dial: x is not defined"], ["Custom control: failed"]]);
  });
});
