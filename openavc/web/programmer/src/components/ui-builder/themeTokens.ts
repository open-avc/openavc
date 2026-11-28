/**
 * The Theme Studio's foundational tokens: the theme variables many element
 * types read, each with the name the Theme section gives it and what it
 * colours. The Theme section draws one field per token (ThemeSections.tsx),
 * and a field showing a colour that follows a variable names it as the token
 * does (themeReferences.ts `followedLabel`).
 */

export interface ThemeToken {
  key: string;
  label: string;
  kind: "color" | "number" | "font";
  hint?: string;
}

export const THEME_TOKENS: readonly ThemeToken[] = [
  { key: "panel_bg", label: "Page Background", kind: "color", hint: "Behind every page" },
  { key: "panel_text", label: "Text Color", kind: "color", hint: "Default text on labels, sliders, gauges, lists, inputs" },
  { key: "surface", label: "Surface", kind: "color", hint: "Slider tracks, dropdowns, text inputs, list rows, fader track, keypad display" },
  { key: "surface_border", label: "Surface Border", kind: "color", hint: "Thin border around surfaces above" },
  {
    key: "accent", label: "Accent", kind: "color",
    hint: "Slider fill, fader handle, focus, active button, page nav text, gauge fill, selected list row, active matrix route",
  },
  { key: "danger", label: "Danger", kind: "color", hint: "Red zone of level meters, mute indicators, error states" },
  { key: "success", label: "Success", kind: "color", hint: "Green zone of level meters, OK states" },
  { key: "warning", label: "Warning", kind: "color", hint: "Yellow zone of level meters, lock indicators, caution states" },
  { key: "border_radius", label: "Border Radius (px)", kind: "number", hint: "Roundness of every element. 0 sharp, 16+ very round" },
  { key: "font_family", label: "Font Family", kind: "font", hint: "Typeface across the entire panel" },
];
