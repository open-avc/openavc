import { afterEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { useMemo } from "react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

// The UI Builder reads the chosen theme once, and Panel Settings shows a blank
// accent and font from what that read returned: the theme's own variables, or
// null when the theme cannot be read.

vi.mock("../../api/restClient", () => ({
  getTunnelPrefix: () => "",
  listThemes: vi.fn(() => Promise.resolve([])),
}));

import { blankThemeId, projectElementDefaults, projectThemeId, useBuilderTheme } from "./builderTheme";
import { listThemes } from "../../api/restClient";
import { useThemeFilesStore } from "../../store/themeFilesStore";

type Case = { name: string; settings: Record<string, unknown>; expected: string };

// The same table tests/test_blank_theme_parity.py runs through the project
// schema and the panel. Read off disk: it lives outside this Vite project, and
// vitest runs with openavc/web/programmer as the cwd.
const casesPath = resolve(process.cwd(), "../../../tests/fixtures/blank_theme_cases.json");
const cases: Case[] = JSON.parse(readFileSync(casesPath, "utf-8")).cases;

function answer(body: unknown, ok = true) {
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok, json: () => Promise.resolve(body) })));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("useBuilderTheme", () => {
  it("returns the chosen theme's variables", async () => {
    answer({ variables: { accent: "#D4AF37", font_family: "Georgia, serif" } });
    const { result } = renderHook(() => useBuilderTheme({ theme_id: "luxury" }));
    await waitFor(() => expect(result.current.variables).toEqual({ accent: "#D4AF37", font_family: "Georgia, serif" }));
    expect(vi.mocked(fetch)).toHaveBeenCalledWith("/api/themes/luxury?written=true");
  });

  // The defaults the panel merges under a control's style are the theme's own,
  // not the stylesheet colours `defaults` fills in for the Properties panel.
  it("returns each type's defaults as the theme holds them", async () => {
    answer({ variables: { button_text: "#cccccc" }, element_defaults: { label: { text_color: "#e0e0e0" } } });
    const { result } = renderHook(() => useBuilderTheme({ theme_id: "dark-default" }));
    await waitFor(() => expect(result.current.ownDefaults).toEqual({ label: { text_color: "#e0e0e0" } }));
    expect(result.current.defaults.button?.text_color).toBe("#cccccc");
  });

  // A default that names a variable is drawn as that variable, the project's
  // settings over the theme, as the panel draws it; `follows` says which.
  it("returns a default that follows the accent in the accent the project draws", async () => {
    answer({
      variables: { accent: "#2196f3" },
      element_defaults: { gauge: { gauge_color: "var(accent)", gauge_bg_color: "#202020" }, list: { item_active_bg: "var(accent)" } },
    });
    const settings = { theme_id: "dark-default", accent_color: "#e91e63" };
    const { result } = renderHook(() => useBuilderTheme(settings));
    await waitFor(() => expect(result.current.defaults.gauge?.gauge_color).toBe("#e91e63"));
    expect(result.current.defaults.list?.item_active_bg).toBe("#e91e63");
    expect(result.current.ownDefaults.gauge).toEqual({ gauge_color: "#e91e63", gauge_bg_color: "#202020" });
    expect(result.current.follows).toEqual({ gauge: { gauge_color: "accent" }, list: { item_active_bg: "accent" } });
  });

  it("returns no variables for a theme the server does not have", async () => {
    answer({ variables: { accent: "#D4AF37" } });
    const { result, rerender } = renderHook(({ id }) => useBuilderTheme(useMemo(() => ({ theme_id: id }), [id])), { initialProps: { id: "luxury" } });
    await waitFor(() => expect(result.current.variables).not.toBeNull());
    answer(null, false);
    rerender({ id: "gone" });
    await waitFor(() => expect(result.current.variables).toBeNull());
  });

  // Another tab, the assistant or a project replaced changed a saved theme:
  // the list and the theme drawn are read again, not only on mount.
  it("reads the theme list and the theme again when a saved theme changes", async () => {
    answer({ variables: { accent: "#111111" } });
    vi.mocked(listThemes).mockClear();
    const { result } = renderHook(() => useBuilderTheme({ theme_id: "hall-look" }));
    await waitFor(() => expect(result.current.variables).toEqual({ accent: "#111111" }));
    expect(vi.mocked(listThemes)).toHaveBeenCalledTimes(1);

    answer({ variables: { accent: "#222222" } });
    act(() => useThemeFilesStore.getState().bump());
    await waitFor(() => expect(result.current.variables).toEqual({ accent: "#222222" }));
    expect(vi.mocked(listThemes)).toHaveBeenCalledTimes(2);
  });
});

describe("projectElementDefaults", () => {
  it("reads the theme the project draws, its settings over the variables a default names", async () => {
    answer({ variables: { accent: "#2196f3" }, element_defaults: { slider: { thumb_size: 5 }, gauge: { gauge_color: "var(accent)" } } });
    const read = await projectElementDefaults({ theme_id: "luxury", accent_color: "#e91e63" });
    expect(read).toEqual({ slider: { thumb_size: 5 }, gauge: { gauge_color: "#e91e63" } });
    expect(vi.mocked(fetch)).toHaveBeenCalledWith("/api/themes/luxury?written=true");
  });

  it("gives nothing for a theme that cannot be read", async () => {
    answer(null, false);
    expect(await projectElementDefaults({ theme_id: "gone" })).toEqual({});
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("offline"))));
    expect(await projectElementDefaults({ theme_id: "luxury" })).toEqual({});
  });
});

describe("the theme a project draws", () => {
  it("has cases", () => {
    expect(cases.length).toBeGreaterThan(10);
  });

  for (const c of cases) {
    it(c.name, () => {
      expect(projectThemeId(c.settings as never)).toBe(c.expected);
    });
  }

  it("reads no settings at all as a project with nothing set", () => {
    expect(projectThemeId(undefined)).toBe(projectThemeId({}));
  });

  it("is the light or dark setting's own theme once the id is taken away", () => {
    expect(blankThemeId({ theme: "light", theme_id: "paper" } as never)).toBe("light-modern");
    expect(blankThemeId({ theme: "dark", theme_id: "paper" } as never)).toBe("dark-default");
  });
});
