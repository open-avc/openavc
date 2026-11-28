/**
 * What the theme draws for the control the Properties panel shows, for the
 * colour pickers deep inside a type's fields and the Style section
 * (StyleRows.tsx `ThemeColorPicker`): the type's defaults as the panel draws
 * them, and for each one that follows a theme variable, the variable
 * (builderTheme.ts `useBuilderTheme`, `defaults` and `follows`). The Builder's
 * right panel provides it around the Properties panel (BuilderProperties.tsx);
 * outside one it is empty.
 */
import { createContext, useContext } from "react";
import { followedLabel } from "../themeReferences";

export interface ThemeDrawn {
  /** The control type's theme defaults, as the panel draws them. */
  defaults?: Record<string, unknown>;
  /** The variable each of those defaults follows, by style key. */
  follows?: Record<string, string>;
}

export const ThemeDrawnContext = createContext<ThemeDrawn>({});

/** The theme's colour for a style key while the control has none of its own, and what it follows. */
export function useThemeColour(field: string): { placeholder?: string; follows?: string } {
  const { defaults, follows } = useContext(ThemeDrawnContext);
  const drawn = defaults?.[field];
  const variable = follows?.[field];
  return {
    placeholder: drawn == null || drawn === "" ? undefined : String(drawn),
    follows: variable ? followedLabel(variable) : undefined,
  };
}
