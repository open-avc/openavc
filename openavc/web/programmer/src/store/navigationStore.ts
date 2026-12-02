/**
 * Navigation store — centralized view routing with optional focus targets.
 *
 * Allows any component to trigger cross-view navigation:
 *   navigateTo("macros", { type: "macro", id: "system_on" })
 *   navigateTo("scripts", { type: "script", id: "status_updater", detail: "line:12" })
 *   navigateTo("ui-builder", { type: "element", id: "btn_power", detail: "page:main_panel" })
 *
 * A view that holds work it cannot keep when it closes (a plugin's own page
 * that says it has unsaved changes) names it with setUnsaved. While one is
 * named, a change of view waits in pendingLeave for the person's answer
 * (LeaveUnsavedDialog), whichever way it was asked for: the sidebar, a link
 * from another view, the browser's Back, or an address typed with a hash.
 */
import { create } from "zustand";
import type { ViewId } from "../components/layout/Sidebar";

export interface FocusTarget {
  type: string; // "macro", "script", "element"
  id: string; // item ID within the view
  detail?: string; // extra context: "line:12", "page:main_panel", "trigger:t1"
}

/** A change of view waiting on the person's answer. */
export interface PendingLeave {
  view: ViewId;
  focus?: FocusTarget;
}

interface NavigationState {
  activeView: ViewId;
  pendingFocus: FocusTarget | null;
  /** The name of what the open view would lose by closing; null for nothing. */
  unsaved: string | null;
  pendingLeave: PendingLeave | null;

  /** Switch to a view, optionally setting a focus target for the destination. */
  navigateTo: (view: ViewId, focus?: FocusTarget) => void;

  /** Called by destination view to claim and clear the pending focus (one-shot). */
  consumeFocus: () => FocusTarget | null;

  /** Name what the open view would lose by closing, or null once it is saved. */
  setUnsaved: (name: string | null) => void;
  /** Make the change of view that was waiting, losing the unsaved work. */
  confirmLeave: () => void;
  /** Stay on the open view. */
  cancelLeave: () => void;
}

const KNOWN_VIEWS: ViewId[] = [
  "dashboard", "project", "devices", "variables",
  "ui-builder", "macros", "scripts", "plugins",
  "isc", "ai", "cloud", "log", "settings", "updates",
];

/** Whether a name is one of the IDE's views: a built-in one, or a plugin's. */
export function isView(name: unknown): name is ViewId {
  if (typeof name !== "string") return false;
  return name.startsWith("plugin-view:") || KNOWN_VIEWS.includes(name as ViewId);
}

// Read initial view from URL hash (e.g. #devices → "devices")
function viewFromHash(): ViewId {
  let hash = window.location.hash.slice(1); // remove #
  if (!hash) return "dashboard";
  // Discovery and Drivers are now sub-tabs within Devices view
  if (hash === "discovery" || hash === "drivers") hash = "devices";
  // A plugin's view ("plugin-view:...") or one of the IDE's own.
  return isView(hash) ? hash : "dashboard";
}

/** Put a view's hash in the address bar without firing hashchange. */
function showHash(view: ViewId) {
  const newHash = view === "dashboard" ? "" : view;
  if (window.location.hash.slice(1) !== newHash) {
    window.history.pushState(null, "", newHash ? `#${newHash}` : window.location.pathname);
  }
}

export const useNavigationStore = create<NavigationState>((set, get) => ({
  activeView: viewFromHash(),
  pendingFocus: null,
  unsaved: null,
  pendingLeave: null,

  navigateTo: (view, focus) => {
    if (get().unsaved !== null && view !== get().activeView) {
      set({ pendingLeave: { view, focus } });
      return;
    }
    set({ activeView: view, pendingFocus: focus ?? null });
    showHash(view);
  },

  consumeFocus: () => {
    const focus = get().pendingFocus;
    if (focus) set({ pendingFocus: null });
    return focus;
  },

  setUnsaved: (name) => set(name === null ? { unsaved: null, pendingLeave: null } : { unsaved: name }),

  confirmLeave: () => {
    const leave = get().pendingLeave;
    if (!leave) return;
    set({ unsaved: null, pendingLeave: null });
    get().navigateTo(leave.view, leave.focus);
  },

  cancelLeave: () => set({ pendingLeave: null }),
}));

// Adopt whatever view the URL hash currently names. While the open view holds
// unsaved work the address goes back to it, and the change waits to be asked.
function syncViewFromHash() {
  const view = viewFromHash();
  const { activeView, unsaved } = useNavigationStore.getState();
  if (view === activeView) return;
  if (unsaved !== null) {
    showHash(activeView);
    useNavigationStore.setState({ pendingLeave: { view } });
    return;
  }
  useNavigationStore.setState({ activeView: view, pendingFocus: null });
}

// Browser back/forward.
window.addEventListener("popstate", syncViewFromHash);

// External deep links into an ALREADY-OPEN tab. Opening ".../programmer#updates"
// when the IDE is already up is a same-document navigation: the browser reuses
// the tab and fires hashchange, not popstate, so without this the view never
// changes. (The tray's "Check for Updates" is the caller that surfaced it.)
// navigateTo() moves the hash with pushState, which fires neither event, so
// internal navigation can't loop back through here.
window.addEventListener("hashchange", syncViewFromHash);
