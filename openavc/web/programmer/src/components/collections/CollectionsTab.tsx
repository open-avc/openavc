/**
 * The Collections tab of the UI Builder's left panel: your own collections and
 * those that came with the drivers of this project's devices, to add to the
 * page or the project, and last what has been added, with what is left to do in it.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { FolderOpen, Save } from "lucide-react";
import * as api from "../../api/collectionsClient";
import type { CollectionSave, CollectionSummary, DriverCollections } from "../../api/collectionsClient";
import type { UIPage } from "../../api/types";
import { apiErrorCode, parseApiError } from "../../api/errors";
import { addCollection } from "../../store/collectionChanges";
import { saveEdit } from "../../store/collectionEdits";
import { editWith, openEdits } from "../../store/openEdits";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useProjectStore } from "../../store/projectStore";
import { showError, showSuccess } from "../../store/toastStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { InlineError } from "../shared/InlineError";
import { isCustomPage } from "../ui-builder/customPage";
import { AddedList } from "./AddedCollections";
import { CollectionCard } from "./CollectionCard";
import { NameTaken } from "./NameTaken";
import { saveControls, savePage } from "./startSaving";
import { Unusable } from "./Unusable";
import { foundBy } from "./words";
import styles from "./collections.module.css";

const OWN_PAGE = "A page you wrote yourself cannot be saved as a collection.";
const NO_PAGE = "Add a page first.";
const CUSTOM_PAGE = "This page shows a page you wrote, so controls placed here are not drawn. Open another page to add this.";

export function CollectionsTab({ page }: { page: UIPage | null }) {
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
      <Kept page={page} />
      <AddedList added={added} />
    </div>
  );
}

/** Your own, then those in the drivers here, with a search over them all. */
function Kept({ page }: { page: UIPage | null }) {
  const [search, setSearch] = useState("");
  const own = useCollectionsStore((s) => s.collections);
  const unusable = useCollectionsStore((s) => s.unusable);
  const loaded = useCollectionsStore((s) => s.loaded);
  const drivers = useDriversHere();
  const found = (some: CollectionSummary[], driver = "") => some.filter((one) => foundBy(one, search, driver));
  const mine = found(own);
  const theirs = drivers.map((home) => ({ home, collections: found(home.collections, home.name) }));
  const count = [mine, ...theirs.map(({ collections }) => collections)].flat().length;
  const isAny = own.length > 0 || drivers.length > 0;
  return (
    <>
      {isAny && <input className={styles.input} value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search collections..." />}
      {count > 0 && <div className={styles.muted}>Drag one onto the page, or choose Add.</div>}
      {isAny && search && count === 0 && <div className={styles.muted}>No collections match &ldquo;{search}&rdquo;.</div>}
      {drivers.length > 0 && (mine.length > 0 || !search) && <h4 className={styles.heading}>My collections</h4>}
      {loaded && own.length === 0 && !search && (drivers.length > 0 ? <NoneOfYourOwn /> : <Empty />)}
      <Cards collections={mine} page={page} />
      {unusable.map((file) => <Unusable key={file.id} {...file} />)}
      {theirs.filter(({ home, collections }) => collections.length > 0 || (!search && home.unusable.length > 0)).map(({ home, collections }) => (
        <section key={home.driver} className={styles.stack} aria-label={home.name}>
          <DriverHeading home={home} />
          <Cards collections={collections} home={home} page={page} />
          {home.unusable.map((file) => <Unusable key={file.id} {...file} canDelete={home.can_change} />)}
        </section>
      ))}
    </>
  );
}

function Cards({ collections, home, page }: { collections: CollectionSummary[]; home?: DriverCollections; page: UIPage | null }) {
  const refusal = refusalOn(page);
  const spot = { page: page?.id ?? "", container: "" };
  return collections.map((collection) => (
    <CollectionCard
      key={collection.id}
      collection={collection}
      home={home}
      refusal={collection.counts.control > 0 ? refusal : undefined}
      onAdd={() => void addCollection(collection, spot)}
      onChoose={() => void addCollection(collection, spot, true)}
    />
  ));
}

/** The drivers with collections that a device in this project uses. */
function useDriversHere(): DriverCollections[] {
  const drivers = useCollectionsStore((s) => s.drivers);
  const devices = useProjectStore((s) => s.project?.devices);
  return useMemo(() => {
    const used = new Set(devices?.map((device) => device.driver));
    return drivers.filter((one) => used.has(one.driver) && one.collections.length + one.unusable.length > 0);
  }, [drivers, devices]);
}

/** How many devices a heading names. */
const NAMED = 3;

/** The driver, and the devices here that its collections are for. */
function DriverHeading({ home }: { home: DriverCollections }) {
  const devices = useProjectStore((s) => s.project?.devices);
  const names = devices?.filter((device) => device.driver === home.driver).map((device) => device.name) ?? [];
  const more = names.length - NAMED;
  return (
    <div>
      <h4 className={styles.heading}>{home.name}</h4>
      <div className={styles.muted}>For {names.slice(0, more > 1 ? NAMED : undefined).join(", ")}{more > 1 && ` and ${more} more`}</div>
    </div>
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

const NONE_YET = "None yet. Select controls on the page, then choose Save selection above.";

const NoneOfYourOwn = () => <div className={styles.muted}>{NONE_YET}</div>;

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
      {taken && <NameTaken what={`the one in ${taken.name}`} onAnswer={(clash) => void open(taken, clash)} onCancel={() => setTaken(null)} />}
    </>
  );
}
