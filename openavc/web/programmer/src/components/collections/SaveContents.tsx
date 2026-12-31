/**
 * What is saved in a collection beside what was picked, in the Save window:
 * what else could be, what cannot, what to check in a script once it is added,
 * and, opened by whoever wants them, the rest of it and what adding it asks.
 */
import { useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { CollectionPreview, CollectionSave, Offer, PickedParts, SavedPart, UsedChildren, UsedDevice } from "../../api/collectionsClient";
import { byKind } from "./words";
import styles from "./collections.module.css";

/** What a device is asked for as, and which of its child entities are never asked about. */
export type Wording = Pick<CollectionSave, "devices" | "fixed">;

export interface SaveContentsProps {
  preview: CollectionPreview;
  /** What the person chose to save, which needs no saying. */
  picked: PickedParts;
  also: PickedParts["also"];
  onAlso: (also: PickedParts["also"]) => void;
  wording: Wording;
  onWording: (wording: Wording) => void;
  onShowControl: (id: string) => void;
}

export function SaveContents(props: SaveContentsProps) {
  const { devices, left_out: leftOut, to_check: toCheck } = props.preview;
  const contents = props.preview.contents.filter((part) => !isPicked(part, props.picked) || part.without.length > 0);
  return (
    <div className={styles.scroll}>
      <Offers offers={props.preview.offers} also={props.also} onAlso={props.onAlso} />
      {leftOut.length > 0 && <LeftOut {...props} />}
      {toCheck.length > 0 && <ToCheck lines={toCheck} />}
      {contents.length > 0 && <Fold title="Also saved with it"><Included contents={contents} /></Fold>}
      {devices.length > 0 && (
        <Fold title="What it asks when it is added">
          {devices.map((device) => <DeviceWording key={device.id} device={device} {...props} />)}
        </Fold>
      )}
    </div>
  );
}

/** Whether a part is what was picked, and not something it uses. */
function isPicked({ kind, id }: SavedPart, { page, controls, macros, scripts }: PickedParts): boolean {
  if (kind === "page") return id === page && controls === null;
  return (kind === "macro" && macros.includes(id)) || (kind === "script" && scripts.includes(id));
}

function Fold({ title, children }: { title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const Arrow = open ? ChevronDown : ChevronRight;
  return (
    <div className={styles.stack}>
      <button type="button" className={`${styles.link} ${styles.fold}`} onClick={() => setOpen(!open)} aria-expanded={open}>
        <Arrow size={14} style={{ flexShrink: 0 }} /> {title}
      </button>
      {open && children}
    </div>
  );
}

const keyOf = ({ kind, id }: Pick<Offer, "kind" | "id">) => `${kind}:${id}`;

/** What could come too, as boxes to tick, each staying where it first was. One
 *  already ticked is in the preview and no longer offered, so it is kept here. */
export function Offers({ offers: now, also, onAlso }: Pick<SaveContentsProps, "also" | "onAlso"> & { offers: Offer[] }) {
  const [seen, setSeen] = useState<Offer[]>(now);
  const known = new Set(seen.map(keyOf));
  const fresh = now.filter((offer) => !known.has(keyOf(offer)));
  if (fresh.length > 0) setSeen([...seen, ...fresh]);

  const ticked = new Set(also.map(([kind, id]) => keyOf({ kind, id })));
  const offered = new Set(now.map(keyOf));
  const offers = seen.filter((offer) => ticked.has(keyOf(offer)) || offered.has(keyOf(offer)));
  if (offers.length === 0) return null;

  const tick = (offer: Offer) =>
    onAlso(ticked.has(keyOf(offer))
      ? also.filter(([kind, id]) => keyOf({ kind, id }) !== keyOf(offer))
      : [...also, [offer.kind, offer.id]]);
  return (
    <div className={styles.stack}>
      <div className={styles.heading}>Save these too?</div>
      {offers.map((offer) => (
        <label key={keyOf(offer)} className={styles.check}>
          <input type="checkbox" checked={ticked.has(keyOf(offer))} onChange={() => tick(offer)} />
          <span>{offer.name}<div className={styles.muted}>{offer.why}</div></span>
        </label>
      ))}
    </div>
  );
}

function LeftOut({ preview, onShowControl }: SaveContentsProps) {
  return (
    <div className={styles.stack}>
      <div className={styles.heading}>Not saved with it</div>
      <ul className={styles.lines}>
        {preview.left_out.map(({ where, why, control }, i) => (
          <li key={i}>
            {control ? <button type="button" className={styles.link} onClick={() => onShowControl(control)}>{where}</button> : where}
            : {why}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ToCheck({ lines }: { lines: CollectionPreview["to_check"] }) {
  return (
    <div className={styles.stack}>
      <div className={styles.heading}>When you add this to a project, check</div>
      <ul className={styles.lines}>
        {lines.map(({ name, note }, i) => <li key={i}>{name}: {note}</li>)}
      </ul>
    </div>
  );
}

function Included({ contents }: { contents: SavedPart[] }) {
  return byKind(contents).map(({ title, parts }) => (
    <div key={title}>
      <div className={styles.label}>{title}</div>
      <ul className={styles.lines}>
        {parts.map(({ id, name, used_by: usedBy, without }) => (
          <li key={id}>
            {name}
            {usedBy.length > 0 && <div className={styles.muted}>Used by {usedBy.join(", ")}</div>}
            {without.length > 0 && <div className={styles.muted}>Without {without.join(", ")}, which nothing in this collection runs</div>}
          </li>
        ))}
      </ul>
    </div>
  ));
}

/** What a device is called when a project has to say which one it is, and its
 *  child entities that need no question. */
function DeviceWording({ device, wording, onWording }: SaveContentsProps & { device: UsedDevice }) {
  const { devices, fixed } = wording;
  const always = fixed[device.id] ?? [];
  const keep = (type: string) =>
    onWording({
      devices,
      fixed: { ...fixed, [device.id]: always.includes(type) ? always.filter((t) => t !== type) : [...always, type] },
    });
  return (
    <div className={styles.stack}>
      <label>
        <div className={styles.label}>Device name shown when adding ({device.driver_name || device.driver})</div>
        <input
          className={styles.input}
          value={devices[device.id] ?? device.name}
          maxLength={100}
          onChange={(e) => onWording({ devices: { ...devices, [device.id]: e.target.value }, fixed })}
        />
      </label>
      {device.children.map((children) => (
        <label key={children.type} className={styles.check}>
          <input
            type="checkbox"
            checked={children.fixed !== "" || always.includes(children.type)}
            disabled={children.fixed !== ""}
            onChange={() => keep(children.type)}
          />
          <span>
            {alwaysWords(children)}
            {children.fixed && <span className={styles.muted}> {children.fixed}</span>}
          </span>
        </label>
      ))}
    </div>
  );
}

function alwaysWords({ names }: UsedChildren): string {
  return `Always use ${names.join(", ")}, without asking`;
}
