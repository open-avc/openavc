/** The picture of a collection in a list, read and drawn while it is in view;
 *  a sign of what it is when there is nothing to see. */
import { useEffect, useRef, useState } from "react";
import { FileCode, Zap } from "lucide-react";
import type { CollectionSummary } from "../../api/collectionsClient";
import { useCollectionsStore } from "../../store/collectionsStore";
import { CollectionPicture } from "./CollectionPicture";
import styles from "./collections.module.css";

export function CollectionFace({ collection, height }: { collection: CollectionSummary; height: number }) {
  const { ref, seen } = useSeen();
  const contents = useCollectionsStore((s) => s.contents[collection.version]);
  const drawn = collection.counts.page + collection.counts.control > 0;

  useEffect(() => {
    // Without its picture it still says what it is.
    if (seen && drawn) useCollectionsStore.getState().loadContents(collection).catch(() => undefined);
  }, [seen, drawn, collection]);

  if (!drawn) {
    const Sign = collection.counts.macro > 0 ? Zap : FileCode;
    return <div className={styles.pictureBox} style={{ height: 40 }}><Sign size={18} /></div>;
  }
  return (
    <div ref={ref} className={styles.pictureBox} style={{ minHeight: 40 }}>
      {seen && contents && <CollectionPicture drawing={contents} spans={contents.spans} height={height} />}
    </div>
  );
}

/** Whether it is on screen, or close to it: each picture is a panel of its
 *  own, too much to keep for a long list. */
function useSeen() {
  const ref = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(typeof IntersectionObserver === "undefined");
  useEffect(() => {
    if (!ref.current || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(([entry]) => setSeen(entry.isIntersecting), { rootMargin: "300px" });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return { ref, seen };
}
