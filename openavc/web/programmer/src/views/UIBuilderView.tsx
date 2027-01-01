import { useEffect } from "react";
import { DndContext } from "@dnd-kit/core";
import { useProjectStore } from "../store/projectStore";
import { useFlushBeforeUnload } from "../store/saveState";
import { useBuilderSidebarStore } from "../store/builderSidebarStore";
import { useUIBuilderStore } from "../store/uiBuilderStore";
import { addCollection } from "../store/collectionChanges";
import { usePluginStore } from "../store/pluginStore";
import { EditBar } from "../components/collections/EditBar";
import { CanvasToolbar } from "../components/ui-builder/CanvasToolbar";
import { useEditRun } from "./ui-builder/useEditRun";
import { useBuilderShortcuts } from "./ui-builder/builderShortcuts";
import { useElementEdits } from "./ui-builder/useElementEdits";
import { usePaletteDrop } from "./ui-builder/usePaletteDrop";
import { PaletteDragOverlay } from "./ui-builder/PaletteDragGhost";
import { useRequestedValidate, useValidation } from "./ui-builder/ValidationReport";
import { BuilderDialogs, themeListChange, useBuilderDialogs } from "./ui-builder/BuilderDialogs";
import { BuilderContextMenu } from "./ui-builder/BuilderContextMenu";
import { ToolbarActions } from "./ui-builder/ToolbarActions";
import { BuilderSidebar } from "./ui-builder/BuilderSidebar";
import { BuilderProperties } from "./ui-builder/BuilderProperties";
import { useBuilderTheme } from "./ui-builder/builderTheme";
import { usePanelEdits } from "./ui-builder/panelEdits";
import { useShownPage } from "./ui-builder/useShownPage";
import { BuilderCanvas } from "./ui-builder/BuilderCanvas";
import { BuilderNote } from "./ui-builder/BuilderNote";
import { BuilderFrame, frameParts } from "./ui-builder/BuilderFrame";

export function UIBuilderView() {
  const project = useProjectStore((s) => s.project);
  const run = useEditRun();
  const { pages, page: currentPage, masters: masterElements, locked: lockedElementIds, hidden: hiddenElementIds } =
    useShownPage(project);

  // Reactive selectors — only subscribe to values that affect render
  const selectedElementId = useUIBuilderStore((s) => s.selectedElementId);
  const selectedElementIds = useUIBuilderStore((s) => s.selectedElementIds);
  const selectedMasterElementId = useUIBuilderStore((s) => s.selectedMasterElementId);
  const previewMode = useUIBuilderStore((s) => s.previewMode);
  const activeLayoutId = useUIBuilderStore((s) => s.activeLayoutId);
  const clipboard = useUIBuilderStore((s) => s.clipboard);

  const panelElements = usePluginStore((s) => s.extensions.panel_elements);

  const showPalette = useBuilderSidebarStore((s) => s.open);
  const leftTab = useBuilderSidebarStore((s) => s.tab);
  const { toggle: togglePalette, choose: setLeftTab } = useBuilderSidebarStore.getState();
  // Taken away on an earlier visit, it is back on this one.
  useEffect(() => useBuilderSidebarStore.setState({ open: true }), []);
  const dialogs = useBuilderDialogs();
  const validation = useValidation(project);
  useRequestedValidate(project, validation.run);
  const theme = useBuilderTheme(project?.ui, currentPage);

  useFlushBeforeUnload();

  const edits = useElementEdits({
    project,
    page: currentPage,
    layoutId: activeLayoutId,
    run,
    clipboard,
    selected: { elementId: selectedElementId, masterId: selectedMasterElementId },
  });

  const panelEdits = usePanelEdits(project, run, theme);

  const palette = usePaletteDrop({
    page: currentPage,
    layoutId: activeLayoutId,
    panelElements,
    onAdd: edits.add,
    onAddCollection: addCollection,
  });

  useBuilderShortcuts({
    previewMode,
    page: currentPage,
    activeLayoutId,
    masters: masterElements,
    selectedIds: selectedElementIds,
    selectedMasterId: selectedMasterElementId,
    locked: lockedElementIds,
    hasClipboard: !!clipboard,
    togglePalette,
    edits,
  });

  if (!project) return <BuilderNote>Loading project...</BuilderNote>;
  const parts = frameParts(previewMode, showPalette);

  return (
    <DndContext {...palette.dndProps}>
      <BuilderFrame
        parts={parts}
        toolbar={
          // Two fixed rows; the dialogs' buttons dock at the end of the pages row.
          <CanvasToolbar
            pages={pages}
            selectedPageId={currentPage?.id || null}
            onValidate={validation.run}
            issueCount={validation.count}
            trailing={
              parts.dialogButtons ? (
                <ToolbarActions
                  onTheme={() => dialogs.show("studio")}
                  onStylesheet={() => dialogs.show("stylesheet")}
                  onSettings={() => dialogs.showSettings("general")}
                />
              ) : undefined
            }
          />
        }
        left={
          <BuilderSidebar
            tab={leftTab}
            onTab={setLeftTab}
            page={currentPage}
            masters={masterElements}
            locked={lockedElementIds}
            hidden={hiddenElementIds}
            onAdd={palette.add}
            edits={edits}
          />
        }
        over={<EditBar kind="page" id={currentPage?.id} />}
        canvas={<BuilderCanvas page={currentPage} masters={project.ui?.master_elements} themeDefaults={theme.defaultsOn} />}
        right={
          <BuilderProperties
            page={currentPage}
            masters={masterElements}
            project={project}
            theme={theme}
            onThemeChange={themeListChange(dialogs, panelEdits.chooseTheme)}
            onPageTheme={(id) => currentPage && panelEdits.choosePageTheme(currentPage.id, id)}
            onOpenStylesheet={() => dialogs.show("stylesheet")}
            onOpenAutomatic={() => dialogs.showSettings("automatic")}
            edits={edits}
          />
        }
      />

      <PaletteDragOverlay ghost={palette.ghost} />

      <BuilderContextMenu edits={edits} page={currentPage} />

      <BuilderDialogs
        dialogs={dialogs}
        project={project}
        page={currentPage}
        theme={theme}
        edits={panelEdits}
        validation={validation}
      />
    </DndContext>
  );
}
