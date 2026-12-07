/**
 * A mouse wheel turned over a number box leaves its number alone.
 *
 * A browser steps the value of an `<input type="number">` that has the
 * cursor, one step for each wheel event that lands on it, whether or not the
 * panel under it scrolls as well: every notch while a panel is at its top or
 * bottom, every small step of a trackpad. Someone who typed a port, a delay
 * or a size and then scrolls the panel with the pointer still on that box
 * changes the number with nothing to say so. One listener on the page makes
 * such a box give up the cursor before the browser acts on the wheel: the
 * number stays, the browser scrolls whatever can scroll, as it does anywhere
 * else, and a number still being typed is committed as a click elsewhere
 * commits it.
 *
 * It covers every number box in the document it is started on, including
 * ones added later. A plugin's own page is a document of its own, so a
 * plugin page with number boxes guards them itself. The Simulator's page
 * starts it too, imported from here.
 */

/** Start the guard on `doc`. Returns the function that stops it. */
export function keepNumbersStillOnWheel(doc: Document = document): () => void {
  const onWheel = (event: Event) => {
    const box = event.target;
    if (isNumberBox(box) && box === doc.activeElement) box.blur();
  };
  doc.addEventListener("wheel", onWheel, { capture: true, passive: true });
  return () => doc.removeEventListener("wheel", onWheel, { capture: true });
}

function isNumberBox(target: EventTarget | null): target is HTMLInputElement {
  return (
    target !== null
    && (target as Element).tagName === "INPUT"
    && (target as HTMLInputElement).type === "number"
  );
}
