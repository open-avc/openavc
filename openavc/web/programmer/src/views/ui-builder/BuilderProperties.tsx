/**
 * The UI Builder's right panel: the Properties panel for what is selected on
 * the page on screen (a control, a master, or else the page itself), bound to
 * the edits of a control or a master and to the theme list.
 *
 * The control selected is looked for among the page on screen's controls and
 * the master among the masters; what is selected is the Builder store's. The
 * frame draws it except in preview (`frameParts`, BuilderFrame.tsx).
 */
import { useMemo } from "react";
import type { MasterElement, ProjectConfig, UIElement, UIPage } from "../../api/types";
import { PropertiesPanel } from "../../components/ui-builder/PropertiesPanel";
import { AutomaticPanelContext } from "../../components/ui-builder/PropertySections/automaticPanel";
import { ThemeDrawnContext, type ThemeDrawn } from "../../components/ui-builder/PropertySections/themeDrawn";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import type { ThemeDefaultsOn } from "../../components/ui-builder/themeReferences";
import type { ThemeDefaults, ThemeSummary } from "./builderTheme";
import type { ElementEdits } from "./useElementEdits";

export interface BuilderPropertiesProps {
  /** The page on screen. */
  page: UIPage | null;
  masters: MasterElement[];
  project: ProjectConfig;
  /** The theme the project draws (`projectId`), the defaults of the one the
   *  page on screen is drawn in (and as the theme holds them, `ownDefaults`,
   *  for any page `defaultsOn`), which of them follow a theme variable
   *  (`follows`) and the theme list. */
  theme: {
    projectId: string; defaults: ThemeDefaults; ownDefaults: ThemeDefaults; defaultsOn: ThemeDefaultsOn;
    follows: Record<string, Record<string, string>>; themes: ThemeSummary[];
  };
  /** What the theme list chooses with, for the project and for the page on
   *  screen; none while the Theme Studio is open. */
  onThemeChange: ((id: string) => void) | undefined;
  onPageTheme: (id: string) => void;
  onOpenStylesheet: () => void;
  /** Opens Panel Settings on what the panel does on its own. */
  onOpenAutomatic: () => void;
  edits: Pick<ElementEdits, "editControl" | "rename" | "editPage" | "reparent" | "editMaster" | "demote" | "deleteMaster">;
}

/** The control selected, if it is on the page on screen. */
function controlSelected(page: UIPage | null, id: string | null): UIElement | null {
  return page?.elements.find((e) => e.id === id) || null;
}

function masterSelected(masters: MasterElement[], id: string | null): MasterElement | null {
  return id ? masters.find((m) => m.id === id) || null : null;
}

/** The theme's colours for the type the Properties panel shows (a master over a control, as it does). */
function themeDrawnFor(theme: BuilderPropertiesProps["theme"], shown: { type: string } | null): ThemeDrawn {
  return shown ? { defaults: theme.defaults[shown.type], follows: theme.follows[shown.type] } : {};
}

export function BuilderProperties({ page, masters, project, theme, onThemeChange, onPageTheme, onOpenStylesheet, onOpenAutomatic, edits }: BuilderPropertiesProps) {
  const selectedElementId = useUIBuilderStore((s) => s.selectedElementId);
  const selectedElementIds = useUIBuilderStore((s) => s.selectedElementIds);
  const selectedMasterElementId = useUIBuilderStore((s) => s.selectedMasterElementId);
  const element = controlSelected(page, selectedElementId);
  const master = masterSelected(masters, selectedMasterElementId);
  const settings = project.ui?.settings;
  const automatic = useMemo(() => ({ settings, open: onOpenAutomatic }), [settings, onOpenAutomatic]);
  return (
    <div
      style={{
        height: "100%",
        overflow: "auto",
        borderLeft: "1px solid var(--border-color)",
        background: "var(--bg-surface)",
      }}
    >
      <ThemeDrawnContext.Provider value={themeDrawnFor(theme, master && page ? master : element)}>
        <AutomaticPanelContext.Provider value={automatic}>
          <PropertiesPanel
            element={element}
            selectedElementIds={selectedElementIds}
            masterElement={master}
            page={page}
            project={project}
            themeDefaults={theme.defaults}
            themeOwnDefaults={theme.ownDefaults}
            themeDefaultsOn={theme.defaultsOn}
            themes={theme.themes}
            currentThemeId={theme.projectId}
            onThemeChange={onThemeChange}
            onPageTheme={onPageTheme}
            onOpenStylesheet={onOpenStylesheet}
            onChange={edits.editControl}
            onRenameElement={edits.rename}
            onPageChange={edits.editPage}
            onReparent={edits.reparent}
            onMasterElementChange={edits.editMaster}
            onDemoteMaster={edits.demote}
            onDeleteMaster={edits.deleteMaster}
          />
        </AutomaticPanelContext.Provider>
      </ThemeDrawnContext.Provider>
    </div>
  );
}
