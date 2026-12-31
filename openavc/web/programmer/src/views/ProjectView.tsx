import { useState, useEffect, useCallback, useRef } from "react";
import {
  Save,
  Download,
  Upload,
  Plus,
  FilePlus,
  Trash2,
  Copy,
  FolderOpen,
  MoreHorizontal,
} from "lucide-react";
import { ViewContainer } from "../components/layout/ViewContainer";
import { ConfirmDialog } from "../components/shared/ConfirmDialog";
import { Dialog } from "../components/shared/Dialog";
import { AnchoredMenu } from "../components/shared/AnchoredMenu";
import { OpenEditNote, useAskFirst } from "../components/collections/WhileEditing";
import { AssetBrowser, type AssetFilter } from "../components/assets/AssetBrowser";
import { useProjectStore } from "../store/projectStore";
import { useNavigationStore } from "../store/navigationStore";
import { importParsedProject, type ImportedProject } from "./projectImport";
import * as api from "../api/restClient";
import type { LibraryProject, LoginsWaiting, ProjectConfig } from "../api/types";
import { parseApiError } from "../api/errors";
import { showError, showInfo, showLastingWarning, showSuccess } from "../store/toastStore";
import { projectHoldsSavedLogin, waitingSentence } from "./devices/deviceLogins";
import { ExportProjectDialog, ImportLoginsDialog } from "./projectLoginDialogs";
import { REMOTE_IMPORT_NOTE, pickImportFile, throughRemoteAccess } from "./remoteImportLimit";

/** After a project came in from somewhere else: name what waits for a login
 *  or a saved value on this system (devices, plugins, the Inter-System key,
 *  macros and controls), until somebody dismisses it. */
function announceNeedsLogin(waiting: LoginsWaiting): void {
  const sentence = waitingSentence(waiting);
  if (sentence) showLastingWarning(sentence);
}

/** A project file imported on its own: what became of the files beside the
 *  project it replaced. Files set aside stay on screen until somebody
 *  dismisses the message, so it is not missed. */
function announceImported(imported: ImportedProject): void {
  const sentence = ["Project imported.", imported.notice].filter(Boolean).join(" ");
  if (imported.previousFiles === "set_aside") showLastingWarning(sentence);
  else showSuccess(sentence);
}

/** What a project that came in could not bring with it (a driver it carried
 *  that was not installed, one its devices need that is not here), until
 *  somebody dismisses it: its devices wait until that is put right. */
function announceWarnings(warnings: string[] | undefined): void {
  if (warnings?.length) showLastingWarning(warnings.join(" "));
}

/** The id the server will file a project under.
 *
 *  Mirrors `sanitize_id` in core/project_library.py, so the Save to Library
 *  dialog recognises a collision while somebody types rather than after they
 *  press. The server stays the authority: its suffixing of Windows reserved
 *  device names is not mirrored, and such an id just falls back to the plain
 *  refusal. */
function libraryId(raw: string): string {
  return raw.trim()
    .replace(/[^a-zA-Z0-9_-]/g, "_")
    .replace(/_+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toLowerCase();
}

/** A backup named the way its row names it, on one line: the reason and the
 *  time, never the zip path. What is about to replace the running project has
 *  to be recognisable as the row the user just pressed. */
function backupLabel(b: api.BackupInfo): string {
  const when = b.timestamp ? new Date(b.timestamp).toLocaleString() : "Unknown";
  return `${b.reason}, ${when}`;
}

export function ProjectView() {
  const meta = useProjectStore((s) => s.project?.project);
  const openavcVersion = useProjectStore((s) => s.project?.openavc_version);
  const dirty = useProjectStore((s) => s.dirty);
  const saving = useProjectStore((s) => s.saving);
  const save = useProjectStore((s) => s.save);
  const updateProject = useProjectStore((s) => s.updateProject);
  const forceReloadProject = useProjectStore((s) => s.forceReload);
  const loadGeneration = useProjectStore((s) => s.loadGeneration);

  // Library state
  const [library, setLibrary] = useState<LibraryProject[]>([]);
  const [libraryLoading, setLibraryLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const remote = throughRemoteAccess();

  // Dialog states
  const [showSaveAs, setShowSaveAs] = useState(false);
  const [showBlank, setShowBlank] = useState(false);
  const [showOpen, setShowOpen] = useState<string | null>(null);
  const [showDuplicate, setShowDuplicate] = useState<string | null>(null);
  const [showDelete, setShowDelete] = useState<string | null>(null);
  const [openMenu, setOpenMenu] = useState<string | null>(null);

  // Backup state
  const [backups, setBackups] = useState<api.BackupInfo[]>([]);
  const [backupsLoading, setBackupsLoading] = useState(false);
  const [restoreConfirm, setRestoreConfirm] = useState<api.BackupInfo | null>(null);
  // The backup currently being restored, so its own row can say so. `busy`
  // cannot: it is shared with import, Save As and the rest of this view.
  const [restoring, setRestoring] = useState<string | null>(null);
  const [creatingBackup, setCreatingBackup] = useState(false);
  const backupsRef = useRef<HTMLDivElement>(null);

  // Assets section filter (image/audio/all)
  const [assetFilter, setAssetFilter] = useState<AssetFilter>("all");

  // Form states
  const [saveAsId, setSaveAsId] = useState("");
  const [saveAsName, setSaveAsName] = useState("");
  const [saveAsDesc, setSaveAsDesc] = useState("");
  const [blankName, setBlankName] = useState("New Room");
  const [blankId, setBlankId] = useState("");
  const [openName, setOpenName] = useState("");
  const [openId, setOpenId] = useState("");
  const [dupId, setDupId] = useState("");
  const [dupName, setDupName] = useState("");

  // Save As prefills the running project's id, so re-saving a room already in
  // the library is the ordinary case rather than a mistake to refuse.
  const saveAsClash = library.find((p) => p.id === libraryId(saveAsId));

  const refreshLibrary = useCallback(async () => {
    try {
      setLibraryLoading(true);
      setLibrary(await api.listLibrary());
    } catch {
      // Silently fail — library section just shows empty
    } finally {
      setLibraryLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshLibrary();
  }, [refreshLibrary]);

  const refreshBackups = useCallback(async () => {
    try {
      setBackupsLoading(true);
      setBackups(await api.listBackups());
    } catch {
      // Silently fail
    } finally {
      setBackupsLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshBackups();
  }, [refreshBackups, loadGeneration]);

  // Arriving from the Dashboard's recovery notice, which says "Review backups"
  // and means it: the section is below the library and the assets, so landing
  // at the top of this view is landing nowhere.
  useEffect(() => {
    const focus = useNavigationStore.getState().consumeFocus();
    if (focus?.type === "backups") {
      backupsRef.current?.scrollIntoView({ block: "start" });
    }
  }, []);

  // Close overflow menu on outside click
  useEffect(() => {
    if (!openMenu) return;
    const close = () => setOpenMenu(null);
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, [openMenu]);

  // --- Handlers ---

  // An export of a project with device logins saved on this system asks
  // whether to include them (sealed with a passphrase); one without exports
  // straight away.
  const [exportPrompt, setExportPrompt] = useState<
    ((loginsPassphrase: string | undefined) => Promise<void>) | null
  >(null);

  const handleExportCurrent = useCallback(async () => {
    const project = useProjectStore.getState().project;
    if (!project) return;
    if (useProjectStore.getState().dirty) {
      showError(
        "Save the project first. The export is built from the saved project, " +
          "so unsaved changes would be left out."
      );
      return;
    }
    if (projectHoldsSavedLogin(project)) {
      setExportPrompt(() => (passphrase: string | undefined) => api.exportCurrentProject(passphrase));
      return;
    }
    try {
      await api.exportCurrentProject();
    } catch (e) {
      showError(parseApiError(e));
    }
  }, []);

  // An import whose file holds sealed device logins asks for the passphrase
  // before the project opens; resolved once it is entered or skipped.
  const [loginsPrompt, setLoginsPrompt] = useState<{
    libraryId: string;
    sealedAt: string;
    done: () => void;
  } | null>(null);
  const askForImportedLogins = useCallback(
    (libraryId: string, sealed: { sealed_at: string } | undefined) =>
      sealed
        ? new Promise<void>((resolve) =>
            setLoginsPrompt({ libraryId, sealedAt: sealed.sealed_at, done: resolve }))
        : Promise.resolve(),
    [],
  );

  /** Bring in a .zip bundle: into the library, then open it as the room.
   *
   *  A bundle carries drivers, plugins, assets and custom controls, so it
   *  can't be adopted by parsing JSON into the store. Opening it through the
   *  library also keeps a copy of what was here — that path takes its own
   *  backup first. */
  const importBundle = useCallback(async (file: File) => {
    setBusy(true);
    showInfo("Importing project...");
    try {
      const result = await api.importToLibrary(file);
      await askForImportedLogins(result.project_id, result.sealed_logins);
      const entries = await api.listLibrary();
      setLibrary(entries);
      const entry = entries.find((l) => l.id === result.project_id);
      const opened = await api.openFromLibrary(
        result.project_id,
        entry?.name || result.project_id,
        result.project_id
      );
      await forceReloadProject();

      const msgs: string[] = [];
      if (result.installed_drivers?.length) {
        msgs.push(`Installed ${result.installed_drivers.length} driver(s): ${result.installed_drivers.join(", ")}`);
      }
      if (result.installed_plugins?.length) {
        msgs.push(`Installed ${result.installed_plugins.length} plugin(s): ${result.installed_plugins.join(", ")}`);
      }
      showSuccess(["Project imported.", ...msgs].join(" "));
      announceWarnings([...(result.warnings ?? []), ...(opened.warnings ?? [])]);
      announceNeedsLogin(opened);
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  }, [forceReloadProject, askForImportedLogins]);

  /** A file picked from Import: a bundle into the library and opened, a
   *  project file checked by the server and then adopted. */
  const importCurrentFile = async (file: File) => {
    if (file.name.toLowerCase().endsWith(".zip")) {
      await importBundle(file);
      return;
    }
    let parsed: ProjectConfig;
    try {
      parsed = JSON.parse(await file.text());
    } catch {
      showError("Invalid project file: the file isn't valid JSON.");
      return;
    }
    // Validate through the server before adopting into the store — see
    // importParsedProject. A wrong/corrupt file can't reach the live store.
    const imported = await importParsedProject(parsed, {
      getEtag: () => useProjectStore.getState().etag ?? undefined,
      saveProject: (project, etag) => api.saveProject(project, etag, "import"),
      forceReload: forceReloadProject,
      isConflict: (e) => e instanceof api.ConflictError,
      errorMessage: parseApiError,
      onError: showError,
    });
    if (imported) {
      announceImported(imported);
      announceNeedsLogin(imported.waiting);
    }
  };

  const importCurrent = useAskFirst("Import a project", () => pickImportFile(".avc,.json,.zip", remote, showError, importCurrentFile));

  const handleSaveAs = async () => {
    if (!saveAsId.trim() || !saveAsName.trim()) return;
    setBusy(true);
    try {
      const name = saveAsName.trim();
      const description = saveAsDesc.trim();
      if (saveAsClash) {
        await api.replaceInLibrary(saveAsClash.id, { name, description });
      } else {
        await api.saveToLibrary({ id: saveAsId.trim(), name, description });
      }
      setShowSaveAs(false);
      await refreshLibrary();
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  const handleBlank = async () => {
    if (!blankName.trim()) return;
    setBusy(true);
    try {
      await api.createBlankProject(blankName.trim(), blankId.trim() || undefined);
      setShowBlank(false);
      setBlankName("New Room");
      setBlankId("");
      await forceReloadProject();
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  const handleOpen = async () => {
    if (!showOpen || !openName.trim()) return;
    setBusy(true);
    try {
      const opened = await api.openFromLibrary(showOpen, openName.trim(), openId.trim() || undefined);
      setShowOpen(null);
      await forceReloadProject();
      announceWarnings(opened.warnings);
      announceNeedsLogin(opened);
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDuplicate = async () => {
    if (!showDuplicate || !dupId.trim() || !dupName.trim()) return;
    setBusy(true);
    try {
      await api.duplicateLibraryProject(showDuplicate, dupId.trim(), dupName.trim());
      setShowDuplicate(null);
      await refreshLibrary();
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!showDelete) return;
    setBusy(true);
    try {
      await api.deleteLibraryProject(showDelete);
      setShowDelete(null);
      await refreshLibrary();
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  const handleExportLib = async (id: string) => {
    if (library.find((l) => l.id === id)?.has_saved_logins) {
      setExportPrompt(() => (passphrase: string | undefined) => api.exportLibraryProject(id, passphrase));
      return;
    }
    try {
      await api.exportLibraryProject(id);
    } catch (e) {
      showError(parseApiError(e));
    }
  };

  /** A file picked from Import to Library, added to the library. */
  const importLibFile = async (file: File) => {
    setBusy(true);
    showInfo("Importing project...");
    try {
      const result = await api.importToLibrary(file);
      await askForImportedLogins(result.project_id, result.sealed_logins);
      await refreshLibrary();
      // Show driver installation/warning info
      const msgs: string[] = [];
      if (result.installed_drivers && result.installed_drivers.length > 0) {
        msgs.push(`Installed ${result.installed_drivers.length} bundled driver(s): ${result.installed_drivers.join(", ")}`);
      }
      if (result.installed_plugins && result.installed_plugins.length > 0) {
        msgs.push(`Installed ${result.installed_plugins.length} bundled plugin(s): ${result.installed_plugins.join(", ")}`);
      }
      if (msgs.length > 0) {
        showInfo("Project imported. " + msgs.join(" "));
      }
      if (result.warnings?.length) {
        announceWarnings([...result.warnings,
          "Devices using missing drivers will appear as orphaned. Install drivers from Community Drivers to activate them."]);
      }
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  const handleImportLib = () => pickImportFile(".avc,.zip", remote, showError, importLibFile);

  const handleRestore = async (backup: api.BackupInfo) => {
    setBusy(true);
    setRestoring(backup.filename);
    try {
      const restored = await api.restoreBackup(backup.filename);
      await forceReloadProject();
      showSuccess(`Restored from ${backupLabel(backup)}.`);
      announceNeedsLogin(restored);
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setRestoring(null);
      setBusy(false);
    }
  };

  const openSaveAs = () => {
    if (!meta) return;
    setSaveAsId(meta.id);
    setSaveAsName(meta.name);
    setSaveAsDesc(meta.description);
    setShowSaveAs(true);
  };

  const openOpenDialog = (lib: LibraryProject) => {
    setOpenName(lib.name);
    setOpenId("");
    setShowOpen(lib.id);
    setOpenMenu(null);
  };

  const openDuplicateDialog = (lib: LibraryProject) => {
    setDupId(lib.id + "_copy");
    setDupName(lib.name + " (Copy)");
    setShowDuplicate(lib.id);
    setOpenMenu(null);
  };

  // --- Styles ---

  const btnStyle: React.CSSProperties = {
    display: "flex",
    alignItems: "center",
    gap: "var(--space-xs)",
    padding: "var(--space-xs) var(--space-md)",
    borderRadius: "var(--border-radius)",
    background: "var(--bg-hover)",
    fontSize: "var(--font-size-sm)",
    cursor: "pointer",
  };

  const accentBtnStyle: React.CSSProperties = {
    ...btnStyle,
    background: dirty ? "var(--accent-bg)" : "var(--bg-hover)",
    color: dirty ? "var(--text-on-accent)" : "var(--text-muted)",
  };

  const labelStyle: React.CSSProperties = {
    display: "block",
    fontSize: "var(--font-size-sm)",
    color: "var(--text-secondary)",
    marginBottom: "var(--space-xs)",
    textTransform: "uppercase",
    letterSpacing: "0.5px",
  };

  const inputStyle: React.CSSProperties = { width: "100%", maxWidth: 480 };
  const fieldStyle: React.CSSProperties = { marginBottom: "var(--space-lg)" };
  const dialogInputStyle: React.CSSProperties = { width: "100%", marginBottom: "var(--space-md)" };

  if (!meta) {
    return (
      <ViewContainer title="Program">
        <p style={{ color: "var(--text-secondary)" }}>Loading project...</p>
      </ViewContainer>
    );
  }

  const deleteTarget = library.find((l) => l.id === showDelete);

  return (
    <ViewContainer
      title="Program"
      actions={
        <>
          <button onClick={() => setShowBlank(true)} style={btnStyle}>
            <FilePlus size={14} /> New
          </button>
          <button onClick={importCurrent.start} style={btnStyle}>
            <Upload size={14} /> Import
          </button>
          <button onClick={handleExportCurrent} style={btnStyle}>
            <Download size={14} /> Export
          </button>
          <button onClick={openSaveAs} style={btnStyle}>
            <Plus size={14} /> Save As
          </button>
          <button
            onClick={() => save()}
            disabled={!dirty || saving}
            style={{ ...accentBtnStyle, opacity: saving ? 0.6 : 1 }}
          >
            <Save size={14} /> {saving ? "Saving..." : "Save"}
          </button>
        </>
      }
    >
      {/* Current Project */}
      <div style={{ maxWidth: 600 }}>
        <div style={fieldStyle}>
          <label style={labelStyle}>Project Name</label>
          <input
            style={inputStyle}
            value={meta.name}
            onChange={(e) => updateProject({ name: e.target.value })}
          />
        </div>
        <div style={fieldStyle}>
          <label style={labelStyle}>Description</label>
          <textarea
            style={{ ...inputStyle, minHeight: 80, resize: "vertical" }}
            value={meta.description}
            onChange={(e) => updateProject({ description: e.target.value })}
          />
        </div>
        <div style={fieldStyle}>
          <label style={labelStyle}>Project ID</label>
          <input style={inputStyle} value={meta.id} readOnly />
        </div>
        <div style={fieldStyle}>
          <label style={labelStyle}>Project Format</label>
          <input style={inputStyle} value={"v" + openavcVersion} readOnly />
        </div>
        {meta.created && (
          <div style={fieldStyle}>
            <label style={labelStyle}>Created</label>
            <input style={inputStyle} value={new Date(meta.created).toLocaleString()} readOnly />
          </div>
        )}
        {meta.modified && (
          <div style={fieldStyle}>
            <label style={labelStyle}>Last Modified</label>
            <input style={inputStyle} value={new Date(meta.modified).toLocaleString()} readOnly />
          </div>
        )}

      </div>

      {/* Project Library */}
      <div style={{ marginTop: "var(--space-2xl)", maxWidth: 600 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            marginBottom: "var(--space-md)",
          }}
        >
          <h3
            style={{
              fontSize: "var(--font-size-base)",
              color: "var(--text-secondary)",
            }}
          >
            Project Library
          </h3>
          <button onClick={handleImportLib} style={btnStyle} disabled={busy}>
            <Upload size={14} /> Import to Library
          </button>
        </div>

        {remote && (
          <p
            style={{
              color: "var(--text-muted)",
              fontSize: "var(--font-size-sm)",
              margin: "0 0 var(--space-md)",
            }}
          >
            {REMOTE_IMPORT_NOTE}
          </p>
        )}

        <div
          style={{
            background: "var(--bg-surface)",
            borderRadius: "var(--border-radius)",
            border: "1px solid var(--border-color)",
            overflow: "hidden",
          }}
        >
          {libraryLoading ? (
            <div style={{ padding: "var(--space-xl)", color: "var(--text-muted)", textAlign: "center" }}>
              Loading...
            </div>
          ) : library.length === 0 ? (
            <div style={{ padding: "var(--space-xl)", color: "var(--text-muted)", textAlign: "center" }}>
              No saved projects yet. Use <strong>Save As</strong> to add the current project,
              or <strong>Import</strong> a .avc file.
            </div>
          ) : (
            library.map((lib, i) => (
              <div
                key={lib.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "var(--space-md) var(--space-lg)",
                  borderTop: i > 0 ? "1px solid var(--border-color)" : undefined,
                  cursor: "pointer",
                  transition: "background var(--transition-fast)",
                }}
                onMouseEnter={(e) => (e.currentTarget.style.background = "var(--bg-hover)")}
                onMouseLeave={(e) => (e.currentTarget.style.background = "")}
                onClick={() => openOpenDialog(lib)}
              >
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                    {lib.name}
                  </div>
                  <div style={{ fontSize: "var(--font-size-xs, 11px)", color: "var(--text-muted)", marginTop: 2 }}>
                    {lib.device_count} device{lib.device_count !== 1 ? "s" : ""} · {lib.page_count} page
                    {lib.page_count !== 1 ? "s" : ""} · {lib.macro_count} macro
                    {lib.macro_count !== 1 ? "s" : ""}
                    {lib.script_count > 0 && ` · ${lib.script_count} script${lib.script_count !== 1 ? "s" : ""}`}
                  </div>
                  {lib.required_drivers && lib.required_drivers.length > 0 && (
                    <div style={{ display: "flex", gap: 4, flexWrap: "wrap", marginTop: 4 }}>
                      {lib.required_drivers.map((d: string) => (
                        <span
                          key={d}
                          style={{
                            fontSize: 10,
                            padding: "1px 6px",
                            borderRadius: 3,
                            background: "var(--bg-hover)",
                            color: "var(--text-muted)",
                          }}
                        >
                          {d}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
                <RowMenu
                  open={openMenu === lib.id}
                  onToggle={() => setOpenMenu(openMenu === lib.id ? null : lib.id)}
                >
                  <MenuBtn icon={<FolderOpen size={14} />} label="Open" onClick={() => openOpenDialog(lib)} />
                  <MenuBtn icon={<Copy size={14} />} label="Duplicate" onClick={() => openDuplicateDialog(lib)} />
                  <MenuBtn icon={<Download size={14} />} label="Export" onClick={() => { handleExportLib(lib.id); setOpenMenu(null); }} />
                  <MenuBtn
                    icon={<Trash2 size={14} />}
                    label="Delete"
                    danger
                    onClick={() => { setShowDelete(lib.id); setOpenMenu(null); }}
                  />
                </RowMenu>
              </div>
            ))
          )}
        </div>

        <p
          style={{
            marginTop: "var(--space-md)",
            fontSize: "var(--font-size-sm)",
            color: "var(--text-muted)",
            lineHeight: 1.5,
          }}
        >
          Click a project to open it. Opening a project replaces the running one, and a backup of the running one is kept under Backups.
        </p>
      </div>

      {/* Assets */}
      <div style={{ marginTop: "var(--space-2xl)", maxWidth: 600 }}>
        <h3
          style={{
            fontSize: "var(--font-size-base)",
            color: "var(--text-secondary)",
            margin: "0 0 var(--space-md)",
          }}
        >
          Assets
        </h3>
        <div
          style={{
            background: "var(--bg-surface)",
            borderRadius: "var(--border-radius)",
            border: "1px solid var(--border-color)",
            overflow: "hidden",
            display: "flex",
            flexDirection: "column",
            height: 480,
            paddingTop: 12,
          }}
        >
          <AssetBrowser
            filter={assetFilter}
            selectMode="manage"
            showFilterChips
            onFilterChange={setAssetFilter}
          />
        </div>
        <p
          style={{
            marginTop: "var(--space-md)",
            fontSize: "var(--font-size-sm)",
            color: "var(--text-muted)",
            lineHeight: 1.5,
          }}
        >
          Images and audio used by panels, macros, and plugins. Drop files to upload, or click an audio file's player to preview it.
        </p>
      </div>

      {/* Backups */}
      <div ref={backupsRef} style={{ marginTop: "var(--space-2xl)", maxWidth: 600 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "var(--space-md)" }}>
          <h3 style={{ fontSize: "var(--font-size-base)", color: "var(--text-secondary)", margin: 0 }}>
            Backups
          </h3>
          <button
            onClick={async () => {
              setCreatingBackup(true);
              try {
                await api.createBackup();
                showSuccess("Backup created.");
                await refreshBackups();
              } catch (e) {
                showError(parseApiError(e));
              } finally {
                setCreatingBackup(false);
              }
            }}
            disabled={busy || creatingBackup}
            style={{
              padding: "var(--space-xs) var(--space-md)",
              borderRadius: "var(--border-radius)",
              background: "var(--accent-bg)",
              color: "var(--accent-text)",
              fontSize: "var(--font-size-sm)",
              cursor: "pointer",
              opacity: creatingBackup ? 0.6 : 1,
            }}
          >
            {creatingBackup ? "Creating..." : "Create Backup"}
          </button>
        </div>
        <div style={{
          background: "var(--bg-surface)",
          borderRadius: "var(--border-radius)",
          border: "1px solid var(--border-color)",
          overflow: "hidden",
        }}>
          {backupsLoading ? (
            <div style={{ padding: "var(--space-lg)", color: "var(--text-muted)", textAlign: "center" }}>
              Loading...
            </div>
          ) : backups.length === 0 ? (
            <div style={{ padding: "var(--space-lg)", color: "var(--text-muted)", textAlign: "center" }}>
              No backups yet. Backups are created automatically before important operations, or click Create Backup.
            </div>
          ) : (
            backups.map((b, i) => (
              <div
                key={b.filename}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "var(--space-sm) var(--space-lg)",
                  borderTop: i > 0 ? "1px solid var(--border-color)" : undefined,
                }}
              >
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ fontSize: "var(--font-size-sm)", fontWeight: 500 }}>
                    {b.reason}
                  </div>
                  <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                    {b.timestamp ? new Date(b.timestamp).toLocaleString() : "Unknown"} · {Math.round(b.size / 1024)} KB{b.format === "legacy" ? " · Legacy" : ""}
                  </div>
                </div>
                <button
                  onClick={() => setRestoreConfirm(b)}
                  disabled={busy}
                  style={{
                    padding: "var(--space-xs) var(--space-md)",
                    borderRadius: "var(--border-radius)",
                    background: "var(--bg-hover)",
                    fontSize: "var(--font-size-sm)",
                    cursor: busy ? "default" : "pointer",
                    opacity: busy ? 0.6 : 1,
                  }}
                >
                  {restoring === b.filename ? "Restoring..." : "Restore"}
                </button>
              </div>
            ))
          )}
        </div>
        <p style={{
          marginTop: "var(--space-md)",
          fontSize: "var(--font-size-sm)",
          color: "var(--text-muted)",
          lineHeight: 1.5,
        }}>
          Backups are created automatically before project replacement, AI changes, and cloud updates. Backups made with Create Backup, or taken before another project replaced the running one, are kept apart from the automatic ones. Restoring replaces the current project and reloads.
        </p>
      </div>

      {/* --- Dialogs --- */}

      {importCurrent.asking}

      {showSaveAs && (
        <Dialog title="Save to Library" onClose={() => setShowSaveAs(false)}>
          <OpenEditNote />
          <label style={labelStyle}>Project ID</label>
          <input style={dialogInputStyle} value={saveAsId} onChange={(e) => setSaveAsId(e.target.value)} placeholder="e.g. my_boardroom" />
          {saveAsClash && (
            <div style={{
              marginTop: "calc(var(--space-md) * -0.5)",
              marginBottom: "var(--space-md)",
              fontSize: 11,
              color: "var(--text-muted)",
              lineHeight: 1.4,
            }}>
              Replaces &ldquo;{saveAsClash.name}&rdquo; in the library
              {saveAsClash.modified
                ? `, last saved ${new Date(saveAsClash.modified).toLocaleString()}`
                : ""}.
            </div>
          )}
          <label style={labelStyle}>Name</label>
          <input style={dialogInputStyle} value={saveAsName} onChange={(e) => setSaveAsName(e.target.value)} placeholder="e.g. Board Room Setup" />
          <label style={labelStyle}>Description</label>
          <textarea style={{ ...dialogInputStyle, minHeight: 60, resize: "vertical" }} value={saveAsDesc} onChange={(e) => setSaveAsDesc(e.target.value)} placeholder="Optional" />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "var(--space-sm)" }}>
            <button onClick={() => setShowSaveAs(false)} style={btnStyle}>Cancel</button>
            <button onClick={handleSaveAs} style={{ ...btnStyle, background: "var(--accent-bg)", color: "var(--text-on-accent)" }} disabled={busy || !saveAsId.trim() || !saveAsName.trim()}>
              {busy
                ? (saveAsClash ? "Replacing..." : "Saving...")
                : (saveAsClash ? "Replace" : "Save")}
            </button>
          </div>
        </Dialog>
      )}

      {exportPrompt && (
        <ExportProjectDialog onClose={() => setExportPrompt(null)} exportProject={exportPrompt} />
      )}

      {loginsPrompt && (
        <ImportLoginsDialog
          libraryId={loginsPrompt.libraryId}
          sealedAt={loginsPrompt.sealedAt}
          onDone={() => {
            loginsPrompt.done();
            setLoginsPrompt(null);
          }}
        />
      )}

      {showBlank && (
        <Dialog title="New Blank Project" onClose={() => setShowBlank(false)}>
          <p style={{ color: "var(--text-secondary)", marginBottom: "var(--space-lg)", fontSize: "var(--font-size-sm)" }}>
            This replaces the running project with an empty one. A backup of the running project is kept under Backups.
          </p>
          <OpenEditNote replaced />
          <label style={labelStyle}>Project Name</label>
          <input style={dialogInputStyle} value={blankName} onChange={(e) => setBlankName(e.target.value)} placeholder="e.g. New Room" />
          <label style={labelStyle}>Project ID (optional)</label>
          <input style={dialogInputStyle} value={blankId} onChange={(e) => setBlankId(e.target.value)} placeholder="Auto-generated from name" />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "var(--space-sm)" }}>
            <button onClick={() => setShowBlank(false)} style={btnStyle}>Cancel</button>
            <button onClick={handleBlank} style={{ ...btnStyle, background: "var(--accent-bg)", color: "var(--text-on-accent)" }} disabled={busy || !blankName.trim()}>
              {busy ? "Creating..." : "Create"}
            </button>
          </div>
        </Dialog>
      )}

      {showOpen && (
        <Dialog title="Open Project" onClose={() => setShowOpen(null)}>
          <p style={{ color: "var(--text-secondary)", marginBottom: "var(--space-lg)", fontSize: "var(--font-size-sm)" }}>
            This replaces the running project. A backup of the running project is kept under Backups.
          </p>
          <OpenEditNote replaced />
          <label style={labelStyle}>Project Name</label>
          <input style={dialogInputStyle} value={openName} onChange={(e) => setOpenName(e.target.value)} />
          <label style={labelStyle}>Project ID (optional)</label>
          <input style={dialogInputStyle} value={openId} onChange={(e) => setOpenId(e.target.value)} placeholder="Auto-generated from name" />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "var(--space-sm)" }}>
            <button onClick={() => setShowOpen(null)} style={btnStyle}>Cancel</button>
            <button onClick={handleOpen} style={{ ...btnStyle, background: "var(--accent-bg)", color: "var(--text-on-accent)" }} disabled={busy || !openName.trim()}>
              {busy ? "Opening..." : "Open"}
            </button>
          </div>
        </Dialog>
      )}

      {showDuplicate && (
        <Dialog title="Duplicate Project" onClose={() => setShowDuplicate(null)}>
          <label style={labelStyle}>New Project ID</label>
          <input style={dialogInputStyle} value={dupId} onChange={(e) => setDupId(e.target.value)} />
          <label style={labelStyle}>New Name</label>
          <input style={dialogInputStyle} value={dupName} onChange={(e) => setDupName(e.target.value)} />
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "var(--space-sm)" }}>
            <button onClick={() => setShowDuplicate(null)} style={btnStyle}>Cancel</button>
            <button onClick={handleDuplicate} style={{ ...btnStyle, background: "var(--accent-bg)", color: "var(--text-on-accent)" }} disabled={busy || !dupId.trim() || !dupName.trim()}>
              {busy ? "Duplicating..." : "Duplicate"}
            </button>
          </div>
        </Dialog>
      )}

      {showDelete && deleteTarget && (
        <ConfirmDialog
          title={`Delete "${deleteTarget.name}"?`}
          message="This permanently removes this project from the library. This cannot be undone."
          confirmLabel="Delete"
          onConfirm={handleDelete}
          onCancel={() => setShowDelete(null)}
        />
      )}
      {restoreConfirm && (
        <ConfirmDialog
          title="Restore Backup"
          message={<>
            <div>{`Restore from "${backupLabel(restoreConfirm)}"? This will replace the current project.`}</div>
            <OpenEditNote replaced />
          </>}
          confirmLabel="Restore"
          onConfirm={() => { const b = restoreConfirm; setRestoreConfirm(null); handleRestore(b); }}
          onCancel={() => setRestoreConfirm(null)}
        />
      )}
    </ViewContainer>
  );
}

// --- Overflow menu button ---

/**
 * The three-dot trigger on a library row, and its menu.
 *
 * The menu goes through AnchoredMenu rather than being positioned inside this
 * row: the library card sets `overflow: hidden`, which clipped the menu on the
 * bottom rows and left only Open reachable there.
 */
function RowMenu({
  open,
  onToggle,
  children,
}: {
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  const btnRef = useRef<HTMLButtonElement | null>(null);
  return (
    <div style={{ flexShrink: 0 }}>
      <button
        ref={btnRef}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          onToggle();
        }}
        style={{
          padding: "var(--space-xs)",
          borderRadius: "var(--border-radius)",
          background: "transparent",
          cursor: "pointer",
          display: "flex",
        }}
      >
        <MoreHorizontal size={16} />
      </button>
      {open && (
        <AnchoredMenu anchorRef={btnRef} onClose={onToggle}>
          {children}
        </AnchoredMenu>
      )}
    </div>
  );
}


function MenuBtn({
  icon,
  label,
  danger,
  onClick,
}: {
  icon: React.ReactNode;
  label: string;
  danger?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-sm)",
        width: "100%",
        padding: "var(--space-sm) var(--space-md)",
        background: "transparent",
        color: danger ? "var(--color-error)" : "var(--text-primary)",
        fontSize: "var(--font-size-sm)",
        cursor: "pointer",
        textAlign: "left",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.background = "var(--bg-hover)")}
      onMouseLeave={(e) => (e.currentTarget.style.background = "transparent")}
    >
      {icon} {label}
    </button>
  );
}
