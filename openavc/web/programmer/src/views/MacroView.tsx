import { useState, useCallback, useEffect } from "react";
import { EditBar } from "../components/collections/EditBar";
import { ViewContainer } from "../components/layout/ViewContainer";
import { MacroList } from "../components/macros/MacroList";
import { MacroEditor } from "../components/macros/MacroEditor";
import { MacroDeleteDialog } from "../components/macros/MacroDeleteDialog";
import { Modal } from "../components/shared/Modal";
import { macroToScript, generateId, getConversionWarnings, loadWorksOffline, convertedMacroAdvice } from "../components/macros/macroHelpers";
import { useMacroLint } from "../components/macros/macroLint";
import { useTriggerRuns } from "../components/macros/triggerRuns";
import { useProjectStore } from "../store/projectStore";
import { useNavigationStore } from "../store/navigationStore";
import * as api from "../api/restClient";
import { parseApiError } from "../api/errors";
import type { MacroConfig } from "../api/types";
import { showError, showInfo } from "../store/toastStore";

/** What a macro is called in a sentence: its name, else its id. */
function macroName(macros: MacroConfig[], id: string): string {
  return macros.find((m) => m.id === id)?.name || id;
}

/** The macro that is open, and the one a link asks for. The link is taken once
 *  the screen is up: a first draw can be thrown away and done again, and would
 *  take the link with it. */
function useSelectedMacro() {
  const asked = useNavigationStore((s) => (s.pendingFocus?.type === "macro" ? s.pendingFocus.id : null));
  const [selectedId, setSelectedId] = useState<string | null>(asked);
  useEffect(() => {
    if (!asked) return;
    useNavigationStore.getState().consumeFocus();
    setSelectedId(asked);
  }, [asked]);
  return [selectedId, setSelectedId] as const;
}

export function MacroView() {
  const update = useProjectStore((s) => s.update);
  const updateWithUndo = useProjectStore((s) => s.updateWithUndo);

  const [selectedId, setSelectedId] = useSelectedMacro();

  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [scriptPreview, setScriptPreview] = useState<{ source: string; scriptId: string; fileName: string; warnings: string[] } | null>(null);

  const macros = useProjectStore((s) => s.project?.macros) ?? [];
  const devices = useProjectStore((s) => s.project?.devices) ?? [];
  const selectedMacro = macros.find((m) => m.id === selectedId) ?? null;

  // What the platform says will not run. Marked on the LIST as well as inside
  // the open editor: a macro that saves cleanly and then does nothing is
  // invisible precisely because nobody reopens it.
  const macroIssues = useMacroLint(macros);

  // What the platform says already HAPPENED. The lint above is about a macro
  // that cannot run; this is about one that ran and did not work.
  useTriggerRuns();

  const handleAdd = useCallback(() => {
    if (!useProjectStore.getState().project) return;
    const id = generateId("macro");
    const newMacro: MacroConfig = {
      id,
      name: "New Macro",
      steps: [],
    };
    update({ macros: [...macros, newMacro] });
    setSelectedId(id);
    // Auto-save
    useProjectStore.getState().debouncedSave();
  }, [macros, update]);

  const handleDelete = useCallback(
    (id: string) => {
      setConfirmDeleteId(id);
    },
    []
  );

  const doDelete = useCallback(
    (id: string) => {
      const macro = macros.find((m) => m.id === id);
      updateWithUndo({ macros: macros.filter((m) => m.id !== id) }, `Delete macro "${macro?.name || id}"`);
      if (selectedId === id) setSelectedId(null);
      useProjectStore.getState().debouncedSave();
      setConfirmDeleteId(null);
    },
    [macros, selectedId, updateWithUndo]
  );

  const handleUpdate = useCallback(
    (updated: MacroConfig) => {
      const current = useProjectStore.getState().project?.macros ?? [];
      update({
        macros: current.map((m) => (m.id === updated.id ? updated : m)),
      });
      useProjectStore.getState().debouncedSave(1500);
    },
    [update]
  );

  // Show preview before converting (9.6)
  const handleConvertToScript = useCallback(async () => {
    const project = useProjectStore.getState().project;
    if (!selectedMacro || !project) return;
    const worksOffline = await loadWorksOffline(selectedMacro, project.device_groups, api.getDevice);
    const source = macroToScript(selectedMacro, project.device_groups, worksOffline);
    const warnings = getConversionWarnings(selectedMacro, project.device_groups, project.macros);
    const scriptId = selectedMacro.id.replace(/^macro_/, "script_");
    const fileName = `${scriptId}.py`;
    setScriptPreview({ source, scriptId, fileName, warnings });
  }, [selectedMacro]);

  const handleConfirmConvert = useCallback(async () => {
    if (!scriptPreview || !selectedMacro) return;
    try {
      await api.createScript({
        id: scriptPreview.scriptId,
        file: scriptPreview.fileName,
        description: `Generated from macro "${selectedMacro.name}"`,
        source: scriptPreview.source,
      });
      await useProjectStore.getState().load();
      setScriptPreview(null);
      const advice = convertedMacroAdvice(selectedMacro);
      showInfo(`Script "${scriptPreview.scriptId}" created.${advice ? ` ${advice}` : ""}`);
    } catch (e) {
      showError(`Failed to create script: ${parseApiError(e)}`);
    }
  }, [scriptPreview, selectedMacro]);

  return (
    <ViewContainer title="Macros">
      <div style={{ display: "flex", height: "100%" }}>
        <div style={{ width: 280, flexShrink: 0 }}>
          <MacroList
            macros={macros}
            issues={macroIssues}
            selectedId={selectedId}
            onSelect={setSelectedId}
            onAdd={handleAdd}
            onDelete={handleDelete}
          />
        </div>
        <div style={{ flex: 1, overflow: "hidden", display: "flex", flexDirection: "column" }}>
          <EditBar kind="macro" id={selectedId} />
          {selectedMacro ? (
            <MacroEditor
              macro={selectedMacro}
              issues={macroIssues[selectedMacro.id]}
              allMacros={macros}
              devices={devices.map((d) => ({ id: d.id, name: d.name }))}
              onUpdate={handleUpdate}
              onConvertToScript={handleConvertToScript}
            />
          ) : (
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
                height: "100%",
                color: "var(--text-muted)",
                gap: "var(--space-sm)",
                padding: "var(--space-xl)",
                textAlign: "center",
              }}
            >
              <div style={{ fontSize: "var(--font-size-md)" }}>
                {macros.length === 0
                  ? "Create your first macro"
                  : "Select a macro to edit"}
              </div>
              <div style={{ fontSize: "var(--font-size-sm)", maxWidth: 400, lineHeight: 1.5 }}>
                Macros are reusable sequences of actions: power on devices,
                switch inputs, set variables, and more. They can be triggered
                from the UI, from scripts, or from other macros.
              </div>
            </div>
          )}
        </div>
      </div>
      {confirmDeleteId && (
        <MacroDeleteDialog
          macroId={confirmDeleteId}
          macroName={macroName(macros, confirmDeleteId)}
          onConfirm={() => doDelete(confirmDeleteId)}
          onCancel={() => setConfirmDeleteId(null)}
        />
      )}

      {/* Script conversion preview dialog (9.6) */}
      {scriptPreview && (
        <Modal
          onClose={() => setScriptPreview(null)}
          label="Script Conversion Preview"
          panelStyle={{
            background: "var(--bg-surface)",
            border: "1px solid var(--border-color)",
            width: "min(700px, 90vw)",
            maxHeight: "80vh",
            display: "flex",
            flexDirection: "column",
            boxShadow: "0 8px 32px rgba(0,0,0,0.4)",
          }}
        >
            {/* Header */}
            <div style={{
              padding: "var(--space-md)",
              borderBottom: "1px solid var(--border-color)",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}>
              <div>
                <div style={{ fontWeight: 600, color: "var(--text-primary)", fontSize: "var(--font-size-md)" }}>
                  Convert to Script
                </div>
                <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
                  This will create <code style={{ fontFamily: "var(--font-mono)" }}>{scriptPreview.fileName}</code> &mdash; review the generated code below.
                </div>
              </div>
            </div>
            {/* Code preview */}
            <div style={{ flex: 1, overflow: "auto", padding: 0 }}>
              <pre style={{
                margin: 0,
                padding: "var(--space-md)",
                fontFamily: "var(--font-mono)",
                fontSize: 12,
                lineHeight: 1.5,
                color: "var(--text-primary)",
                background: "var(--bg-primary)",
                whiteSpace: "pre-wrap",
                wordBreak: "break-word",
              }}>
                {scriptPreview.source}
              </pre>
            </div>
            {/* Warnings */}
            {scriptPreview.warnings.length > 0 && (
              <div style={{
                padding: "var(--space-sm) var(--space-md)",
                borderTop: "1px solid rgba(245,158,11,0.3)",
                background: "rgba(245,158,11,0.06)",
                fontSize: 12,
                color: "var(--text-secondary)",
                lineHeight: 1.5,
              }}>
                <div style={{ fontWeight: 600, color: "#f59e0b", marginBottom: 4 }}>Conversion notes</div>
                {scriptPreview.warnings.map((w, i) => (
                  <div key={i} style={{ display: "flex", gap: 6, marginBottom: 2 }}>
                    <span style={{ color: "#f59e0b", flexShrink: 0 }}>•</span>
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}
            {/* Actions */}
            <div style={{
              padding: "var(--space-md)",
              borderTop: "1px solid var(--border-color)",
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}>
              <div style={{ fontSize: 11, color: "var(--text-muted)", maxWidth: 400, lineHeight: 1.4 }}>
                The original macro and its triggers will remain active. Disable or delete the macro after verifying the script works.
              </div>
              <div style={{ display: "flex", gap: "var(--space-sm)" }}>
                <button
                  onClick={() => setScriptPreview(null)}
                  style={{
                    padding: "var(--space-xs) var(--space-md)",
                    borderRadius: "var(--border-radius)",
                    background: "var(--bg-hover)",
                    color: "var(--text-primary)",
                    fontSize: "var(--font-size-sm)",
                    border: "none",
                    cursor: "pointer",
                  }}
                >
                  Cancel
                </button>
                <button
                  onClick={handleConfirmConvert}
                  style={{
                    padding: "var(--space-xs) var(--space-md)",
                    borderRadius: "var(--border-radius)",
                    background: "var(--accent-bg)",
                    color: "#fff",
                    fontSize: "var(--font-size-sm)",
                    border: "none",
                    cursor: "pointer",
                  }}
                >
                  Create Script
                </button>
              </div>
            </div>
        </Modal>
      )}
    </ViewContainer>
  );
}
