/**
 * The picture of a collection: the real panel, drawing it small, cut to the
 * controls when it is only controls. It takes no pointer, so what it is on can
 * be clicked and dragged.
 */
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type { CollectionDrawing, CollectionHolds } from "../../api/collectionsClient";
import { useProjectStore } from "../../store/projectStore";
import { useChosenScreen } from "../ui-builder/canvasScreen";
import { usePanelFrame } from "../ui-builder/usePanelFrame";
import { pictureOf, pictureScale, type Picture } from "./picture";
import styles from "./collections.module.css";

export interface CollectionPictureProps {
  drawing: CollectionDrawing;
  spans: CollectionHolds["spans"];
  /** The most it may be, in px. */
  height: number;
}

export function CollectionPicture({ drawing, spans, height }: CollectionPictureProps) {
  const source = useProjectStore((s) => s.project);
  const chosen = useChosenScreen();
  // The project's look at the time: one kept in step with every edit would
  // redraw each picture on every key typed.
  const settings = source?.ui.settings;
  const picture = useMemo(
    () => (source ? pictureOf(drawing, spans, source, chosen) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [drawing, spans, settings, chosen],
  );
  return picture && <Drawn picture={picture} height={height} />;
}

function Drawn({ picture, height }: { picture: Picture; height: number }) {
  const { ref, width } = useWidth();
  const { screen, box, project, pageId, images, themes, demoState } = picture;
  const frame = usePanelFrame({ project, pageId, images, themes, demoState });
  const scale = pictureScale(picture, width, height);
  const at = (percent: number, of: number) => (percent / 100) * of * scale;
  return (
    <div ref={ref} className={styles.picture} inert>
      <div className={styles.cut} style={{ width: at(box.w, screen.width), height: at(box.h, screen.height) }}>
        <iframe
          key={frame.key}
          ref={frame.ref}
          src={frame.src}
          onLoad={frame.onLoad}
          title="Collection picture"
          tabIndex={-1}
          style={{
            width: screen.width,
            height: screen.height,
            transform: `translate(${-at(box.x, screen.width)}px, ${-at(box.y, screen.height)}px) scale(${scale})`,
          }}
        />
      </div>
    </div>
  );
}

/** The width there is to draw in, followed as the panel round it is resized. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(200);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => setWidth(el.clientWidth || 200);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}
