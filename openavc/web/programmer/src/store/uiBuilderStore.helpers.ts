// Pure rollback/selection logic behind the UI Builder undo/redo (no React,
// no store imports) so the node-harness regression suite can exercise it
// directly. Mirrors the driverBuilderStore.helpers.ts split.
import type {
  UIPage,
  UISettings,
  MasterElement,
  PageGroup,
  MacroConfig,
  VariableConfig,
  ProjectConfig,
} from "../api/types";

export interface UndoScope {
  // ui.* scopes
  pages?: UIPage[];
  settings?: UISettings;
  master_elements?: MasterElement[];
  page_groups?: PageGroup[];
  /** The project stylesheet. Its own scope, like it is its own field on ui:
   *  it is a document, and folding it into the settings scope would make an
   *  undo of a settings change quietly overwrite a stylesheet edit. */
  custom_css?: string;
  // project.* scopes (for cross-project edits like element rename
  // that must rewrite references in macros/variables)
  macros?: MacroConfig[];
  variables?: VariableConfig[];
}

/** How far undoing or redoing a server's step got. `failed`: nothing changed,
 *  and it can be tried again. `gone`: it can never be done again, so it leaves
 *  the history. `part`: some of what it brought stayed, so no older or newer
 *  entry fits the project any more. `differs`: it was made again, but not the
 *  same, so no newer entry fits. */
export type StepOutcome = "done" | "part" | "differs" | "failed" | "gone";

/** An entry only the server can take back or make again, its files included. */
export interface ServerStep {
  /** The collection in the project it is about, by its id there. */
  of: string;
  back: () => Promise<StepOutcome>;
  again: () => Promise<StepOutcome>;
}

export interface UndoEntry {
  description: string;
  /** What to put back; nothing for a `step`. */
  snapshot: UndoScope;
  step?: ServerStep;
}

// Where each undo scope writes when it is rolled back. Keep in step with
// computeRollbackPatch below — a scope that writes somewhere this map does
// not name would survive an external change to the section it overwrites.
export const SCOPE_SECTIONS: Record<keyof UndoScope, (p: ProjectConfig) => unknown> = {
  pages: (p) => p.ui.pages,
  settings: (p) => p.ui.settings,
  master_elements: (p) => p.ui.master_elements ?? [],
  custom_css: (p) => p.ui.custom_css ?? "",
  page_groups: (p) => p.ui.page_groups ?? [],
  macros: (p) => p.macros,
  variables: (p) => p.variables,
};

// The project section each undo scope writes, as the server names the
// sections a save moved (project.reloaded's `changed`).
const SCOPE_PROJECT_SECTION: Record<keyof UndoScope, string> = {
  pages: "ui",
  settings: "ui",
  master_elements: "ui",
  custom_css: "ui",
  page_groups: "ui",
  macros: "macros",
  variables: "variables",
};

// Has an external change made these undo/redo entries unsafe to apply?
//
// Only the sections the entries would actually overwrite matter. The project
// is refetched whenever anything else touches it — a device's bookkeeping
// write, a discovery add, a fleet config push — and none of those touch the
// UI, so a stack of page edits stays valid across them. An entry IS stale
// once the section it writes has moved underneath it: rolling back would
// then overwrite somebody else's change with a snapshot taken before it.
//
// The server names the sections a save moved (`changed`), and that answer
// is taken when there is one. The project held before a refetch is this
// tab's own copy, with the Builder's saved edits written as the Builder
// writes them, so comparing it with the server's copy finds a difference in
// a page nobody else touched: every save from anywhere else (a plugin's own
// settings, a setting a device reported) then dropped the history and said
// the project was modified externally. With no answer (a reconnect, an older
// server), the sections are compared as before.
//
// A step the server makes is about one project, whatever sections moved in
// it: made again in another, it would add to that one.
export function undoHistoryIsStale(
  entries: UndoEntry[],
  before: ProjectConfig | null,
  after: ProjectConfig | null,
  changed?: readonly string[] | null,
): boolean {
  if (!before || !after) return true;
  if (entries.some((entry) => entry.step) && before.project?.uuid !== after.project?.uuid) return true;
  const touched = scopesWritten(entries);
  return changed ? movedPerServer(touched, changed) : movedBetween(touched, before, after);
}

/** Every scope the entries would write when rolled back. */
function scopesWritten(entries: UndoEntry[]): (keyof UndoScope)[] {
  const touched = new Set<keyof UndoScope>();
  for (const entry of entries) {
    for (const key of Object.keys(entry.snapshot) as (keyof UndoScope)[]) touched.add(key);
  }
  return [...touched];
}

/** Did the save the server describes move a section one of these scopes writes? */
function movedPerServer(touched: (keyof UndoScope)[], changed: readonly string[]): boolean {
  return touched.some((key) => {
    const section = SCOPE_PROJECT_SECTION[key];
    return section === undefined || changed.includes(section);
  });
}

/** Does a section one of these scopes writes differ between the two projects? */
function movedBetween(touched: (keyof UndoScope)[], before: ProjectConfig, after: ProjectConfig): boolean {
  return touched.some((key) => {
    const read = SCOPE_SECTIONS[key];
    return !read || JSON.stringify(read(before)) !== JSON.stringify(read(after));
  });
}

export interface BuilderSelection {
  selectedPageId: string | null;
  selectedElementIds: string[];
  selectedElementId: string | null;
  selectedMasterElementId: string | null;
}

// Build (a) the inverse snapshot to push onto the redo/undo stack and
// (b) the project patch to apply, given the snapshot the user is rolling
// back to. UI scopes overlay onto project.ui; project scopes overlay
// directly onto the project. Only scopes present in the original snapshot
// are touched — that's the point of the scoped API.
//
// A Builder edit is the same overlay run forward (projectEdit in
// views/ui-builder/useEditRun.ts): the snapshot is then the new values, and the
// returned redoSnapshot, what those parts were, is the edit's undo entry.
export function computeRollbackPatch(
  snapshot: UndoScope,
  project: ProjectConfig,
): {
  redoSnapshot: UndoScope;
  projectPatch: Partial<ProjectConfig>;
} {
  const redoSnapshot: UndoScope = {};
  const uiPatch: Partial<ProjectConfig["ui"]> = {};
  const projectPatch: Partial<ProjectConfig> = {};
  let touchesUi = false;

  if ("pages" in snapshot) {
    redoSnapshot.pages = project.ui.pages;
    uiPatch.pages = snapshot.pages;
    touchesUi = true;
  }
  if ("settings" in snapshot) {
    redoSnapshot.settings = project.ui.settings;
    uiPatch.settings = snapshot.settings;
    touchesUi = true;
  }
  if ("master_elements" in snapshot) {
    redoSnapshot.master_elements = project.ui.master_elements ?? [];
    uiPatch.master_elements = snapshot.master_elements;
    touchesUi = true;
  }
  if ("custom_css" in snapshot) {
    redoSnapshot.custom_css = project.ui.custom_css ?? "";
    uiPatch.custom_css = snapshot.custom_css;
    touchesUi = true;
  }
  if ("page_groups" in snapshot) {
    redoSnapshot.page_groups = project.ui.page_groups ?? [];
    uiPatch.page_groups = snapshot.page_groups;
    touchesUi = true;
  }
  if ("macros" in snapshot) {
    redoSnapshot.macros = project.macros;
    projectPatch.macros = snapshot.macros;
  }
  if ("variables" in snapshot) {
    redoSnapshot.variables = project.variables;
    projectPatch.variables = snapshot.variables;
  }

  if (touchesUi) {
    projectPatch.ui = { ...project.ui, ...uiPatch };
  }

  return { redoSnapshot, projectPatch };
}

export function repairSelection(
  scope: UndoScope,
  current: {
    selectedPageId: string | null;
    selectedElementIds: string[];
    selectedMasterElementId: string | null;
  },
  fallback: { pages: UIPage[]; masters: MasterElement[] },
): BuilderSelection {
  const pages = scope.pages ?? fallback.pages;
  const masters = scope.master_elements ?? fallback.masters;

  let { selectedPageId, selectedElementIds, selectedMasterElementId } = current;

  if (selectedPageId) {
    const page = pages.find((p) => p.id === selectedPageId);
    if (!page) {
      selectedPageId = pages[0]?.id ?? null;
      selectedElementIds = [];
    } else {
      selectedElementIds = selectedElementIds.filter((eid) =>
        page.elements.some((e) => e.id === eid),
      );
    }
  }

  if (selectedMasterElementId && !masters.some((m) => m.id === selectedMasterElementId)) {
    selectedMasterElementId = null;
  }

  return {
    selectedPageId,
    selectedElementIds,
    selectedElementId: selectedElementIds[0] || null,
    selectedMasterElementId,
  };
}

// Selection to apply after rolling back to `scope`. Pages/elements/masters
// that exist in the applied snapshot but not in the current project are
// being re-created by this rollback (undo of a delete, redo of an add or
// paste) — select them so the canvas and Properties panel follow the
// change, matching how a forward add selects the new element. When nothing
// re-appears, fall back to repairing the existing selection against the
// rolled-back state.
export function selectionAfterRollback(
  scope: UndoScope,
  current: {
    selectedPageId: string | null;
    selectedElementIds: string[];
    selectedMasterElementId: string | null;
  },
  project: ProjectConfig,
): BuilderSelection {
  const repaired = repairSelection(scope, current, {
    pages: project.ui.pages,
    masters: project.ui.master_elements ?? [],
  });

  if (scope.pages) {
    const currentPages = new Map(
      project.ui.pages.map((p) => [p.id, new Set(p.elements.map((e) => e.id))]),
    );
    // A whole page re-appears (undo of a page delete): select the page
    // itself, not every element on it.
    const newPage = scope.pages.find((p) => !currentPages.has(p.id));
    if (newPage) {
      return {
        selectedPageId: newPage.id,
        selectedElementIds: [],
        selectedElementId: null,
        selectedMasterElementId: null,
      };
    }
    for (const page of scope.pages) {
      const existing = currentPages.get(page.id);
      const appeared = page.elements.filter((e) => !existing?.has(e.id)).map((e) => e.id);
      if (appeared.length > 0) {
        return {
          selectedPageId: page.id,
          selectedElementIds: appeared,
          selectedElementId: appeared[0],
          selectedMasterElementId: null,
        };
      }
    }
  }

  if (scope.master_elements) {
    const currentMasters = new Set((project.ui.master_elements ?? []).map((m) => m.id));
    const appearedMaster = scope.master_elements.find((m) => !currentMasters.has(m.id));
    if (appearedMaster) {
      return {
        selectedPageId: repaired.selectedPageId,
        selectedElementIds: [],
        selectedElementId: null,
        selectedMasterElementId: appearedMaster.id,
      };
    }
  }

  return repaired;
}
