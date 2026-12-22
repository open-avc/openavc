import type { ProjectConfig, UIPage, UISettings } from "../api/types";

/** A project as Panel Settings reads it: its settings and pages, and no stylesheet unless given one. */
export function projectWith(settings: UISettings, pages: UIPage[] = [], custom_css?: string): ProjectConfig {
  return { devices: [], macros: [], variables: [], scripts: [], ui: { settings, pages, custom_css } } as unknown as ProjectConfig;
}
