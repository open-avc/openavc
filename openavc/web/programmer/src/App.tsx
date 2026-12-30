import { useState, useEffect, useCallback, lazy, Suspense } from "react";
import { Sidebar } from "./components/layout/Sidebar";
import { ErrorBoundary } from "./components/shared/ErrorBoundary";
import { ViewErrorBoundary } from "./components/shared/ViewErrorBoundary";
import ToastContainer from "./components/shared/ToastContainer";
import { ShortcutsPanel } from "./components/shared/ShortcutsPanel";
import { MissingDriversWatcher } from "./components/shared/MissingDriversWatcher";
import { RestoredLoginsWatcher } from "./components/shared/RestoredLoginsWatcher";
import { CollectionDialogs } from "./components/collections/CollectionDialogs";
import { PanelRequestBanner } from "./components/shared/PanelRequestBanner";
import { PanelAccessNotice } from "./components/shared/PanelAccessNotice";
import { AddressNotice } from "./components/shared/AddressNotice";
import { ListenNotice } from "./components/shared/ListenNotice";
import { SimulationBar } from "./components/shared/SimulationBar";
import { ProjectLoadFailedBanner } from "./components/shared/ProjectLoadFailedBanner";
import { SaveFailedBanner } from "./components/shared/SaveFailedBanner";
import { ConflictBanner } from "./components/shared/ConflictBanner";
import { ProjectDraftOffer } from "./components/shared/ProjectDraftOffer";
import { LeaveUnsavedDialog } from "./components/shared/LeaveUnsavedDialog";
import { DeviceAuditHost } from "./views/devices/audit/DeviceAuditHost";
import { Login } from "./components/Login";
import { reopenSetupRun } from "./views/devices/openSetupRun";
import { Setup } from "./components/Setup";
import { RemoteSessionEnded } from "./components/RemoteSessionEnded";
import { StatusScreen } from "./components/StatusScreen";
import { DashboardView } from "./views/DashboardView";
import { useProjectStore } from "./store/projectStore";
import { useDriverBuilderStore } from "./store/driverBuilderStore";
import { useNavigationStore } from "./store/navigationStore";
import { startProjectDraft } from "./store/projectDraft";
import { useWebSocket } from "./hooks/useWebSocket";
import { useSignInScreen } from "./hooks/useSignInScreen";
import { showInfo } from "./store/toastStore";

// Lazy-load views that aren't shown on initial page load
const ProjectView = lazy(() => import("./views/ProjectView").then((m) => ({ default: m.ProjectView })));
const DeviceView = lazy(() => import("./views/DeviceView").then((m) => ({ default: m.DeviceView })));
const LogView = lazy(() => import("./views/LogView").then((m) => ({ default: m.LogView })));
const UIBuilderView = lazy(() => import("./views/UIBuilderView").then((m) => ({ default: m.UIBuilderView })));
const MacroView = lazy(() => import("./views/MacroView").then((m) => ({ default: m.MacroView })));
const ScriptView = lazy(() => import("./views/ScriptView").then((m) => ({ default: m.ScriptView })));
const VariablesView = lazy(() => import("./views/VariablesView").then((m) => ({ default: m.VariablesView })));
const ISCView = lazy(() => import("./views/ISCView").then((m) => ({ default: m.ISCView })));
const CloudSettingsView = lazy(() => import("./views/CloudSettingsView").then((m) => ({ default: m.CloudSettingsView })));
const AIChatView = lazy(() => import("./views/AIChatView").then((m) => ({ default: m.AIChatView })));
const PluginsView = lazy(() => import("./views/PluginsView").then((m) => ({ default: m.PluginsView })));
const PluginExtensionView = lazy(() => import("./views/PluginExtensionView").then((m) => ({ default: m.PluginExtensionView })));
const UpdatesView = lazy(() => import("./views/UpdatesView").then((m) => ({ default: m.UpdatesView })));
const SystemSettingsView = lazy(() => import("./views/SystemSettingsView").then((m) => ({ default: m.SystemSettingsView })));

function App() {
  const { authState, signInReason, unsavedWork, notItsName, openApp, openSetupIfNoPassword } =
    useSignInScreen();

  if (authState === "remote_ended") {
    return <RemoteSessionEnded unsavedWork={unsavedWork} />;
  }
  if (authState === "not_its_name") {
    return <StatusScreen>{notItsName}</StatusScreen>;
  }
  if (authState === "checking") {
    return <div style={{ height: "100vh" }} />;
  }
  if (authState === "setup") {
    return <Setup onComplete={openApp} />;
  }
  if (authState === "needed") {
    return (
      <Login
        expired={signInReason === "ended"}
        nowRequired={signInReason === "now_required"}
        unsavedWork={unsavedWork}
        onRefused={openSetupIfNoPassword}
        onSuccess={openApp}
      />
    );
  }
  return <AuthedApp />;
}

function AuthedApp() {
  const activeView = useNavigationStore((s) => s.activeView);
  const navigateTo = useNavigationStore((s) => s.navigateTo);
  const loadProject = useProjectStore((s) => s.load);
  const [showShortcuts, setShowShortcuts] = useState(false);

  // Keep an unsaved edit across a reload, and offer back the one an earlier
  // page kept, from before the first load lands.
  useEffect(() => startProjectDraft(), []);

  // Connect WebSocket and load project on mount
  useWebSocket();
  useEffect(() => {
    loadProject();
  }, [loadProject]);

  // A setup wizard this tab had open when a restart signed it out (or the
  // page reloaded): open its device again, where the wizard says how it ended.
  useEffect(() => reopenSetupRun(), []);

  // Warn before closing tab with unsaved changes. The driver-builder draft is
  // a module-global store that only persists to disk on Save, and it stays
  // dirty even after navigating away from the Driver Builder view, so guard it
  // globally here alongside the project (matches the project/script/UI guards).
  useEffect(() => {
    const handler = (e: BeforeUnloadEvent) => {
      const unsaved = useProjectStore.getState().dirty || useDriverBuilderStore.getState().dirty
        || useNavigationStore.getState().unsaved !== null;
      if (unsaved) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, []);

  // Ctrl+/ toggles shortcuts panel (15.7)
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "/") {
        e.preventDefault();
        setShowShortcuts((v) => !v);
      }
      // Escape belongs to the panel itself (Modal), so it can't also close a
      // dialog the user opened on top of it.
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  // Global undo/redo keyboard shortcuts (skip when in UI Builder, which has its own)
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      if (e.key !== "z" && e.key !== "Z") return;
      // Don't intercept in UI Builder
      if (useNavigationStore.getState().activeView === "ui-builder") return;
      // Don't intercept in text inputs
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

      e.preventDefault();
      const store = useProjectStore.getState();
      if (e.shiftKey) {
        store.redo();
      } else {
        store.undo();
      }
      // Show toast with description
      const desc = useProjectStore.getState().lastUndoDescription;
      if (desc) showInfo(desc);
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const handleViewChange = useCallback(
    (view: typeof activeView) => {
      // A Builder edit waiting on its timer goes now rather than after the
      // Builder closes. Nothing is lost by leaving, so nothing is asked: a
      // save that fails says so on every view (the Save failed line).
      const current = useNavigationStore.getState().activeView;
      if (current === "ui-builder" && view !== "ui-builder") useProjectStore.getState().flushSave();
      navigateTo(view);
    },
    [navigateTo],
  );

  const renderView = () => {
    let view: React.ReactNode;
    let viewName: string;

    switch (activeView) {
      case "dashboard":
        view = <DashboardView />; viewName = "Dashboard"; break;
      case "project":
        view = <ProjectView />; viewName = "Project"; break;
      case "devices":
        view = <DeviceView />; viewName = "Devices"; break;
      case "variables":
        view = <VariablesView />; viewName = "State"; break;
      case "log":
        view = <LogView />; viewName = "Log"; break;
      case "ui-builder":
        view = <UIBuilderView />; viewName = "UI Builder"; break;
      case "macros":
        view = <MacroView />; viewName = "Macros"; break;
      case "scripts":
        view = <ScriptView />; viewName = "Scripts"; break;
      case "plugins":
        view = <PluginsView />; viewName = "Plugins"; break;
      case "isc":
        view = <ISCView />; viewName = "ISC"; break;
      case "ai":
        view = <AIChatView />; viewName = "AI Chat"; break;
      case "cloud":
        view = <CloudSettingsView />; viewName = "Cloud"; break;
      case "settings":
        view = <SystemSettingsView />; viewName = "Settings"; break;
      case "updates":
        view = <UpdatesView />; viewName = "Updates"; break;
      default:
        if (activeView.startsWith("plugin-view:")) {
          const key = activeView.slice("plugin-view:".length);
          view = <PluginExtensionView viewKey={key} />;
          viewName = `Plugin: ${key}`;
          break;
        }
        return null;
    }

    return (
      <ViewErrorBoundary viewName={viewName} key={activeView}>
        {view}
      </ViewErrorBoundary>
    );
  };


  return (
    <div style={{ display: "flex", height: "100vh" }}>
      <Sidebar activeView={activeView} onViewChange={handleViewChange} />
      <div style={{ flex: 1, overflow: "hidden", display: "flex", flexDirection: "column" }}>
        {/* Simulated devices, or simulation left on but not running, on every view */}
        <SimulationBar />
        {/* A save refused because the project changed on the server, on every view */}
        <ConflictBanner />
        {/* The project could not be loaded, or the last save failed, on every view */}
        <ProjectLoadFailedBanner />
        <SaveFailedBanner />
        {/* A panel waiting for approval, on every view */}
        <PanelRequestBanner />
        {/* Once, on a system updated with its panels connected: it is still open */}
        <PanelAccessNotice />
        {/* Every load confirms a change of who can connect; "Kept" or "Went back" once */}
        <ListenNotice />
        {/* Every connect confirms a change of this device's address, the same way */}
        <AddressNotice />
        <main style={{ flex: 1, overflow: "hidden" }}>
          <ErrorBoundary>
            <Suspense fallback={null}>{renderView()}</Suspense>
          </ErrorBoundary>
        </main>
      </div>
      <ToastContainer />
      {showShortcuts && <ShortcutsPanel onClose={() => setShowShortcuts(false)} />}
      <MissingDriversWatcher />
      <RestoredLoginsWatcher />
      <CollectionDialogs />
      <DeviceAuditHost />
      <ProjectDraftOffer />
      <LeaveUnsavedDialog />
    </div>
  );
}

export default App;
