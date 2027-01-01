/**
 * The scrolling area the canvas is drawn in, and the page's box in it. The box
 * takes the room the page has at this zoom, so the page is in the middle
 * however small it is drawn, and all of it can be scrolled to.
 *
 * What opens the Builder to show a page asks for all of it to be in view
 * (`showWholePage`): the zoom then comes down until it is, and never goes up.
 */
import { useLayoutEffect, useRef, type ReactNode, type RefObject } from "react";
import { useUIBuilderStore } from "../../store/uiBuilderStore";
import type { ScreenSize } from "./canvasScreen";

export interface CanvasFrameProps {
  /** The size the page is drawn at, before the zoom. */
  box: ScreenSize;
  zoom: number;
  /** It opens over other pages, and looks like it. */
  isOverlay: boolean;
  children: ReactNode;
}

export function CanvasFrame({ box, zoom, isOverlay, children }: CanvasFrameProps) {
  const area = useRef<HTMLDivElement>(null);
  useWholePage(area, box);
  return (
    <div
      ref={area}
      style={{
        flex: 1,
        overflow: "auto",
        background: "var(--bg-base)",
        padding: "var(--space-lg)",
      }}
    >
      <div style={{ width: box.width * zoom, height: box.height * zoom, margin: "auto" }}>
        <div
          style={{
            width: box.width,
            height: box.height,
            transform: `scale(${zoom})`,
            transformOrigin: "top left",
            position: "relative",
            borderRadius: isOverlay ? "12px" : "8px",
            boxShadow: isOverlay
              ? "0 8px 32px rgba(0,0,0,0.6), 0 0 0 1px rgba(255,255,255,0.1)"
              : "0 4px 24px rgba(0,0,0,0.5)",
          }}
        >
          {children}
        </div>
      </div>
    </div>
  );
}

function useWholePage(area: RefObject<HTMLDivElement | null>, { width, height }: ScreenSize) {
  const asked = useUIBuilderStore((s) => s.wholePageAsked);
  useLayoutEffect(() => {
    if (!asked || !area.current) return;
    useUIBuilderStore.setState({ wholePageAsked: false });
    const { zoom, setZoom } = useUIBuilderStore.getState();
    const room = roomIn(area.current);
    const whole = Math.floor(Math.min(room.width / width, room.height / height) * 100) / 100;
    if (whole > 0 && whole < zoom) setZoom(whole);
  }, [asked, area, width, height]);
}

/** What is left of it inside its padding. */
function roomIn(el: HTMLElement): ScreenSize {
  const { paddingLeft, paddingRight, paddingTop, paddingBottom } = getComputedStyle(el);
  const px = (size: string) => parseFloat(size) || 0;
  return {
    width: el.clientWidth - px(paddingLeft) - px(paddingRight),
    height: el.clientHeight - px(paddingTop) - px(paddingBottom),
  };
}
