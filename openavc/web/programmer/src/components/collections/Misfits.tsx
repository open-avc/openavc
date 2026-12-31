/** Says that a collection in a driver does something the driver does not have any more. */
import type { CollectionSummary } from "../../api/collectionsClient";
import styles from "./collections.module.css";

export function Misfits({ collection: { misfits } }: { collection: CollectionSummary }) {
  if (misfits.length === 0) return null;
  return (
    <details className={styles.misfits}>
      <summary>Part of this does not work with the driver any more</summary>
      <ul className={styles.lines}>{misfits.map(({ name, note }) => <li key={`${name} ${note}`}>{name}: {note}</li>)}</ul>
    </details>
  );
}
