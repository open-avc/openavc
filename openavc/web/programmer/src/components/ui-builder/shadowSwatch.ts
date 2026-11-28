/**
 * The Shadow picker's choices and the preview swatch under it: the Builder's
 * copy of how the panel draws a shadow (web/panel/modules/paint.js
 * `SHADOW_PRESETS` and `paintShadow`), since the Builder cannot import the
 * panel's modules. The panel writes rem; this writes px at the panel's
 * reference size (REM_BASE_PX, 14px), for a swatch drawn in the IDE. Held to
 * the panel by tests/test_builder_paint_mirror.py.
 *
 * The glow is drawn in the text colour of the style the panel paints the
 * control with: the control's own, else the theme's own default for its type
 * (`panelStyle`), else the panel's default accent at half strength. The
 * stylesheet's text colours the Properties panel shows as theme defaults
 * (builderTheme.ts `effectiveThemeDefaults`) are not that style, so a plain
 * button glows in the default accent, not in its button-text colour.
 */

/** The picker's choices besides none: the panel's named shadows and its glow. */
export const SHADOW_CHOICES: readonly { value: string; label: string }[] = [
  { value: "sm", label: "Small" },
  { value: "md", label: "Medium" },
  { value: "lg", label: "Large" },
  { value: "glow", label: "Glow (uses text color)" },
  { value: "inset", label: "Inset" },
];

/** The named shadows, as the panel draws them at the reference size. */
const SHADOW_PRESETS: ReadonlyMap<string, string> = new Map([
  ["sm", "0 2px 4px rgba(0,0,0,0.2)"],
  ["md", "0 4px 8px rgba(0,0,0,0.3)"],
  ["lg", "0 8px 16px rgba(0,0,0,0.4)"],
  ["inset", "inset 0 2px 4px rgba(0,0,0,0.3)"],
]);

/** A glow's colour when the style names no text colour. */
const GLOW_FALLBACK = "rgba(33,150,243,0.5)";

/**
 * The style the panel paints a control of `type` with: the theme's own defaults
 * for the type, the control's style over them (web/panel/modules/theme.js
 * `styleFor`). A key the Builder holds as undefined is one the saved project
 * leaves out, so it leaves the theme's in place.
 */
export function panelStyle(
  themeOwnDefaults: Record<string, Record<string, unknown>> | undefined,
  type: string,
  own: Record<string, unknown>,
): Record<string, unknown> {
  const style: Record<string, unknown> = { ...(themeOwnDefaults?.[type] ?? {}) };
  for (const [key, value] of Object.entries(own)) {
    if (value !== undefined) style[key] = value;
  }
  return style;
}

/** The box-shadow the panel draws for a style, in px; null when it draws none. */
export function shadowCss(style: Record<string, unknown>): string | null {
  const shadow = style.box_shadow;
  if (!shadow || shadow === "none") return null;
  if (shadow === "glow") return `0 0 12px ${style.text_color || GLOW_FALLBACK}`;
  return SHADOW_PRESETS.get(String(shadow)) ?? String(shadow);
}
