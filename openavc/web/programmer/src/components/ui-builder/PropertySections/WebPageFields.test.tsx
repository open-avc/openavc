import { fireEvent, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { UIElement } from "../../../api/types";
import { PROJECT_VALUES } from "../../../api/projectValues.gen";
import { WebPageFields } from "./WebPageFields";

// The canvas draws the real page, so the address is written when the field is
// left and never while it is half typed; the numbers are held to the project
// schema's ranges; a permission is one of the schema's words.

type Patch = Partial<UIElement>;

function fields(element: Patch = {}) {
  const onChange = vi.fn<(patch: Patch) => void>();
  const view = render(<WebPageFields element={{ id: "web_1", type: "web", ...element } as UIElement} onChange={onChange} />);
  const row = (label: string) => {
    const found = [...view.container.querySelectorAll("label")].find((n) => n.textContent === label);
    const input = found?.parentElement?.querySelector("input");
    if (!input) throw new Error(`no ${label} row`);
    return input;
  };
  return { ...view, onChange, row };
}

describe("a Web Page element's URL", () => {
  it("is written when the field is left, not as it is typed", () => {
    const { onChange, row } = fields({ url: "" });
    const url = row("URL");
    fireEvent.focus(url);
    fireEvent.change(url, { target: { value: "http://192.168.1.50/" } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.blur(url);
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith({ url: "http://192.168.1.50/" });
  });

  it("is written without the spaces around it", () => {
    const { onChange, row } = fields({ url: "" });
    const url = row("URL");
    fireEvent.focus(url);
    fireEvent.change(url, { target: { value: "  https://camera.local/ui  " } });
    fireEvent.blur(url);
    expect(onChange).toHaveBeenCalledWith({ url: "https://camera.local/ui" });
  });

  it("is left alone by Escape", () => {
    const { onChange, row } = fields({ url: "https://camera.local/ui" });
    const url = row("URL");
    fireEvent.focus(url);
    fireEvent.change(url, { target: { value: "https://other.example/" } });
    fireEvent.keyDown(url, { key: "Escape" });
    fireEvent.blur(url);
    expect(onChange).not.toHaveBeenCalled();
    expect(url.value).toBe("https://camera.local/ui");
  });

  it("writes nothing when it was not changed", () => {
    const { onChange, row } = fields({ url: "https://camera.local/ui" });
    const url = row("URL");
    fireEvent.focus(url);
    fireEvent.blur(url);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("says why an address that is not http will not be shown", () => {
    const { getByText, row } = fields({ url: "" });
    fireEvent.change(row("URL"), { target: { value: "camera.local/ui" } });
    expect(getByText("A Web Page URL starts with http:// or https://.")).toBeTruthy();
  });

  it("says why this system's own address will not be shown", () => {
    // The test page is open at the address the Programmer is.
    const own = `${window.location.origin}/programmer`;
    const { getByText } = fields({ url: own });
    expect(getByText("This is the OpenAVC system's own address, which a Web Page element does not show.")).toBeTruthy();
  });

  it("says nothing against an address a panel shows, or an empty field", () => {
    for (const url of ["", "http://192.168.1.50/"]) {
      const { container, unmount } = fields({ url });
      expect(container.textContent).not.toContain("starts with http");
      expect(container.textContent).not.toContain("own address");
      unmount();
    }
  });
});

describe("the part of the page a Web Page element shows", () => {
  const RANGES = PROJECT_VALUES.UIElement;

  it.each([
    ["Page Width", "web_page_width"],
    ["Zoom", "web_zoom"],
    ["From Left", "web_left"],
    ["From Top", "web_top"],
  ] as const)("%s is held to the schema's range", (label, field) => {
    const { onChange, row } = fields();
    const input = row(label);
    expect(Number(input.getAttribute("min"))).toBe(RANGES[field].min);
    expect(Number(input.getAttribute("max"))).toBe(RANGES[field].max);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "999999" } });
    fireEvent.blur(input);
    expect(onChange).toHaveBeenLastCalledWith({ [field]: RANGES[field].max });
  });

  it("a number cleared is not set at all", () => {
    const { onChange, row } = fields({ web_zoom: 200 });
    const zoom = row("Zoom");
    fireEvent.focus(zoom);
    fireEvent.change(zoom, { target: { value: "" } });
    fireEvent.blur(zoom);
    expect(onChange).toHaveBeenLastCalledWith({ web_zoom: undefined });
  });

  it("locks and frees the page's scrolling", () => {
    const free = fields();
    fireEvent.click(free.row("Scrolling"));
    expect(free.onChange).toHaveBeenCalledWith({ web_scroll_lock: true });
    free.unmount();

    const locked = fields({ web_scroll_lock: true });
    expect(locked.row("Scrolling").checked).toBe(true);
    fireEvent.click(locked.row("Scrolling"));
    expect(locked.onChange).toHaveBeenCalledWith({ web_scroll_lock: undefined });
  });
});

describe("what a Web Page element's page may do", () => {
  it("offers each permission the schema lists, none ticked on a new element", () => {
    const { container } = fields();
    const boxes = [...container.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')];
    // Scrolling's box, then one per permission.
    expect(boxes.length).toBe(1 + PROJECT_VALUES.UIElement.sandbox_permissions.words.length);
    expect(boxes.every((box) => !box.checked)).toBe(true);
  });

  it("writes the ticked ones in the schema's order", () => {
    const { onChange, row } = fields({ sandbox_permissions: ["allow-same-origin"] });
    expect(row("Sign-in").checked).toBe(true);
    fireEvent.click(row("Forms"));
    expect(onChange).toHaveBeenCalledWith({ sandbox_permissions: ["allow-forms", "allow-same-origin"] });
  });

  it("unticking the last one leaves the element with no list", () => {
    const { onChange, row } = fields({ sandbox_permissions: ["allow-popups"] });
    fireEvent.click(row("Pop-ups"));
    expect(onChange).toHaveBeenCalledWith({ sandbox_permissions: undefined });
  });

  it("keeps a word a later version saved", () => {
    const { onChange, row } = fields({ sandbox_permissions: ["allow-downloads", "allow-forms"] });
    fireEvent.click(row("Dialogs"));
    expect(onChange).toHaveBeenCalledWith({ sandbox_permissions: ["allow-forms", "allow-modals", "allow-downloads"] });
  });
});
