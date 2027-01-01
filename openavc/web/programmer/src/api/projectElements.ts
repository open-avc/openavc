import type { ProjectConfig, UIElement } from "./types";

/** Every control in a project, those on its pages and the masters alike. */
export function everyElement(project: ProjectConfig): UIElement[] {
  return [...(project.ui?.pages ?? []).flatMap((page) => page.elements ?? []), ...(project.ui?.master_elements ?? [])];
}

/** The project with each control as `swap` has it: a clone down to the
 *  controls only. The canvas posts a project across a postMessage boundary on
 *  every edit, so a deep clone of a whole one would be the expensive half. */
export function withElements(project: ProjectConfig, swap: (el: UIElement) => UIElement): ProjectConfig {
  return {
    ...project,
    ui: {
      ...project.ui,
      pages: (project.ui?.pages ?? []).map((page) => ({ ...page, elements: (page.elements ?? []).map(swap) })),
      master_elements: (project.ui?.master_elements ?? []).map((el) => swap(el) as typeof el),
    },
  };
}
