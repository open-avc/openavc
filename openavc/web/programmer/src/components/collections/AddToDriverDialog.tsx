/**
 * Puts a copy of a collection in an installed driver. It is opened for a
 * collection, to choose the driver, or for a driver, to choose the collection;
 * what goes together is chosen already.
 */
import { useEffect, useState } from "react";
import type { CollectionSave, CollectionSummary } from "../../api/collectionsClient";
import type { InstalledDriver } from "../../api/types";
import { addToDriver, type Copied } from "../../store/driverCollections";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useDriverBuilderStore } from "../../store/driverBuilderStore";
import { Dialog } from "../shared/Dialog";
import styles from "./collections.module.css";

/** One that can be chosen. */
interface Choice {
  id: string;
  name: string;
}

const NONE_YET = "You have no collections of your own yet. In the UI Builder, select controls on a page and choose Save selection on the Collections tab.";
const NO_DRIVER = "No driver has been installed on this system yet, so there is none to put it in.";

export interface AddToDriverProps {
  collection?: CollectionSummary;
  driver?: Choice;
  onClose: () => void;
}

export function AddToDriverDialog({ collection, driver, onClose }: AddToDriverProps) {
  const drivers = useDriversFor(collection);
  const own = useCollectionsStore((s) => s.collections);
  useEffect(() => { void useCollectionsStore.getState().load(); }, []);
  if (driver) {
    const [fits, others] = apart(own, (one) => uses(one, driver.id));
    return <Putting title={`Add a collection to ${driver.name}`} label="Collection" fits={fits} others={others} none={NONE_YET} made={`Made with ${driver.name}`}
      into={(id) => [id, driver]} onClose={onClose} />;
  }
  return <Putting title={`Add ${collection?.name} to a driver`} label="Driver" {...drivers} none={NO_DRIVER} made="Made with it"
    into={(id, name) => [collection?.id ?? "", { id, name }]} onClose={onClose} />;
}

interface PuttingProps {
  title: string;
  label: string;
  /** Those made for each other, and the rest. */
  fits: Choice[];
  others: Choice[];
  /** What is said when there is nothing to choose. */
  none: string;
  made: string;
  /** The collection and the driver, with what was chosen. */
  into: (id: string, name: string) => [string, Choice];
  onClose: () => void;
}

function Putting({ title, label, fits, others, none, made, into, onClose }: PuttingProps) {
  const [chosen, setChosen] = useState("");
  const [answer, setAnswer] = useState<Copied | null>(null);
  const [isBusy, setBusy] = useState(false);
  const all = [...fits, ...others];
  const one = all.find(({ id }) => id === chosen) ?? fits[0];

  const put = async (clash: CollectionSave["clash"] = "") => {
    if (!one) return;
    setBusy(true);
    const done = await addToDriver(...into(one.id, one.name), clash);
    setBusy(false);
    if (done.is === "in") onClose();
    else setAnswer(done);
  };

  return (
    <Dialog title={title} onClose={onClose}>
      <div className={styles.window}>
        {all.length === 0 ? <div className={styles.label}>{none}</div> : (
          <>
            <label>
              <div className={styles.label}>{label}</div>
              <select className={styles.input} value={one?.id ?? ""} onChange={(e) => { setChosen(e.target.value); setAnswer(null); }}>
                {!one && <option value="">Choose one</option>}
                <Group label={made} of={fits} />
                <Group label="Others" of={others} />
              </select>
            </label>
            <div className={styles.muted}>{WHAT_IT_DOES}</div>
          </>
        )}
        <Answer answer={answer} />
        <div className={styles.actions}>
          <button className={styles.button} onClick={onClose}>Cancel</button>
          <Put isTaken={answer?.is === "taken"} isBusy={isBusy} canPut={!!one && answer?.is !== "refused"} onPut={(clash) => void put(clash)} />
        </div>
      </div>
    </Dialog>
  );
}

const WHAT_IT_DOES = "Every device on this driver then has it on the Collections tab, and it goes with the driver when you export it. Yours stays as it is.";

interface PutProps {
  /** Whether the driver has one of its name, and which stays was asked. */
  isTaken: boolean;
  isBusy: boolean;
  canPut: boolean;
  onPut: (clash?: CollectionSave["clash"]) => void;
}

function Put({ isTaken, isBusy, canPut, onPut }: PutProps) {
  if (!isTaken) return <button className={styles.primary} disabled={isBusy || !canPut} onClick={() => onPut()}>Add</button>;
  return (
    <>
      <button className={styles.button} disabled={isBusy} onClick={() => onPut("keep_both")}>Keep both</button>
      <button className={styles.primary} disabled={isBusy} onClick={() => onPut("replace")}>Replace it</button>
    </>
  );
}

function Group({ label, of }: { label: string; of: Choice[] }) {
  if (of.length === 0) return null;
  return <optgroup label={label}>{of.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}</optgroup>;
}

/** Why it is not in yet. */
function Answer({ answer }: { answer: Copied | null }) {
  if (answer?.is === "taken") return <div className={styles.notice} role="alert">The driver already has a collection with this name. Replace it, or keep both?</div>;
  if (answer?.is !== "refused") return null;
  return <NotForDriver why={answer.why} places={answer.places} />;
}

/** Why a collection cannot be in a driver, with each place in it that does not fit. */
export function NotForDriver({ why, places }: Omit<Extract<Copied, { is: "refused" }>, "is">) {
  return (
    <div className={styles.notice} role="alert">
      <div>{why}</div>
      {places.length > 0 && <ul className={styles.lines}>{places.map(({ name, note }) => <li key={`${name} ${note}`}>{name}: {note}</li>)}</ul>}
    </div>
  );
}

const uses = (collection: CollectionSummary, driver: string) => collection.devices.some((device) => device.driver === driver);

function apart<T>(all: T[], isOne: (one: T) => boolean): [T[], T[]] {
  return [all.filter(isOne), all.filter((one) => !isOne(one))];
}

/** The drivers a collection can go in: those it was made with, and the rest. */
function useDriversFor(collection?: CollectionSummary): { fits: Choice[]; others: Choice[] } {
  const installed = useDriverBuilderStore((s) => s.installedDrivers);
  useEffect(() => { void useDriverBuilderStore.getState().loadInstalledDrivers(); }, []);
  if (!collection) return { fits: [], others: [] };
  const [fits, others] = apart(installed, (driver) => uses(collection, driver.id));
  // One that came with OpenAVC is not among the installed; choosing it says what to do.
  const shipped = collection.devices.filter(({ driver }) => driver && !installed.some(({ id }) => id === driver));
  const named = new Map(shipped.map(({ driver, driver_name: name }) => [driver, { id: driver, name: name || driver }]));
  return { fits: [...fits.map(asChoice), ...named.values()], others: others.map(asChoice) };
}

const asChoice = ({ id, name }: InstalledDriver): Choice => ({ id, name });
