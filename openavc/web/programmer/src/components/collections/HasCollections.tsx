/** On a driver in Browse Community: the collections that come with it. */
import type { CSSProperties } from "react";
import { Package } from "lucide-react";
import styles from "./collections.module.css";

export function HasCollections({ names = [], style }: { names?: string[]; style?: CSSProperties }) {
  if (names.length === 0) return null;
  return (
    <div className={`${styles.muted} ${styles.row}`} style={style} title="Ready-made controls and pages for this driver, on the UI Builder's Collections tab once it is installed">
      <Package size={12} style={{ flexShrink: 0 }} /> Comes with {names.length === 1 ? "a collection" : `${names.length} collections`}: {names.join(", ")}
    </div>
  );
}
