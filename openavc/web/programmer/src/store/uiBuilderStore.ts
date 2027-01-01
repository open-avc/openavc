import { create } from "zustand";
import type { UIElement, Placement, ProjectConfig } from "../api/types";
import { dropWithProjectUndo, useProjectStore } from "./projectStore";
import {
  computeRollbackPatch,
  selectionAfterRollback,
  undoHistoryIsStale,
  type ServerStep,
  type UndoEntry,
  type UndoScope,
} from "./uiBuilderStore.helpers";

export type { ServerStep, StepOutcome, UndoEntry, UndoScope } from "./uiBuilderStore.helpers";

/** How long after its last edit a run of quick edits ends. */
export const RUN_IDLE_MS = 800;

/** The run of quick edits in progress: the parts of the project its undo
 *  entry holds, by their UndoScope names. */
export interface EditRunState {
  parts: string[];
}

// The open run's idle timer. Only the run it was set for may end on it, so a
// timer left over from a run the store no longer holds does nothing.
let runTimer: ReturnType<typeof setTimeout> | undefined;

interface UIBuilderStore {
  selectedPageId: string | null;
  /** The layout being authored. null means the page's primary, which is the
   *  only one there is until a page grows a second arrangement. Every geometry
   *  read and write passes this through rather than assuming the primary. */
  activeLayoutId: string | null;
  selectedElementId: string | null;
  selectedElementIds: string[];
  selectedMasterElementId: string | null;
  previewMode: boolean;
  showGrid: boolean;
  zoom: number;
  /** The canvas is to zoom out until all of the page is in view (CanvasFrame.tsx). */
  wholePageAsked: boolean;
  screenPresetIndex: number;
  /** Copied elements plus where they sat — geometry lives in the page's
   *  layout now, not on the element, so a copy has to carry both halves. */
  clipboard: { elements: UIElement[]; placements: Record<string, Placement> } | null;
  contextMenu: { x: number; y: number; elementId: string; isMaster?: boolean } | null;
  undoStack: UndoEntry[];
  redoStack: UndoEntry[];
  /** What was done before a collection was opened to be changed. It can be
   *  undone once that is closed (`collectionEdits.ts`). */
  undoBefore: UndoEntry[];
  /** A run of quick edits (typing in a field, a held arrow key, a dragged
   *  colour) is one undo entry. This is the run in progress, null when there
   *  is none. It lives here so that every other writer ends it without
   *  knowing about it: any entry pushed, undone or redone ends the run, and
   *  the next quick edit starts an entry of its own. */
  editRun: EditRunState | null;
  /** An undo or redo the server is carrying out; until it answers, neither
   *  runs again. */
  stepping: boolean;
  lastMutationTime: number;
  activeDragSource: string | null;
  /** A palette drag over the canvas, snapped live: the footprint to draw, the
   *  guides it is stuck to, and the container it would join. Fed by the view's
   *  drag-move handler and drawn by the canvas, so dragging IN shows exactly
   *  what a move shows — and the drop commits exactly this box. */
  paletteDragPreview: {
    placement: Placement;
    guidesX: number[];
    guidesY: number[];
    adoptInto: string | null;
    label: string;
  } | null;
  /** Containers folded shut in the Outline tree. A view preference, not project
   *  data, but it lives here rather than in the panel so it survives switching
   *  to the palette tab and back. */
  collapsedOutlineIds: string[];
  /** The size the panel canvas draws each element's text at before the
   *  element's own font_size, in rem, by element id. The panel iframe posts it
   *  after every render (`openavc:editor-text-defaults`) and the Style panel
   *  shows it as the Font Size placeholder. It is the ONLY source the Builder
   *  has for that number: the panel's default is one CSS token, and a copy of
   *  it here is exactly the drift this replaced. */
  textDefaultsRem: Record<string, number>;
  editableTextIds: Set<string>;
  /** Elements drawing words an author cannot edit in place, and the sentence
   *  saying why. Only the cases worth explaining are listed. */
  textRefusals: Record<string, string>;
  /** Another screen asked for Validate's report (the update notice's
   *  button); the Builder opens it on arriving and clears this. */
  validateRequested: boolean;

  selectPage: (id: string | null) => void;
  requestValidate: (requested: boolean) => void;
  selectLayout: (layoutId: string | null) => void;
  selectElement: (id: string | null) => void;
  selectElements: (ids: string[]) => void;
  toggleSelectElement: (id: string) => void;
  selectMasterElement: (id: string | null) => void;
  setPreviewMode: (v: boolean) => void;
  toggleGrid: () => void;
  setZoom: (zoom: number) => void;
  setScreenPresetIndex: (index: number) => void;
  setClipboard: (
    el: { elements: UIElement[]; placements: Record<string, Placement> } | null,
  ) => void;
  setContextMenu: (
    menu: { x: number; y: number; elementId: string; isMaster?: boolean } | null,
  ) => void;
  /** An undo entry of its own. Ends the run in progress. */
  pushUndo: (snapshot: UndoScope, description: string) => void;
  /** An undo entry for a change the server made (a collection added), which
   *  only the server can take back. */
  pushStep: (step: ServerStep, description: string) => void;
  /** A quick edit: one undo entry for the whole run. The run's first edit
   *  pushes the entry; a later one joins it when it comes within RUN_IDLE_MS
   *  of the last and names only parts of the project that entry holds. An
   *  edit of another part (a theme override after a control's label) starts
   *  an entry of its own: joined, its undo would put back only the first. */
  joinUndo: (snapshot: UndoScope, description: string) => void;
  /** End the run in progress, so the next quick edit starts an entry of its own. */
  endEditRun: () => void;
  undo: () => void;
  redo: () => void;
  /** Drop the history only when an external project change actually moved a
   *  section the pending entries would overwrite. Returns whether it did, so
   *  the caller can say so — a stack that vanishes silently is worse than one
   *  that is kept, because the next Ctrl+Z then reverts an older change. */
  clearUndoHistoryIfStale: (
    before: ProjectConfig | null,
    after: ProjectConfig | null,
    changed?: readonly string[] | null,
  ) => boolean;
  /** Drop the whole history and end the run in progress. */
  clearUndoHistory: () => void;
  touchMutation: () => void;
  setActiveDragSource: (source: string | null) => void;
  setPaletteDragPreview: (
    preview: UIBuilderStore["paletteDragPreview"],
  ) => void;
  setTextDefaultsRem: (textDefaultsRem: Record<string, number>) => void;
  /** Elements whose text can be edited in place, as the panel last reported
   *  them. Per element rather than per type: only the renderer knows whether a
   *  given control is drawing words an author owns. */
  setEditableTextIds: (
    editableTextIds: Set<string>,
    textRefusals: Record<string, string>,
  ) => void;
  toggleLock: (elementId: string) => void;
  toggleOutlineCollapse: (elementId: string) => void;
}

export const useUIBuilderStore = create<UIBuilderStore>((set, get) => ({
  selectedPageId: null,
  activeLayoutId: null,
  selectedElementId: null,
  selectedElementIds: [],
  selectedMasterElementId: null,
  previewMode: false,
  showGrid: true,
  zoom: 1,
  wholePageAsked: false,
  screenPresetIndex: 0,
  clipboard: null,
  contextMenu: null,
  undoStack: [],
  redoStack: [],
  undoBefore: [],
  editRun: null,
  stepping: false,
  lastMutationTime: 0,
  activeDragSource: null,
  paletteDragPreview: null,
  collapsedOutlineIds: [],
  textDefaultsRem: {},
  editableTextIds: new Set<string>(),
  textRefusals: {},
  validateRequested: false,

  requestValidate: (validateRequested) => set({ validateRequested }),

  // Switching pages drops back to the primary layout: a layout id belongs to
  // one page, so carrying it across would point at nothing.
  selectPage: (id) => set({ selectedPageId: id, activeLayoutId: null, selectedElementId: null, selectedElementIds: [], selectedMasterElementId: null }),

  selectLayout: (activeLayoutId) => set({ activeLayoutId }),

  selectElement: (id) => set({
    selectedElementId: id,
    selectedElementIds: id ? [id] : [],
    selectedMasterElementId: null,
    contextMenu: null,
  }),

  // A whole selection at once -- what a marquee produces. The first id is the
  // primary, so it is the one the Properties panel shows and the one match-size
  // measures against.
  selectElements: (ids) => set({
    selectedElementIds: ids,
    selectedElementId: ids[0] ?? null,
    selectedMasterElementId: null,
    contextMenu: null,
  }),

  toggleSelectElement: (id) => {
    const { selectedElementIds } = get();
    let newIds: string[];
    if (selectedElementIds.includes(id)) {
      newIds = selectedElementIds.filter((eid) => eid !== id);
    } else {
      newIds = [...selectedElementIds, id];
    }
    set({
      selectedElementIds: newIds,
      selectedElementId: newIds[0] || null,
      selectedMasterElementId: null,
      contextMenu: null,
    });
  },

  selectMasterElement: (id) => set({ selectedMasterElementId: id, selectedElementId: null, selectedElementIds: [], contextMenu: null }),

  setPreviewMode: (previewMode) =>
    set({ previewMode, selectedElementId: null, selectedElementIds: [], selectedMasterElementId: null, contextMenu: null }),

  toggleGrid: () => set((s) => ({ showGrid: !s.showGrid })),

  setZoom: (zoom) => set({ zoom: Math.max(0.25, Math.min(2, zoom)) }),

  setScreenPresetIndex: (screenPresetIndex) => set({ screenPresetIndex }),

  setClipboard: (clipboard) => set({ clipboard }),

  setContextMenu: (contextMenu) => set({ contextMenu }),

  pushUndo: (snapshot, description) => {
    clearTimeout(runTimer);
    const { undoStack } = get();
    set({
      undoStack: [...undoStack.slice(-49), { description, snapshot }],
      redoStack: [],
      editRun: null,
    });
  },

  pushStep: (step, description) => {
    get().pushUndo({}, description);
    set((s) => ({ undoStack: [...s.undoStack.slice(0, -1), { description, snapshot: {}, step }] }));
  },

  joinUndo: (snapshot, description) => {
    const parts = Object.keys(snapshot);
    let run = get().editRun;
    if (!run || !parts.every((part) => run!.parts.includes(part))) {
      get().pushUndo(snapshot, description);
      run = { parts };
      set({ editRun: run });
    }
    clearTimeout(runTimer);
    const open = run;
    runTimer = setTimeout(() => {
      if (get().editRun === open) set({ editRun: null });
    }, RUN_IDLE_MS);
  },

  endEditRun: () => {
    clearTimeout(runTimer);
    if (get().editRun) set({ editRun: null });
  },

  undo: () => {
    get().endEditRun();
    const { undoStack, redoStack, stepping } = get();
    if (undoStack.length === 0 || stepping) return;
    if (undoStack[undoStack.length - 1].step) return void takeStep("undoStack", "redoStack");
    const projectStore = useProjectStore.getState();
    const project = projectStore.project;
    if (!project) return;

    const entry = undoStack[undoStack.length - 1];
    const { redoSnapshot, projectPatch } = computeRollbackPatch(entry.snapshot, project);

    const newSelection = selectionAfterRollback(
      entry.snapshot,
      {
        selectedPageId: get().selectedPageId,
        selectedElementIds: get().selectedElementIds,
        selectedMasterElementId: get().selectedMasterElementId,
      },
      project,
    );

    set({
      undoStack: undoStack.slice(0, -1),
      redoStack: [...redoStack, { description: entry.description, snapshot: redoSnapshot }],
      ...newSelection,
    });

    projectStore.update(projectPatch);
    // update() only marks the project dirty — arm the shared debounce like
    // the project store's own undo does, or the rolled-back state never
    // persists (flushSave and the unload handler no-op without a timer).
    projectStore.debouncedSave(100);
  },

  redo: () => {
    get().endEditRun();
    const { undoStack, redoStack, stepping } = get();
    if (redoStack.length === 0 || stepping) return;
    if (redoStack[redoStack.length - 1].step) return void takeStep("redoStack", "undoStack");
    const projectStore = useProjectStore.getState();
    const project = projectStore.project;
    if (!project) return;

    const entry = redoStack[redoStack.length - 1];
    const { redoSnapshot: undoSnapshot, projectPatch } = computeRollbackPatch(entry.snapshot, project);

    const newSelection = selectionAfterRollback(
      entry.snapshot,
      {
        selectedPageId: get().selectedPageId,
        selectedElementIds: get().selectedElementIds,
        selectedMasterElementId: get().selectedMasterElementId,
      },
      project,
    );

    set({
      undoStack: [...undoStack, { description: entry.description, snapshot: undoSnapshot }],
      redoStack: redoStack.slice(0, -1),
      ...newSelection,
    });

    projectStore.update(projectPatch);
    projectStore.debouncedSave(100);
  },

  clearUndoHistoryIfStale: (before, after, changed) => {
    const { undoBefore, undoStack, redoStack } = get();
    const all = [...undoBefore, ...undoStack, ...redoStack];
    if (all.length === 0 || !undoHistoryIsStale(all, before, after, changed)) return false;
    get().clearUndoHistory();
    return true;
  },

  clearUndoHistory: () => {
    // The run goes too: left open, the next quick edit joins an entry that
    // no longer exists and is pushed nowhere.
    get().endEditRun();
    set({ undoStack: [], redoStack: [], undoBefore: [] });
  },

  touchMutation: () => {
    set({ lastMutationTime: Date.now() });
    // Route through the shared project store debounce so flushSave / Ctrl+S
    // / unload handlers can flush UI Builder edits too. 2 s matches the
    // previous local timer.
    useProjectStore.getState().debouncedSave(2000);
  },

  setActiveDragSource: (activeDragSource) => set({ activeDragSource }),

  setPaletteDragPreview: (paletteDragPreview) => set({ paletteDragPreview }),

  setTextDefaultsRem: (textDefaultsRem) => set({ textDefaultsRem }),

  setEditableTextIds: (editableTextIds, textRefusals) =>
    set({ editableTextIds, textRefusals }),

  // Lock lives in the project, not here: a lock that evaporates on reload is
  // worse than none, because you only find out after something has moved.
  toggleLock: (elementId) => {
    const projectStore = useProjectStore.getState();
    const project = projectStore.project;
    if (!project) return;
    const ui = project.ui;

    const master = (ui.master_elements ?? []).find((m) => m.id === elementId);
    if (master) {
      get().pushUndo({ master_elements: ui.master_elements ?? [] }, master.locked ? "Unlock element" : "Lock element");
      projectStore.update({
        ui: {
          ...ui,
          master_elements: (ui.master_elements ?? []).map((m) =>
            m.id === elementId ? { ...m, locked: !m.locked } : m,
          ),
        },
      });
      get().touchMutation();
      return;
    }

    const page = ui.pages.find((p) => p.elements.some((el) => el.id === elementId));
    if (!page) return;
    const element = page.elements.find((el) => el.id === elementId)!;
    get().pushUndo({ pages: ui.pages }, element.locked ? "Unlock element" : "Lock element");
    projectStore.update({
      ui: {
        ...ui,
        pages: ui.pages.map((p) =>
          p.id === page.id
            ? {
                ...p,
                elements: p.elements.map((el) =>
                  el.id === elementId ? { ...el, locked: !el.locked } : el,
                ),
              }
            : p,
        ),
      },
    });
    get().touchMutation();
  },

  toggleOutlineCollapse: (elementId) =>
    set((s) => ({
      collapsedOutlineIds: s.collapsedOutlineIds.includes(elementId)
        ? s.collapsedOutlineIds.filter((id) => id !== elementId)
        : [...s.collapsedOutlineIds, elementId],
    })),

}));

/** Have the server take back, or make again, the last entry of `from`, and move
 *  it to `to` once it is done. */
async function takeStep(from: "undoStack" | "redoStack", to: "undoStack" | "redoStack"): Promise<void> {
  const { getState, setState } = useUIBuilderStore;
  const last = () => getState()[from][getState()[from].length - 1];
  const entry = last();
  setState({ stepping: true });
  const outcome = await (from === "undoStack" ? entry.step!.back() : entry.step!.again()).finally(
    () => setState({ stepping: false }),
  );
  if (outcome === "part") getState().clearUndoHistory();
  // The history may have been dropped, or added to, while the server worked.
  if (last() !== entry) return;
  if (outcome === "done" || outcome === "differs") {
    setState((s) => ({ ...s, [from]: outcome === "done" ? s[from].slice(0, -1) : [], [to]: [...s[to], entry] }));
  }
  // What was undone before it, or after it, was made with it in the project.
  else if (outcome === "gone") setState((s) => ({ undoStack: s.undoStack.filter((one) => one !== entry), redoStack: [] }));
}

// A forced reload replaces the project this history was made on, and the
// project store drops its own history with it; this one goes too, or its
// next undo writes the replaced project's pages back. A plain refetch is
// clearUndoHistoryIfStale's to decide, by what it moved.
// So does what is selected: it is not in the project that is there now.
dropWithProjectUndo(() => {
  useUIBuilderStore.getState().clearUndoHistory();
  useUIBuilderStore.getState().selectElements([]);
});
