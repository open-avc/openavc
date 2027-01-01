import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import type { UIPage } from "../../api/types";
import { ThemeSection } from "./ThemeSection";

// The list gives the project a theme, or the page on screen one of its own.

const THEMES = [
  { id: "house", name: "House", preview_colors: [] },
  { id: "brand", name: "Brand", preview_colors: [] },
];

function show(page: Partial<UIPage>) {
  const project = vi.fn();
  const ofPage = vi.fn();
  render(
    <ThemeSection
      themes={THEMES} projectThemeId="house" onProjectTheme={project}
      page={{ id: "amp", name: "Amp", page_type: "page", ...page } as UIPage} onPageTheme={ofPage}
    />,
  );
  return { project, ofPage };
}

const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const pressed = () => screen.getAllByRole("button", { pressed: true }).map((b) => b.textContent);

describe("the theme list on a page", () => {
  it("starts on the project for a page with no theme of its own, and gives it one", () => {
    const { project, ofPage } = show({});
    expect(pressed()).toEqual(["Project", "House"]);
    press("Brand");
    expect(project).toHaveBeenCalledExactlyOnceWith("brand");

    press("This page");
    expect(pressed()).toEqual(["This page", "Same as project"]);
    press("Brand");
    expect(ofPage).toHaveBeenCalledExactlyOnceWith("brand");
    expect(project).toHaveBeenCalledTimes(1);
  });

  it("starts on the page for one with its own, puts the project's back, and says the page keeps its own", () => {
    const { ofPage } = show({ theme_id: "brand" });
    expect(pressed()).toEqual(["This page", "Brand"]);
    press("Same as project");
    expect(ofPage).toHaveBeenCalledExactlyOnceWith("");
    expect(screen.queryByText(/keeps it/)).toBeNull();
    press("Project");
    expect(pressed()).toEqual(["Project", "House"]);
    expect(screen.getByText("The page on screen has its own theme and keeps it.")).toBeTruthy();
  });

  it("says when the page's theme is not in the project", () => {
    show({ theme_id: "gone" });
    expect(screen.getByText(/theme \("gone"\) is not in this project, so the page is drawn in the project's theme/)).toBeTruthy();
  });

  it("calls a sub-page's the theme of the page it is on", () => {
    show({ page_type: "subpage", theme_id: "brand" });
    expect(screen.getByRole("button", { name: "Same as its page" })).toBeTruthy();
  });
});
