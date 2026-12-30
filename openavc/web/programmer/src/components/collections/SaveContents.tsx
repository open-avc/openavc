/**
 * What saving a collection takes along, in the Save window: what else could
 * come, what stays behind, and, opened by whoever wants it, everything
 * included and what each device is asked for as.
 */
import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { CollectionPreview, CollectionSave, PickedParts, UsedChildren, UsedDevice } from "../../api/collectionsClient";
import { KIND_TITLES, childWords } from "./words";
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
  const { preview, also } = props;
  const [open, setOpen] = useState(false);
  const Arrow = open ? ChevronDown : ChevronRight;
  const more = preview.contents.length + preview.devices.length > 0;
  return (
    <div className={styles.scroll}>
      <Offers {...props} />
      {preview.left_out.length > 0 && <LeftOut {...props} />}
      {more && (
        <div className={styles.stack}>
          <button type="button" className={`${styles.link} ${styles.row}`} onClick={() => setOpen(!open)} aria-expanded={open}>
            <Arrow size={14} /> What comes along
          </button>
          {open && <Included contents={preview.contents} />}
          {open && preview.devices.map((device) => <DeviceWording key={device.id} device={device} {...props} />)}
        </div>
      )}
      {also.length === 0 && !more && <div className={styles.muted}>Nothing else is needed.</div>}
    </div>
  );
}

/** What could come too, as boxes to tick. One already ticked is in the preview
 *  and no longer offered, so it keeps its box here. */
function Offers({ preview, also, onAlso }: SaveContentsProps) {
  const [ticked, setTicked] = useState<CollectionPreview["offers"]>([]);
  const isTaken = (kind: string, id: string) => also.some(([k, i]) => k === kind && i === id);
  const offers = [
    ...ticked.filter((offer) => isTaken(offer.kind, offer.id)),
    ...preview.offers.filter((offer) => !isTaken(offer.kind, offer.id)),
  ];
  if (offers.length === 0) return null;

  const tick = (offer: CollectionPreview["offers"][number]) => {
    const taken = isTaken(offer.kind, offer.id);
    setTicked(taken ? ticked.filter((t) => t !== offer) : [...ticked, offer]);
    onAlso(taken ? also.filter(([k, i]) => k !== offer.kind || i !== offer.id) : [...also, [offer.kind, offer.id]]);
  };
  return (
    <div className={styles.stack}>
      <div className={styles.heading}>Bring these too?</div>
      {offers.map((offer) => (
        <label key={`${offer.kind}:${offer.id}`} className={styles.check}>
          <input type="checkbox" checked={isTaken(offer.kind, offer.id)} onChange={() => tick(offer)} />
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
        <div className={styles.label}>Ask for this device as ({device.driver_name || device.driver})</div>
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
            checked={children.fixed || always.includes(children.type)}
            disabled={children.fixed}
            onChange={() => keep(children.type)}
          />
          <span>{alwaysWords(children)}</span>
        </label>
      ))}
    </div>
  );
}

function alwaysWords({ type, names }: UsedChildren): string {
  return `Always use ${childWords(type)} ${names.join(", ")}, without asking`;
}
