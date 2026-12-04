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

  it("typed for one element is never written into the next one selected", () => {
    // The canvas selects the other element before the field is blurred, and
    // the panel draws that element's fields in place.
    const { onChange, row, rerender } = fields({ id: "web_a", url: "https://a.example/" });
    const url = row("URL");
    fireEvent.focus(url);
    fireEvent.change(url, { target: { value: "https://typed.example/" } });
    const toB = vi.fn<(patch: Patch) => void>();
    rerender(<WebPageFields element={{ id: "web_b", type: "web", url: "https://b.example/" } as UIElement} onChange={toB} />);
    expect(url.value).toBe("https://b.example/");
    fireEvent.blur(url);
    expect(toB).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
    // Typing on is an edit of the element now shown.
    fireEvent.focus(url);
    fireEvent.change(url, { target: { value: "https://b2.example/" } });
    fireEvent.blur(url);
    expect(toB).toHaveBeenCalledWith({ url: "https://b2.example/" });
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
    ["Page Height", "web_page_height"],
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

  it("says how far From Left goes at the Page Width and Zoom", () => {
    const { getByText } = fields({ web_page_width: 1280, web_zoom: 250 });
    expect(getByText("From Left goes up to 768 at this Page Width and Zoom.")).toBeTruthy();
  });

  it("says where From Left stops when it is set past that", () => {
    const { getByText, container } = fields({ web_page_width: 1000, web_zoom: 200, web_left: 700 });
    expect(
      getByText("From Left stops at 500 at this Page Width and Zoom, where the page's right edge meets the box's."),
    ).toBeTruthy();
    expect(container.textContent).not.toContain("goes up to");
  });

  it("says a From Left at the limit goes no further, without a warning", () => {
    const { getByText, container } = fields({ web_page_width: 1000, web_zoom: 200, web_left: 500 });
    expect(getByText("From Left goes up to 500 at this Page Width and Zoom.")).toBeTruthy();
    expect(container.textContent).not.toContain("stops at");
  });

  it("says a From Left does nothing at a Zoom of 100", () => {
    const { getByText } = fields({ web_page_width: 1000, web_left: 300 });
    expect(getByText("From Left does nothing at a Zoom of 100, where the whole width of the page is in the box.")).toBeTruthy();
  });

  it("says the limit changes with the screen when there is no Page Width", () => {
    const { container } = fields({ web_zoom: 200, web_left: 300 });
    expect(container.textContent).toContain("With no Page Width, how far From Left goes depends on the size of the box");
    expect(container.textContent).not.toContain("stops at");
  });

  it("says nothing about a limit while From Left is not used", () => {
    const { container } = fields();
    for (const words of ["goes up to", "stops at", "does nothing", "With no Page Width"]) {
      expect(container.textContent).not.toContain(words);
    }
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

  it("says a sign-in may still not hold once Sign-in is ticked, and not before", () => {
    const words = "Some device pages cannot stay signed in inside a box, whatever is ticked.";
    const plain = fields();
    expect(plain.container.textContent).not.toContain(words);
    plain.unmount();
    const ticked = fields({ sandbox_permissions: ["allow-forms", "allow-same-origin"] });
    expect(ticked.container.textContent).toContain(words);
  });

  it("keeps a word a later version saved", () => {
    const { onChange, row } = fields({ sandbox_permissions: ["allow-downloads", "allow-forms"] });
    fireEvent.click(row("Dialogs"));
    expect(onChange).toHaveBeenCalledWith({ sandbox_permissions: ["allow-forms", "allow-modals", "allow-downloads"] });
  });
});
