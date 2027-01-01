/**
 * The searchable dropdown shell: a collapsed trigger, an anchored panel with a
 * search box at the top, a scrolling list of rows, and an optional pinned
 * footer.
 *
 * The state-key picker and the device-property picker were two independent
 * copies of exactly this — same open/search state, same close-on-outside-click,
 * same focus-the-search-box-on-open, same search header over a grouped
 * scrollable list, and five of the six style constants byte-identical between
 * them. What legitimately differs is only what goes IN the list: one lists
 * every namespace in live state and can create a variable inline, the other
 * lists one device's driver schema and its child entities. So the shell is
 * shared and the rows stay with their picker, which is why `children` is a
 * function of the search text rather than a plain node.
 *
 * Positioning, the viewport clamp and the close rules all come from
 * `useAnchoredPanel`, which the three dropdowns without a search box share too.
 */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { CSSProperties, KeyboardEvent, ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { useAnchoredPanel, type AnchoredPanel } from "./AnchoredPanel";

export interface SearchableDropdownProps {
  /** What the collapsed trigger reads. */
  display: ReactNode;
  /** Nothing chosen yet — the trigger text goes muted. */
  empty?: boolean;
  searchPlaceholder: string;
  /** The rows, given the live search text and a `close` for when one is picked. */
  children: (ctx: { search: string; close: () => void }) => ReactNode;
  /** Pinned inside the panel below the scrolling list (an inline create form). */
  footer?: (ctx: { close: () => void }) => ReactNode;
  /** Reset caller-owned panel state as the panel closes. */
  onClose?: () => void;
  /** Open as it is first drawn, for one that replaced the box being typed in. */
  openAtFirst?: boolean;
  /**
   * Controlled search text. Omit and the dropdown owns it, which is all the
   * two grouped pickers need. A picker that also drives a keyboard highlight
   * has to reset that highlight the moment the text changes, and it cannot do
   * that from inside `children` -- that runs during THIS component's render, so
   * a setState there is an update to a different component mid-render. Owning
   * the text moves the reset into an ordinary event handler.
   */
  search?: string;
  onSearchChange?: (text: string) => void;
  /** Keys typed in the search box, for a caller that draws a highlight.
   *  Escape is handled here first and never forwarded. */
  onSearchKeyDown?: (e: KeyboardEvent<HTMLInputElement>, close: () => void) => void;
  /** Tab closes the panel and moves on, as it does a native list: for a panel
   *  with nothing in it that Tab has to reach. */
  tabCloses?: boolean;
  /** Told when the panel opens and closes, for work a picker defers until then. */
  onOpenChange?: (open: boolean) => void;
  /** An icon to open it by in place of the words, for a row with no room for
   *  them: what it is said to be, and lit while something is chosen. */
  icon?: { face: ReactNode; title: string };
  /** Style for the outer container. */
  style?: CSSProperties;
  /** Set as `data-testid` on the collapsed trigger. */
  testId?: string;
}

/** Open the panel as the dropdown is first drawn, once, when asked to: before
 *  the next key, which is for its search box. */
function useOpenAtFirst(wanted: boolean | undefined, openPanel: () => void) {
  useLayoutEffect(() => {
    if (wanted) openPanel();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

/** Close the list on the keys that do. Answers whether this was one of them. */
function closedBy(e: KeyboardEvent, panel: AnchoredPanel<HTMLButtonElement>, tabCloses?: boolean): boolean {
  if (e.key === "Escape") {
    // It stops there: these panels open inside dialogs whose Modal listens for
    // Escape on `document`, and one keypress must not both close the list and
    // dismiss the dialog behind it.
    e.stopPropagation();
    panel.close();
    return true;
  }
  if (e.key === "Tab" && tabCloses) {
    // The key goes on from the button: the search box goes with the list.
    panel.triggerRef.current?.focus();
    panel.close();
    return true;
  }
  return false;
}

/** What opens the panel: the choice in words, or an icon in a row with no room for them. */
function Trigger({ panel, display, empty, icon, testId }: {
  panel: AnchoredPanel<HTMLButtonElement>;
} & Pick<SearchableDropdownProps, "display" | "empty" | "icon" | "testId">) {
  const chosen = icon ? "var(--accent)" : "var(--text-primary)";
  return (
    <button
      ref={panel.triggerRef}
      type="button"
      data-testid={testId}
      onClick={panel.toggle}
      title={icon?.title}
      aria-label={icon?.title}
      style={{ ...(icon ? iconTriggerStyle : triggerStyle), color: empty ? "var(--text-muted)" : chosen }}
    >
      {icon ? icon.face : (
        <>
          <span style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", textAlign: "left" }}>
            {display}
          </span>
          <ChevronDown size={14} style={{ flexShrink: 0, opacity: 0.5 }} />
        </>
      )}
    </button>
  );
}

export function SearchableDropdown({
  display,
  empty = false,
  searchPlaceholder,
  children,
  footer,
  onClose,
  openAtFirst,
  onOpenChange,
  search: controlledSearch,
  onSearchChange,
  onSearchKeyDown,
  tabCloses,
  icon,
  style,
  testId,
}: SearchableDropdownProps) {
  const [uncontrolledSearch, setUncontrolledSearch] = useState("");
  const search = controlledSearch ?? uncontrolledSearch;
  const setSearch = (text: string) => {
    setUncontrolledSearch(text);
    onSearchChange?.(text);
  };
  const searchRef = useRef<HTMLInputElement>(null);
  const onOpenChangeRef = useRef(onOpenChange);
  onOpenChangeRef.current = onOpenChange;

  const panel = useAnchoredPanel<HTMLButtonElement>({
    onClose: () => {
      setSearch("");
      onClose?.();
    },
  });

  useOpenAtFirst(openAtFirst, panel.openPanel);

  useLayoutEffect(() => {
    if (panel.open) searchRef.current?.focus();
  }, [panel.open]);

  useEffect(() => {
    onOpenChangeRef.current?.(panel.open);
    // Told once per transition; a changing callback identity must not re-run it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [panel.open]);

  return (
    <div ref={panel.containerRef} style={{ position: "relative", ...style }}>
      <Trigger panel={panel} display={display} empty={empty} icon={icon} testId={testId} />

      {panel.open && (
        <div
          style={{
            ...panel.panelStyle,
            display: "flex",
            flexDirection: "column",
            background: "var(--bg-elevated)",
            border: "1px solid var(--border-color)",
            borderRadius: "var(--border-radius)",
            boxShadow: "var(--shadow-lg)",
          }}
        >
          <div style={{ padding: "6px 8px", borderBottom: "1px solid var(--border-color)" }}>
            <input
              ref={searchRef}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (!closedBy(e, panel, tabCloses)) onSearchKeyDown?.(e, panel.close);
              }}
              placeholder={searchPlaceholder}
              style={searchInputStyle}
            />
          </div>

          <div style={{ flex: 1, minHeight: 0, overflowY: "auto" }}>
            {children({ search, close: panel.close })}
          </div>

          {footer?.({ close: panel.close })}
        </div>
      )}
    </div>
  );
}

/* ── Row styles, shared by everything that fills one of these lists ── */

/** One row. `gap` is the caller's, because only one of the two lists wants it. */
export const dropdownRowStyle: CSSProperties = {
  display: "flex",
  alignItems: "center",
  padding: "4px 8px 4px 16px",
  cursor: "pointer",
  fontSize: "var(--font-size-sm)",
  transition: "background 0.1s",
};

export const dropdownGroupHeaderStyle: CSSProperties = {
  padding: "6px 8px 2px",
  fontSize: 11,
  color: "var(--text-muted)",
  display: "flex",
  alignItems: "baseline",
  flexWrap: "wrap",
};

export const dropdownTypeBadgeStyle: CSSProperties = {
  fontSize: 10,
  padding: "0 4px",
  borderRadius: 3,
  background: "var(--bg-hover)",
  color: "var(--text-muted)",
};

export const dropdownEmptyHintStyle: CSSProperties = {
  padding: "12px 8px",
  fontSize: 12,
  color: "var(--text-muted)",
  fontStyle: "italic",
  textAlign: "center",
};

const triggerStyle: CSSProperties = {
  width: "100%",
  padding: "4px 8px",
  fontSize: "var(--font-size-sm)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  cursor: "pointer",
  display: "flex",
  alignItems: "center",
  gap: 4,
};

const iconTriggerStyle: CSSProperties = { display: "flex", padding: 4, cursor: "pointer" };

const searchInputStyle: CSSProperties = {
  width: "100%",
  padding: "4px 6px",
  fontSize: "var(--font-size-sm)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  color: "var(--text-primary)",
};
