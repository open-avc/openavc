import { describe, expect, it, vi } from "vitest";
import { renderHook } from "@testing-library/react";
import type { ProjectConfig } from "../../api/types";

// The settings that paint over a theme are the theme rule's table
// (core/themes.py, generated into themeValues.gen.ts), and everything in the
// Builder that blanks them or paints them reads it: a setting the table gains
// is blanked by choosing a theme, by the Theme Studio's preview and its clear,
// and painted into what the Properties panel and Panel Settings show, with no
// other edit. The table here carries one setting the real one does not.

vi.mock("../../api/themeValues.gen", async (original) => {
  const real = (await original<typeof import("../../api/themeValues.gen")>()).THEME_VALUES;
  return {
    THEME_VALUES: {
      ...real,
      settings_over_theme: [...real.settings_over_theme, { setting: "acme_tint", variable: "surface", blank: "" }],
    },
  };
});

import { THEME_VALUES } from "../../api/themeValues.gen";
import { blankLook, effectiveThemeDefaults, settingsOverThemeBlank, variablesOver } from "./builderTheme";
import { usePanelEdits } from "./panelEdits";
import type { ProjectEdit } from "./useEditRun";

const SET = {
  theme: "dark", theme_id: "gold", accent_color: "#aaaaaa", font_family: "Mono",
  theme_overrides: { panel_bg: "#000000" }, acme_tint: "#333333",
};

function project(settings: Record<string, unknown> = SET): ProjectConfig {
  return { ui: { settings, pages: [] } } as unknown as ProjectConfig;
}

function edits(p: ProjectConfig) {
  const run = { commit: vi.fn<(e: ProjectEdit) => void>(), join: vi.fn<(e: ProjectEdit) => void>() };
  const { result } = renderHook(() => usePanelEdits(p, run, { themes: [], id: "gold", defaults: {} }));
  return { edits: result.current, run };
}

function settingsOf(edit: ProjectEdit): Record<string, unknown> {
  return edit.patch.ui!.settings as unknown as Record<string, unknown>;
}

describe("the settings over a theme, read from the theme rule's table", () => {
  it("are the table's, each at its blank, a map a fresh one each time", () => {
    expect(THEME_VALUES.settings_over_theme.map((s) => s.setting)).toContain("acme_tint");
    const blank = settingsOverThemeBlank();
    expect(blank).toEqual({ theme_overrides: {}, accent_color: "", font_family: "", acme_tint: "" });
    expect(blank.theme_overrides).not.toBe(settingsOverThemeBlank().theme_overrides);
  });

  it("paint over the theme's variables in the table's order, a blank one leaving the theme's", () => {
    const theme = { accent: "#111111", surface: "#222222", panel_bg: "#444444" };
    expect(variablesOver(theme, SET)).toEqual({
      accent: "#aaaaaa", surface: "#333333", panel_bg: "#000000", font_family: "Mono",
    });
    expect(variablesOver(theme, { ...SET, acme_tint: "" }).surface).toBe("#222222");
  });

  it("are each blanked by choosing a theme", () => {
    const { edits: e, run } = edits(project());
    e.chooseTheme("paper");
    expect(settingsOf(run.commit.mock.calls[0][0])).toMatchObject({
      theme_id: "paper", accent_color: "", font_family: "", acme_tint: "",
    });
  });

  it("are each blanked by the Theme Studio's clear", () => {
    const { edits: e, run } = edits(project());
    e.clearOverrides();
    const settings = settingsOf(run.join.mock.calls[0][0]);
    expect(settings).toMatchObject({ theme_id: "gold", accent_color: "", font_family: "", acme_tint: "" });
    expect(settings.theme_overrides).toEqual({});
  });

  it("are painted into the defaults the Properties panel shows", () => {
    const d = effectiveThemeDefaults({ variables: { accent: "#111111", surface: "#222222" } }, SET);
    expect(d.slider).toMatchObject({ accent_color: "#aaaaaa", track_color: "#333333", font_family: "Mono" });
  });

  it("are painted under a blank accent or font in Panel Settings, all but the one left blank", () => {
    const shown = blankLook({ accent: "#111111", font_family: "Serif" }, { ...SET, accent_color: "", font_family: "" });
    expect(shown).toEqual({ accent: "#111111", font: "Serif" });
    const over = blankLook({ accent: "#111111" }, { ...SET, accent_color: "", theme_overrides: { accent: "#999999" } });
    expect(over.accent).toBe("#999999");
  });
});
