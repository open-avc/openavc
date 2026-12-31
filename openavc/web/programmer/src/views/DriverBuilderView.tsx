import { useEffect, useState, useRef, useCallback } from "react";
import { useDriverBuilderStore } from "../store/driverBuilderStore";
import { importedDriverCopy, parseDriverDefinition } from "../store/driverBuilderStore.helpers";
import type { DriverDefinition } from "../api/types";
import { useProjectStore } from "../store/projectStore";
import { DriverList } from "../components/driver-builder/DriverList";
import { DriverEditor } from "../components/driver-builder/DriverEditor";
import { CommunityBrowser } from "../components/driver-builder/CommunityBrowser";
import { InstalledDriversView } from "../components/driver-builder/InstalledDriversView";
import { useDriverExport } from "../components/collections/useDriverExport";
import { ConfirmDialog } from "../components/shared/ConfirmDialog";
import { ChangedElsewhereDialog } from "../components/shared/ChangedElsewhereDialog";
import { devicesOnDriver } from "../components/shared/driverInUse";
import { useBuilderDelete } from "../components/driver-builder/useBuilderDelete";
import { Modal } from "../components/shared/Modal";
import { ClipboardCheck } from "lucide-react";
import { useAuditStore } from "../store/auditStore";
import { parseApiError } from "../api/errors";

type ViewTab = "installed" | "create" | "browse-community";

/** Standalone view — kept for backward compatibility if route is hit directly. */
export function DriverBuilderView() {
  return <DriverPanel />;
}

/** Embeddable driver management panel — used inside DeviceView sub-tabs. */
export function DriverPanel() {
  const [viewTab, setViewTab] = useState<ViewTab>("installed");
  const {
    definitions,
    selectedId,
    draft,
    dirty,
    saving,
    loading,
    error,
    saveRefusal,
    commentLines,
    addedConnectionFields,
    loadDefinitions,
    selectDriver,
    setInstalledDriverId,
    newDriver,
    updateDraft,
    save,
    importDriver,
    importZip,
    exportDriver,
    duplicateDriver,
  } = useDriverBuilderStore();

  const builderDelete = useBuilderDelete();
  const [showImportDialog, setShowImportDialog] = useState(false);
  const [pendingImport, setPendingImport] = useState<DriverDefinition | null>(null);
  const [pendingZip, setPendingZip] = useState<File | null>(null);
  const devices = useProjectStore((state) => state.project?.devices);
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    loadDefinitions();
  }, [loadDefinitions]);

  const handleImportClick = () => {
    useDriverBuilderStore.setState({ error: null });
    setShowImportDialog(true);
  };

  const handleDefinition = useCallback(async (definition: DriverDefinition) => {
    const existing = useDriverBuilderStore.getState().definitions.find((item) => item.id === definition.id);
    if (existing) {
      setPendingImport(definition);
    } else {
      await importDriver(definition);
    }
    setShowImportDialog(false);
  }, [importDriver]);

  const finishImport = async (asCopy: boolean) => {
    if (!pendingImport) return;
    const definition = asCopy
      ? importedDriverCopy(pendingImport, useDriverBuilderStore.getState().definitions)
      : pendingImport;
    setPendingImport(null);
    await importDriver(definition, !asCopy);
  };
  const importTarget = pendingImport && definitions.find((item) => item.id === pendingImport.id);
  const importReadOnly = importTarget?.source === "builtin";
  const affectedDevices = pendingImport ? devicesOnDriver(devices, pendingImport.id) : [];

  const handleImportFile = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;
      if (file.name.toLowerCase().endsWith(".zip")) {
        setPendingZip(file);
        setShowImportDialog(false);
        e.target.value = "";
        return;
      }
      try {
        const text = await file.text();
        const definition = await parseDriverDefinition(text);
        await handleDefinition(definition);
      } catch (err) {
        useDriverBuilderStore.setState({
          error: `Failed to import: ${parseApiError(err)}`,
        });
      }
      // Reset the input so the same file can be re-selected
      if (fileInputRef.current) fileInputRef.current.value = "";
    },
    [handleDefinition]
  );

  const exporting = useDriverExport();
  const handleExport = (id: string) => void exporting.start({ id, save: (withCollections) => exportDriver(id, withCollections) });

  const isNew = selectedId === null && dirty;
  const showEditor = selectedId !== null || isNew;
  const selectedDef = selectedId
    ? definitions.find((d) => d.id === selectedId) ?? null
    : null;
  const readOnly = selectedDef?.source === "builtin";

  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        height: "100%",
        overflow: "hidden",
      }}
    >
      <div
        style={{
          padding: "var(--space-sm) 0",
          display: "flex",
          alignItems: "center",
          gap: "var(--space-sm)",
          flexShrink: 0,
        }}
      >
        <ViewTabButton
          label="Installed"
          active={viewTab === "installed"}
          onClick={() => setViewTab("installed")}
        />
        <ViewTabButton
          label="Create"
          active={viewTab === "create"}
          onClick={() => setViewTab("create")}
        />
        <ViewTabButton
          label="Browse Community"
          active={viewTab === "browse-community"}
          onClick={() => setViewTab("browse-community")}
        />
        {loading && viewTab === "create" && (
          <span
            style={{
              fontSize: "var(--font-size-sm)",
              color: "var(--text-muted)",
            }}
          >
            Loading...
          </span>
        )}
        <button
          type="button"
          onClick={() => useAuditStore.getState().openWizard()}
          title="Check a device on the network and write a report about it"
          style={{
            marginLeft: "auto",
            display: "inline-flex",
            alignItems: "center",
            gap: "var(--space-xs)",
            padding: "var(--space-xs) var(--space-md)",
            borderRadius: "var(--border-radius)",
            border: "1px solid var(--border-color)",
            background: "var(--bg-hover)",
            color: "var(--text-primary)",
            fontSize: "var(--font-size-sm)",
            cursor: "pointer",
          }}
        >
          <ClipboardCheck size={14} /> Audit a Device
        </button>
      </div>

      {viewTab === "installed" ? (
        <InstalledDriversView
          onOpenInBuilder={(id) => {
            selectDriver(id);
            setViewTab("create");
          }}
          onCustomizeCopy={async (id) => {
            await duplicateDriver(id);
            setViewTab("create");
          }}
          onBrowseCommunity={() => setViewTab("browse-community")}
        />
      ) : viewTab === "create" ? (
        <div style={{ display: "flex", flex: 1, minHeight: 0 }}>
          <DriverList
            definitions={definitions}
            selectedId={selectedId}
            onSelect={selectDriver}
            onNew={newDriver}
            onImport={handleImportClick}
            onExport={handleExport}
            onDuplicate={duplicateDriver}
            onDelete={builderDelete.request}
            onViewAsInstalled={(id) => {
              setInstalledDriverId(id);
              setViewTab("installed");
            }}
            unsavedDraftName={
              isNew
                ? draft.name?.trim() || draft.id?.trim() || "New driver"
                : null
            }
          />

          <div style={{ flex: 1, overflow: "hidden" }}>
            {showEditor ? (
              <DriverEditor
                draft={draft}
                dirty={dirty}
                saving={saving}
                error={error}
                saveRefusal={saveRefusal}
                isNew={isNew}
                readOnly={readOnly}
                originalId={selectedId}
                commentLines={commentLines}
                addedConnectionFields={addedConnectionFields}
                onUpdate={updateDraft}
                onSave={save}
                onExport={() => selectedId && handleExport(selectedId)}
                onDuplicate={() => selectedId && duplicateDriver(selectedId)}
              />
            ) : (
              <EmptyState />
            )}
          </div>
        </div>
      ) : (
        <div style={{ flex: 1, minHeight: 0, overflow: "hidden" }}>
          <CommunityBrowser />
        </div>
      )}

      {/* Hidden file input for import */}
      <input
        ref={fileInputRef}
        type="file"
        accept=".avcdriver,.json,.yaml,.yml,.zip"
        style={{ display: "none" }}
        onChange={handleImportFile}
      />

      {showImportDialog && (
        <ImportDialog
          onFile={() => fileInputRef.current?.click()}
          onPaste={async (text) => {
            try {
              const definition = await parseDriverDefinition(text);
              await handleDefinition(definition);
            } catch (err) {
              useDriverBuilderStore.setState({
                error: `Failed to import: ${parseApiError(err)}`,
              });
            }
          }}
          onClose={() => setShowImportDialog(false)}
          error={error}
        />
      )}

      {pendingImport && (
        <ConfirmDialog
          title={importReadOnly ? "Import a Driver Copy" : "Update Existing Driver"}
          message={
            <>
              <p>
                {importReadOnly
                  ? `“${importTarget?.name}” is a built-in driver. Import this file as a separate editable copy?`
                  : `Replace the saved definition of “${importTarget?.name ?? pendingImport.name}” (${pendingImport.id}) with this file?`}
              </p>
              {!importReadOnly && <p style={{ marginTop: "var(--space-md)" }}>
                {affectedDevices.length > 0
                  ? `The ${affectedDevices.length === 1 ? "device" : "devices"} using it in this project will reconnect: ${affectedDevices.map((device) => device.name).join(", ")}. Their IDs and connection settings stay the same.`
                  : "No devices in this project use this driver."}
              </p>}
            </>
          }
          confirmLabel={importReadOnly ? "Import a Copy" : "Update Driver"}
          extraActionLabel={importReadOnly ? undefined : "Import a Copy"}
          onExtraAction={importReadOnly ? undefined : () => { void finishImport(true); }}
          onConfirm={() => { void finishImport(importReadOnly); }}
          onCancel={() => setPendingImport(null)}
        />
      )}

      {pendingZip && (
        <ConfirmDialog
          title={`Import ${pendingZip.name}?`}
          message="The driver in it is installed with everything in the file. If you have that driver already, it is replaced and the devices using it reconnect. Collections you changed in it stay as they are."
          confirmLabel="Import"
          onConfirm={() => { setPendingZip(null); void importZip(pendingZip); }}
          onCancel={() => setPendingZip(null)}
        />
      )}

      {builderDelete.dialogs}
      {exporting.asking}

      <BuilderChangedElsewhere />
    </div>
  );
}

/** The choice a Builder save refused as made from an older copy offers. */
function BuilderChangedElsewhere() {
  const changedElsewhere = useDriverBuilderStore((s) => s.changedElsewhere);
  const reloadTheirs = useDriverBuilderStore((s) => s.reloadTheirs);
  const saveMineOverIt = useDriverBuilderStore((s) => s.saveMineOverIt);
  const keepEditing = useDriverBuilderStore((s) => s.keepEditing);
  if (!changedElsewhere) return null;
  return (
    <ChangedElsewhereDialog
      message={changedElsewhere.message}
      onReloadTheirs={() => { void reloadTheirs(); }}
      onSaveMine={() => { void saveMineOverIt(); }}
      onKeepEditing={keepEditing}
    />
  );
}

// --- View Tab Button ---

function ViewTabButton({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      style={{
        padding: "var(--space-xs) var(--space-md)",
        borderRadius: "var(--border-radius)",
        background: active ? "var(--accent-bg)" : "var(--bg-hover)",
        color: active ? "#fff" : "var(--text-primary)",
        fontSize: "var(--font-size-sm)",
        fontWeight: active ? 600 : 400,
        border: "none",
        cursor: "pointer",
      }}
    >
      {label}
    </button>
  );
}

// --- Import Dialog ---

function ImportDialog({
  onFile,
  onPaste,
  onClose,
  error,
}: {
  onFile: () => void;
  onPaste: (text: string) => void;
  onClose: () => void;
  error: string | null;
}) {
  const [pasteText, setPasteText] = useState("");
  const yamlPlaceholder = `id: my_driver
name: My Driver
manufacturer: Acme
category: switcher
version: 1.0.0
transport: tcp
delimiter: "\\r\\n"
default_config:
  port: 23
  poll_interval: 10
commands:
  power_on:
    label: Power On
    send: "PWR ON\\r"
  ...`;

  return (
    <Modal
      onClose={onClose}
      label="Import Driver Definition"
      panelStyle={{
        padding: "var(--space-xl)",
        width: 520,
        maxHeight: "80vh",
        overflow: "auto",
      }}
    >
        <h3
          style={{
            fontSize: "var(--font-size-lg)",
            marginBottom: "var(--space-lg)",
          }}
        >
          Import Driver Definition
        </h3>

        <p
          style={{
            fontSize: "var(--font-size-sm)",
            color: "var(--text-muted)",
            marginBottom: "var(--space-lg)",
          }}
        >
          Import a driver from an .avcdriver file or a driver ZIP, or paste the
          definition directly. Legacy .json files are also accepted.
        </p>

        {error && (
          <div
            style={{
              background: "rgba(244,67,54,0.15)",
              color: "var(--color-error)",
              padding: "var(--space-sm) var(--space-md)",
              borderRadius: "var(--border-radius)",
              marginBottom: "var(--space-md)",
              fontSize: "var(--font-size-sm)",
            }}
          >
            {error}
          </div>
        )}

        <button
          onClick={onFile}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: "var(--space-sm)",
            width: "100%",
            padding: "var(--space-lg)",
            borderRadius: "var(--border-radius)",
            border: "2px dashed var(--border-color)",
            background: "var(--bg-surface)",
            fontSize: "var(--font-size-sm)",
            cursor: "pointer",
            marginBottom: "var(--space-lg)",
          }}
        >
          Choose a .avcdriver or .zip file...
        </button>

        <div
          style={{
            textAlign: "center",
            fontSize: "var(--font-size-sm)",
            color: "var(--text-muted)",
            marginBottom: "var(--space-md)",
          }}
        >
          or paste a driver definition below (YAML or JSON)
        </div>

        <textarea
          value={pasteText}
          onChange={(e) => setPasteText(e.target.value)}
          placeholder={yamlPlaceholder}
          rows={10}
          style={{
            width: "100%",
            fontFamily: "var(--font-mono)",
            fontSize: "var(--font-size-sm)",
            resize: "vertical",
            marginBottom: "var(--space-lg)",
          }}
        />

        <div
          style={{
            display: "flex",
            justifyContent: "flex-end",
            gap: "var(--space-sm)",
          }}
        >
          <button
            onClick={onClose}
            style={{
              padding: "var(--space-sm) var(--space-lg)",
              borderRadius: "var(--border-radius)",
              background: "var(--bg-hover)",
            }}
          >
            Cancel
          </button>
          <button
            onClick={() => onPaste(pasteText)}
            disabled={!pasteText.trim()}
            style={{
              padding: "var(--space-sm) var(--space-lg)",
              borderRadius: "var(--border-radius)",
              background: pasteText.trim()
                ? "var(--accent)"
                : "var(--bg-hover)",
              color: pasteText.trim()
                ? "var(--text-on-accent)"
                : "var(--text-muted)",
            }}
          >
            Import
          </button>
        </div>
    </Modal>
  );
}

// --- Empty State ---

function EmptyState() {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        height: "100%",
        padding: "var(--space-xl)",
        gap: "var(--space-lg)",
        overflow: "auto",
      }}
    >
      <div style={{ textAlign: "center", maxWidth: 480 }}>
        <div
          style={{
            fontSize: "var(--font-size-lg)",
            color: "var(--text-primary)",
            marginBottom: "var(--space-sm)",
          }}
        >
          No driver selected
        </div>
        <div
          style={{
            fontSize: "var(--font-size-sm)",
            color: "var(--text-muted)",
            lineHeight: 1.5,
          }}
        >
          Select a driver from the list to edit it, or use "Create New Driver"
          to build one from scratch. You can also import a driver file or ZIP
          shared by someone else, or use the "Browse Community" tab to find
          and install drivers from the community repository.
        </div>
      </div>
    </div>
  );
}
