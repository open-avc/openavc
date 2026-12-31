/** On a driver in Browse Community: the collections that come with it, to get when it is installed without them. */
import type { CSSProperties } from "react";
import { Package } from "lucide-react";
import type { CommunityDriver } from "../../api/types";
import { GetButton, useToGet } from "./GetCollections";
import styles from "./collections.module.css";

export function HasCollections({ driver, style }: { driver: CommunityDriver; style?: CSSProperties }) {
  const names = driver.collections ?? [];
  return names.length > 0 ? <ComesWith id={driver.id} names={names} style={style} /> : null;
}

function ComesWith({ id, names, style }: { id: string; names: string[]; style?: CSSProperties }) {
  const offer = useToGet().get(id);
  return (
    <div className={`${styles.muted} ${styles.oneRow}`} style={style} title="Ready-made controls and pages for this driver, on the UI Builder's Collections tab once it is installed">
      <Package size={12} style={{ flexShrink: 0 }} />
      <span>
        Comes with {names.length === 1 ? "a collection" : `${names.length} collections`}: {names.join(", ")}
        {offer && <> <GetButton offer={offer} isLink /></>}
      </span>
    </div>
  );
}
