/**
 * The Collections tab of the UI Builder's left panel: the collections kept on
 * this system to add to the page or the project, and last what has been added,
 * with what is left to do in it.
 */
import { useEffect, useRef, useState } from "react";
import { FolderOpen, Save } from "lucide-react";
import * as api from "../../api/collectionsClient";
import type { CollectionSave, CollectionSummary, UnusableCollection } from "../../api/collectionsClient";
import type { UIPage } from "../../api/types";
import { apiErrorCode, parseApiError } from "../../api/errors";
import { addCollection } from "../../store/collectionChanges";
import { saveEdit } from "../../store/collectionEdits";
import { editWith, openEdits } from "../../store/openEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { showError, showSuccess } from "../../store/toastStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import { InlineError } from "../shared/InlineError";
import { isCustomPage } from "../ui-builder/customPage";
import { AddedList } from "./AddedCollections";
import { CollectionCard } from "./CollectionCard";
import { saveControls, savePage } from "./startSaving";
import { foundBy } from "./words";
import styles from "./collections.module.css";

const OWN_PAGE = "A page you wrote yourself cannot be saved as a collection.";
const NO_PAGE = "Add a page first.";
const CUSTOM_PAGE = "This page shows a page you wrote, so controls placed here are not drawn. Open another page to add this.";

export function CollectionsTab({ page }: { page: UIPage | null }) {
  const collections = useCollectionsStore((s) => s.collections);
  const unusable = useCollectionsStore((s) => s.unusable);
  const loaded = useCollectionsStore((s) => s.loaded);
  const error = useCollectionsStore((s) => s.error);
  const added = useCollectionsStore((s) => s.added);
  useEffect(() => { void useCollectionsStore.getState().load(); }, []);

  return (
    <div className={styles.tab}>
      <div className={styles.row}>
        <SaveButton page={page} />
        <OpenFileButton />
      </div>
      <InlineError message={error} />
      {loaded && collections.length === 0 && <Empty />}
      {collections.length > 0 && <Kept collections={collections} page={page} />}
      {unusable.map((file) => <Unusable key={file.id} {...file} />)}
      <AddedList added={added} />
    </div>
  );
}

/** The collections here, with a search over them. */
function Kept({ collections, page }: { collections: CollectionSummary[]; page: UIPage | null }) {
  const [search, setSearch] = useState("");
  const found = collections.filter((collection) => foundBy(collection, search));
  const refusal = refusalOn(page);
  const spot = { page: page?.id ?? "", container: "" };
  return (
    <>
      <input
        className={styles.input}
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        placeholder="Search collections..."
      />
      {found.length > 0 && <div className={styles.muted}>Drag one onto the page, or choose Add.</div>}
      {found.length === 0 && <div className={styles.muted}>No collections match &ldquo;{search}&rdquo;.</div>}
      {found.map((collection) => (
        <CollectionCard
          key={collection.id}
          collection={collection}
          refusal={collection.counts.control > 0 ? refusal : undefined}
          onAdd={() => void addCollection(collection, spot)}
          onChoose={() => void addCollection(collection, spot, true)}
        />
      ))}
    </>
  );
}

/** Why controls cannot be added to the page that is open. */
function refusalOn(page: UIPage | null): string | undefined {
  if (!page) return NO_PAGE;
  return isCustomPage(page) ? CUSTOM_PAGE : undefined;
}

/** Saves what is selected, or the page while nothing is. On a page a collection
 *  is being edited on, that collection. */
function SaveButton({ page }: { page: UIPage | null }) {
  const selected = useUIBuilderStore((s) => s.selectedElementIds);
  const project = useProjectStore((s) => s.project);
  const open = useCollectionsStore((s) => s.open);
  const edit = editWith(openEdits(project, open), "page", page?.id);
  if (edit) {
    return <button className={styles.button} onClick={() => void saveEdit(edit)}><Save size={14} /> Save collection</button>;
  }
  return <SaveNew page={page} selected={selected} />;
}

function SaveNew({ page, selected }: { page: UIPage | null; selected: string[] }) {
  const some = selected.length > 0;
  const refusal = page && !some && isCustomPage(page) ? OWN_PAGE : undefined;
  return (
    <button
      className={styles.button}
      disabled={!page || !!refusal}
      onClick={() => page && (some ? saveControls(page, selected) : savePage(page))}
      title={refusal ?? (some ? "Save the selected controls as a collection" : "Save this page as a collection")}
    >
      <Save size={14} /> {some ? "Save selection" : "Save this page"}
    </button>
  );
}

function Empty() {
  return (
    <div className={styles.muted}>
      <p>
        A collection is a set of controls, with the macros, scripts and images they use, that you can add to any
        project. It can also be a whole page, a macro or a script.
      </p>
      <p>To make one, select controls on the page, then choose Save selection above. With nothing selected, the button is Save this page.</p>
    </div>
  );
}

/** Opens a collection file saved from another system. */
function OpenFileButton() {
  const input = useRef<HTMLInputElement>(null);
  /** A file whose collection has the name of one here. */
  const [taken, setTaken] = useState<File | null>(null);

  const open = async (file: File, clash: CollectionSave["clash"] = "") => {
    setTaken(null);
    try {
      const { name } = await api.openCollectionFile(file, clash);
      showSuccess(`${name} is in your collections.`);
      await useCollectionsStore.getState().load();
    } catch (e) {
      if (apiErrorCode(e) === "name_taken") setTaken(file);
      else showError(`${file.name} could not be opened: ${parseApiError(e)}`);
    }
  };

  return (
    <>
      <button className={styles.button} onClick={() => input.current?.click()} title="Open a collection that was downloaded, here or on another system">
        <FolderOpen size={14} /> Open a collection file
      </button>
      <input
        ref={input}
        type="file"
        accept=".json,application/json"
        hidden
        data-testid="collection-file"
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) void open(file);
        }}
      />
      {taken && (
        <ConfirmDialog
          title="You already have a collection with this name"
          message={`Replace it with the one in ${taken.name}, or keep both?`}
          confirmLabel="Replace it"
          extraActionLabel="Keep both"
          onExtraAction={() => void open(taken, "keep_both")}
          onConfirm={() => void open(taken, "replace")}
          onCancel={() => setTaken(null)}
        />
      )}
    </>
  );
}

function Unusable({ id, name, why }: UnusableCollection) {
  const [asking, setAsking] = useState(false);
  const what = name || "A collection file";
  const remove = () => {
    setAsking(false);
    api.deleteCollection(id)
      .then(() => useCollectionsStore.getState().load())
      .catch((e) => showError(`${what} could not be deleted: ${parseApiError(e)}`));
  };
  return (
    <div className={styles.notice}>
      <div className={styles.name}>{what} cannot be used</div>
      <div className={styles.muted}>{why}</div>
      <div><button className={styles.button} onClick={() => setAsking(true)}>Delete</button></div>
      {asking && (
        <ConfirmDialog
          title={`Delete ${name || "this collection file"}?`}
          message={`${why} Deleted, it is gone from this system for good. Projects it was added to keep everything it brought.`}
          confirmLabel="Delete"
          destructive
          onConfirm={remove}
          onCancel={() => setAsking(false)}
        />
      )}
    </div>
  );
}
