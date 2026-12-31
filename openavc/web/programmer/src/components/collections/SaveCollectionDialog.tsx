/**
 * Save as collection: a name, a picture, and what is saved with it, already worked
 * out by the server from the project as saved. Only the name has to be filled
 * in. The project is not changed.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import * as api from "../../api/collectionsClient";
import type { CollectionPreview, CollectionSave, PickedParts } from "../../api/collectionsClient";
import { apiErrorCode, parseApiError } from "../../api/errors";
import { useCollectionsStore, type SavingParts } from "../../store/collectionsStore";
import { saveNow } from "../../store/saveState";
import { showSuccess } from "../../store/toastStore";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import { InlineError } from "../shared/InlineError";
import { Modal } from "../shared/Modal";
import { CollectionPicture } from "./CollectionPicture";
import { NameFields } from "./DescribeDialog";
import { SaveContents, type Wording } from "./SaveContents";
import { driversOf, holdsWords } from "./words";
import styles from "./collections.module.css";

const PICTURE_HEIGHT = 200;
const NOT_SAVED = "Your last change to the project is not saved yet. Save it, then try again.";

/** What would be saved, read again whenever what is picked changes. */
function usePreview(picked: PickedParts) {
  const [preview, setPreview] = useState<CollectionPreview | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const read = async () => {
      if (!(await saveNow())) throw new Error(NOT_SAVED);
      return api.previewCollection(picked);
    };
    read().then(
      (found) => { if (live) { setPreview(found); setFailure(null); } },
      (e) => { if (live) setFailure(parseApiError(e)); },
    );
    return () => { live = false; };
  }, [picked]);
  return { preview, failure };
}

export function SaveCollectionDialog({ saving, onClose }: { saving: SavingParts; onClose: () => void }) {
  const [also, setAlso] = useState<PickedParts["also"]>([]);
  const picked = useMemo(() => ({ ...saving.picked, also }), [saving, also]);
  const { preview, failure } = usePreview(picked);

  const { name, setName } = useName(saving.name || nameFor(preview));
  const [description, setDescription] = useState("");
  const [wording, setWording] = useState<Wording>({ devices: {}, fixed: {} });
  const { save, busy, refused, taken } = useSave(
    () => ({ picked, name: name.trim(), description: description.trim(), ...wording }), onClose,
  );
  const ready = !!preview && !!name.trim();

  return (
    <Modal onClose={onClose} label="Save as collection" closeOnBackdrop={false} initialFocus="input" selectOnFocus
      panelStyle={{ width: "min(720px, 92vw)", padding: "var(--space-xl)" }}>
      <form className={styles.window} onSubmit={(e) => { e.preventDefault(); if (ready) save(""); }}>
        <h3 style={{ fontSize: "var(--font-size-lg)" }}>Save as collection</h3>
        <div className={styles.columns}>
          <div>
            <WhatIsIn preview={preview} waiting={!failure} />
          </div>
          <NameFields name={name} onName={setName} description={description} onDescription={setDescription} />
        </div>
        {preview && (
          <SaveContents
            preview={preview} picked={picked} also={also} onAlso={setAlso}
            wording={wording} onWording={setWording} onShowControl={(id) => { onClose(); showControl(saving.picked.page, id); }}
          />
        )}
        <InlineError message={failure ?? refused} />
        {taken ? (
          <Taken name={name} busy={busy} onCancel={onClose} onSave={save} />
        ) : (
          <div className={styles.actions}>
            {!name.trim() && preview && <span className={styles.muted}>Give it a name to save it.</span>}
            <button type="button" className={styles.button} onClick={onClose}>Cancel</button>
            <button type="submit" className={styles.primary} disabled={!ready || busy}>Save</button>
          </div>
        )}
      </form>
    </Modal>
  );
}

/** Go to a control on the page being saved, which need not be the open one. */
function showControl(page: string, id: string) {
  const builder = useUIBuilderStore.getState();
  if (builder.selectedPageId !== page) builder.selectPage(page);
  builder.selectElement(id);
}

/** The name: the first one suggested, until one is typed. */
function useName(suggested: string) {
  const [typed, setName] = useState<string | null>(null);
  const [first, setFirst] = useState(suggested);
  if (!first && suggested) setFirst(suggested);
  const name = typed ?? first;
  // A suggestion that arrives after the window opened is typed over, as one
  // that was there from the start is.
  useEffect(() => {
    if (typed === null && document.activeElement instanceof HTMLInputElement) document.activeElement.select();
  }, [name, typed]);
  return { name, setName };
}

/** Saving it, and what the server said against it. */
function useSave(what: () => Omit<CollectionSave, "clash">, onSaved: () => void) {
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<string | null>(null);
  /** The name one here already has; asked about while it is still the name. */
  const [takenName, setTakenName] = useState<string | null>(null);
  const asked = useRef(false);

  const save = async (clash: CollectionSave["clash"]) => {
    if (asked.current) return;
    asked.current = true;
    setBusy(true);
    setRefused(null);
    const wanted = what();
    try {
      const { name } = await api.saveCollection({ ...wanted, clash });
      showSuccess(`${name} was saved to your collections.`);
      void useCollectionsStore.getState().load();
      onSaved();
    } catch (e) {
      if (apiErrorCode(e) === "name_taken") setTakenName(wanted.name);
      else setRefused(parseApiError(e));
    } finally {
      asked.current = false;
      setBusy(false);
    }
  };
  return { save, busy, refused, taken: takenName !== null && takenName === what().name };
}

interface TakenProps {
  name: string;
  busy: boolean;
  onCancel: () => void;
  onSave: (clash: CollectionSave["clash"]) => void;
}

function Taken({ name, busy, onCancel, onSave }: TakenProps) {
  return (
    <div className={styles.notice} role="alert">
      <div>You already have a collection called {name.trim()}.</div>
      <div className={styles.actions}>
        <button type="button" className={styles.button} onClick={onCancel}>Cancel</button>
        <button type="button" className={styles.button} disabled={busy} onClick={() => onSave("keep_both")}>Keep both</button>
        <button type="button" className={styles.primary} disabled={busy} onClick={() => onSave("replace")}>Replace it</button>
      </div>
    </div>
  );
}

/** A name to start from when what was picked has none: the device it is for. */
function nameFor(preview: CollectionPreview | null): string {
  return preview?.devices.length === 1 ? `${preview.devices[0].name} controls` : "";
}

const isEmpty = ({ pages }: CollectionPreview) => pages.length > 0 && pages.every((page) => page.elements.length === 0);

/** Its picture, when it has something to draw, and what it holds in words. */
function WhatIsIn({ preview, waiting }: { preview: CollectionPreview | null; waiting: boolean }) {
  if (!preview) return waiting && <div className={styles.muted}>Finding what it uses…</div>;
  const drivers = driversOf(preview.devices);
  return (
    <>
      {preview.pages.length > 0 && (
        <div className={styles.pictureBox}>
          <CollectionPicture drawing={preview} spans={preview.spans} height={PICTURE_HEIGHT} />
        </div>
      )}
      <div className={styles.muted}>{holdsWords(preview.counts)}.{drivers && ` Made with ${drivers}.`}</div>
      {isEmpty(preview) && <div className={styles.muted}>There is nothing on this page yet.</div>}
    </>
  );
}
