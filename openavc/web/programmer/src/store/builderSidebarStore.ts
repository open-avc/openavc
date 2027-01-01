/** The UI Builder's left panel: whether it is open, and its tab, which
 *  outlives the panel (preview and Ctrl+E take it away). Kept here so that
 *  anything can open it on a tab. */
import { create } from "zustand";
import { useNavigationStore } from "./navigationStore";
import { useUIBuilderStore } from "./uiBuilderStore";

export type SidebarTab = "elements" | "outline" | "collections";

interface BuilderSidebarStore {
  open: boolean;
  tab: SidebarTab;
  toggle: () => void;
  choose: (tab: SidebarTab) => void;
}

export const useBuilderSidebarStore = create<BuilderSidebarStore>((set) => ({
  open: true,
  tab: "elements",
  toggle: () => set((s) => ({ open: !s.open })),
  choose: (tab) => set({ tab }),
}));

/** Go to the UI Builder with a tab of its left panel open. */
export function showBuilderTab(tab: SidebarTab) {
  useBuilderSidebarStore.setState({ open: true, tab });
  showBuilder();
}

/** Go to the UI Builder with all of the page on screen in view. */
export function showWholePage() {
  useUIBuilderStore.setState({ wholePageAsked: true });
  showBuilder();
}

/** Go to the UI Builder, to work on a page rather than try it. */
export function showBuilder() {
  if (useUIBuilderStore.getState().previewMode) useUIBuilderStore.getState().setPreviewMode(false);
  if (useNavigationStore.getState().activeView !== "ui-builder") useNavigationStore.getState().navigateTo("ui-builder");
}
