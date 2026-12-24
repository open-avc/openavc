import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { MAPPING_TYPES } from "../../api/types";
import { ResponseRowEditor } from "./OwnProtocolRowEditors";
import type { ResponseRow } from "./ownProtocolRows";

/** A reply row's type box names the type the row holds, whichever of the
 *  types a reply can be read as that is. */

function row(type: string): ResponseRow {
  return {
    key: "r1", mode: "regex", state: "level", type, text: "", value: "", prefix: "",
    pattern: "LVL (.*)", group: 1, field: "", source: null, edited: false, problems: [],
  };
}

function typeBox(type: string, onChange = vi.fn()): HTMLSelectElement {
  render(<ResponseRowEditor row={row(type)} onChange={onChange} onRemove={vi.fn()} />);
  const box = screen.getAllByRole("combobox").find((el) =>
    [...(el as HTMLSelectElement).options].some((o) => o.value === "boolean"));
  return box as HTMLSelectElement;
}

describe("a reply row's type", () => {
  it.each([...MAPPING_TYPES])("shows %s as itself", (type) => {
    expect(typeBox(type).value).toBe(type);
  });

  it("stores the contract's name for the type picked", () => {
    const onChange = vi.fn();
    fireEvent.change(typeBox("string", onChange), { target: { value: "float" } });
    expect(onChange).toHaveBeenCalledWith({ type: "float" });
  });
});
