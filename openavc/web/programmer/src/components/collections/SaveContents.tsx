/**
 * What is saved in a collection beside what was picked, in the Save window:
 * what else could be, what cannot, what to check in a script once it is added,
 * and, opened by whoever wants them, the rest of it and what adding it asks.
 */
import { useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { CollectionPreview, CollectionSave, PickedParts, UsedChildren, UsedDevice } from "../../api/collectionsClient";
import { KIND_TITLES } from "./words";
import styles from "./collections.module.css";

/** What a device is asked for as, and which of its zones are never asked about. */
export type Wording = Pick<CollectionSave, "devices" | "fixed">;

export interface SaveContentsProps {
  preview: CollectionPreview;
  also: PickedParts["also"];
  onAlso: (also: PickedParts["also"]) => void;
  wording: Wording;
  onWording: (wording: Wording) => void;
  onShowControl: (id: string) => void;
}

export function SaveContents(props: SaveContentsProps) {
  const { contents, devices, left_out: leftOut, to_check: toCheck } = props.preview;
  return (
    <div className={styles.scroll}>
      <Offers {...props} />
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

type Offer = CollectionPreview["offers"][number];

const keyOf = ({ kind, id }: Pick<Offer, "kind" | "id">) => `${kind}:${id}`;

/** What could come too, as boxes to tick, each staying where it first was. One
 *  already ticked is in the preview and no longer offered, so it is kept here. */
function Offers({ preview, also, onAlso }: SaveContentsProps) {
  const [seen, setSeen] = useState<Offer[]>(preview.offers);
  const known = new Set(seen.map(keyOf));
  const fresh = preview.offers.filter((offer) => !known.has(keyOf(offer)));
  if (fresh.length > 0) setSeen([...seen, ...fresh]);

  const ticked = new Set(also.map(([kind, id]) => keyOf({ kind, id })));
  const offered = new Set(preview.offers.map(keyOf));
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
          <span>{offer.name} <span className={styles.muted}>{offer.why}</span></span>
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
      <div className={styles.heading}>Check after adding it</div>
      <ul className={styles.lines}>
        {lines.map(({ name, note }, i) => <li key={i}>{name}: {note}</li>)}
      </ul>
    </div>
  );
}

function Included({ contents }: { contents: CollectionPreview["contents"] }) {
  const kinds = [...new Set(contents.map((c) => c.kind))];
  return (
    <>
      {kinds.map((kind) => (
        <div key={kind}>
          <div className={styles.label}>{KIND_TITLES[kind] ?? kind}</div>
          <ul className={styles.lines}>
            {contents.filter((c) => c.kind === kind).map((c) => (
              <li key={c.id}>
                {c.name}
                {c.used_by.length > 0 && <span className={styles.muted}> Used by {c.used_by.join(", ")}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </>
  );
}

/** What a device is called when a project has to say which one it is, and the
 *  zones that need no question. */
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
        <div className={styles.label}>What to call the {device.driver_name || device.driver} when asking which device it is</div>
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
