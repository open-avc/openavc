import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { SendFrameEditor } from "./SendFrameEditor";
import type { DriverDefinition } from "../../api/types";

// A send_frame's computed length field may be any width from one byte (the
// runtime packs any width); the Length Field Size picker offers the usual
// three, and shows a loaded width it does not offer as its own choice rather
// than as 1 (uint8).

function draft(lengthSize: number): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    send_frame: { type: "length_prefix", before_length: "AV", length_size: lengthSize },
  } as unknown as DriverDefinition;
}

const sizePicker = () =>
  screen.getByText("Length Field Size (bytes)").parentElement!.querySelector("select")!;
const optionTexts = (el: HTMLSelectElement) =>
  Array.from(el.options).map((o) => `${o.value}=${o.text}`);

describe("SendFrameEditor: the length field's width", () => {
  it("offers one, two and four bytes", () => {
    render(<SendFrameEditor draft={draft(2)} onUpdate={vi.fn()} />);
    expect(optionTexts(sizePicker())).toEqual(["1=1 (uint8)", "2=2 (uint16)", "4=4 (uint32)"]);
    expect(sizePicker().value).toBe("2");
  });

  it("shows a loaded width it does not offer as that width", () => {
    render(<SendFrameEditor draft={draft(3)} onUpdate={vi.fn()} />);
    expect(optionTexts(sizePicker())).toEqual([
      "3=3 bytes",
      "1=1 (uint8)",
      "2=2 (uint16)",
      "4=4 (uint32)",
    ]);
    expect(sizePicker().value).toBe("3");
  });
});
