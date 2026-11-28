import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ProjectConfig, UIElement, UIPage } from "../../api/types";
import { PropertiesPanel } from "./PropertiesPanel";

// The Style section of a selected control: the count of the style keys it sets
// apart from its theme, with a button that puts the theme's back, and the
// shadow swatch, whose glow takes the theme's own text colour for the type.

const BUTTON = {
  id: "b1",
  type: "button",
  label: "Go",
  style: { bg_color: "#ff0000", box_shadow: "glow" },
  bindings: {},
} as unknown as UIElement;

const PAGE = { id: "main", name: "Main", elements: [BUTTON] } as unknown as UIPage;

const PROJECT = {
  devices: [], macros: [], variables: [], scripts: [],
  ui: { settings: {}, pages: [PAGE], master_elements: [] },
} as unknown as ProjectConfig;

function showButton() {
  const onChange = vi.fn();
  const { container } = render(
    <PropertiesPanel
      element={BUTTON}
      page={PAGE}
      project={PROJECT}
      themeDefaults={{ button: { bg_color: "#424242", text_color: "#cccccc" } }}
      themeOwnDefaults={{ button: { text_color: "#e0e0e0" } }}
      onChange={onChange}
    />,
  );
  return { container, onChange };
}

describe("the Style section", () => {
  it("counts the keys a control sets apart from its theme and puts the theme's back", () => {
    const { onChange } = showButton();
    expect(screen.getByText("Overrides theme (1)")).toBeTruthy();
    fireEvent.click(screen.getByText("Reset to theme"));
    expect(onChange).toHaveBeenCalledExactlyOnceWith("b1", {
      style: { bg_color: undefined, box_shadow: "glow" },
    });
  });

  it("glows in the theme's own text colour for the type", () => {
    const { container } = showButton();
    const swatch = [...container.querySelectorAll<HTMLElement>("div")].find((d) => d.style.boxShadow);
    expect(swatch?.style.boxShadow).toBe("0 0 12px #e0e0e0");
  });
});
