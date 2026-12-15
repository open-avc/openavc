import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { SavedLoginField } from "./SavedLoginField";

describe("SavedLoginField without a generator", () => {
  it("offers no Generate, as a plugin's or a video stream's login", () => {
    render(<SavedLoginField label="Password" state="none" onSave={vi.fn(async () => {})} />);
    expect(screen.getByLabelText("Password")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Generate/ })).toBeNull();
  });
});
