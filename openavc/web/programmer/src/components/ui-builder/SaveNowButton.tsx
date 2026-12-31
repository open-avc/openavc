/**
 * The UI Builder toolbar's Save: saves the project now. On a page that is a
 * collection being edited it says that this is not what saves the collection.
 */
import { editWith, openEdits } from "../../store/openEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { saveNow } from "../../store/saveState";
import { useUIBuilderStore } from "../../store/uiBuilderStore";

const SAVE = "Save now (Ctrl+S)";
const IN_AN_EDIT = `${SAVE}. This keeps your work in the project. To change the collection, choose Save collection.`;

export function SaveNowButton() {
  const canSave = useProjectStore((s) => !!s.dirty || !!s.error);
  const isEdit = useIsEdit();
  return (
    <button
      onClick={saveNow}
      disabled={!canSave}
      title={isEdit ? IN_AN_EDIT : SAVE}
      style={{
        padding: "2px 8px",
        fontSize: 11,
        fontWeight: 600,
        borderRadius: 3,
        border: "1px solid var(--border-color)",
        background: canSave ? "var(--accent-bg)" : "var(--bg-hover)",
        color: canSave ? "#fff" : "var(--text-muted)",
        cursor: canSave ? "pointer" : "default",
        opacity: canSave ? 1 : 0.5,
      }}
    >
      Save
    </button>
  );
}

function useIsEdit(): boolean {
  const project = useProjectStore((s) => s.project);
  const open = useCollectionsStore((s) => s.open);
  const page = useUIBuilderStore((s) => s.selectedPageId);
  return !!editWith(openEdits(project, open), "page", page);
}
