import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render } from "@testing-library/react";
import { useState } from "react";

import { useNavigationStore } from "../../store/navigationStore";
import { sectionAnchor, useOpenedSection } from "./openedSection";

/** A page whose section is drawn only once `shown` is set, the way the
 *  trusted certificate card waits on the server's certificate status. */
let show: () => void = () => {};
function Page() {
  const [shown, setShown] = useState(false);
  show = () => setShown(true);
  useOpenedSection();
  return shown ? <div id={sectionAnchor("trusted_certificate")}>Trusted certificate</div> : null;
}

describe("useOpenedSection", () => {
  const scrolled: Element[] = [];
  beforeEach(() => {
    scrolled.length = 0;
    Element.prototype.scrollIntoView = vi.fn(function (this: Element) { scrolled.push(this); });
  });
  afterEach(() => {
    useNavigationStore.setState({ pendingFocus: null });
  });

  it("scrolls to the section asked for once it is drawn, and only once", async () => {
    useNavigationStore.getState().navigateTo("settings", { type: "section", id: "trusted_certificate" });
    const { rerender } = render(<Page />);
    expect(scrolled).toEqual([]);

    await act(async () => { show(); });
    expect(scrolled.map((el) => el.id)).toEqual([sectionAnchor("trusted_certificate")]);

    rerender(<Page />);
    expect(scrolled).toHaveLength(1);
    expect(useNavigationStore.getState().pendingFocus).toBeNull();
  });

  it("leaves the page at its top when no section was asked for", async () => {
    useNavigationStore.getState().navigateTo("settings");
    render(<Page />);
    await act(async () => { show(); });
    expect(scrolled).toEqual([]);
  });
});
