/**
 * Follow a press until the pointer lets go. Every pointer move runs `apply`
 * with the travel since the press; pressing or letting go of Alt or Shift runs
 * it again at the last position, because they change the answer and the
 * pointer may not twitch. Letting go ends the gesture through `finish`; all
 * else that ends it does so through `cancel`, each once the listeners are
 * gone: Escape, the browser taking the pointer over, a release that was never
 * heard, and the canvas unmounting, which calls what `endRef` holds until then.
 *
 * A release is not heard when the pointer lets go outside the window. What
 * tells of it is the pointer moving with no button held, or the next press
 * anywhere (a second finger's too), heard on its way down to what was pressed,
 * before that starts a gesture of its own.
 */
export function followPointer(
  from: { x: number; y: number },
  gesture: {
    apply: (ev: PointerEvent | KeyboardEvent, dx: number, dy: number) => void;
    finish: () => void;
    cancel: () => void;
  },
  endRef: { current: (() => void) | null },
): void {
  let lastEvent: PointerEvent | null = null;
  const onMove = (ev: PointerEvent) => {
    if (ev.buttons === 0) {
      abandon();
      return;
    }
    lastEvent = ev;
    gesture.apply(ev, ev.clientX - from.x, ev.clientY - from.y);
  };
  const end = () => {
    document.removeEventListener("pointermove", onMove);
    document.removeEventListener("pointerup", onUp);
    document.removeEventListener("pointercancel", abandon);
    document.removeEventListener("pointerdown", abandon, true);
    document.removeEventListener("keydown", onKey);
    // keyup too — a leaked keyup handler re-runs the snap math after the
    // commit, so releasing Alt after the drop visibly re-snapped the
    // element while the store kept the bypassed position.
    document.removeEventListener("keyup", onKey);
    endRef.current = null;
  };
  const onUp = () => {
    end();
    gesture.finish();
  };
  const abandon = () => {
    end();
    gesture.cancel();
  };
  const onKey = (ev: KeyboardEvent) => {
    if (ev.key === "Escape") {
      abandon();
      return;
    }
    if ((ev.key === "Alt" || ev.key === "Shift") && lastEvent) {
      gesture.apply(ev, lastEvent.clientX - from.x, lastEvent.clientY - from.y);
    }
  };
  endRef.current = abandon;
  document.addEventListener("pointermove", onMove);
  document.addEventListener("pointerup", onUp);
  document.addEventListener("pointercancel", abandon);
  document.addEventListener("pointerdown", abandon, true);
  document.addEventListener("keydown", onKey);
  document.addEventListener("keyup", onKey);
}
