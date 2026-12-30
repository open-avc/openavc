import { useEffect, useRef } from "react";
import { Copy, Clipboard, Trash2, CopyPlus, ArrowUpToLine, ArrowDownToLine, Globe, Save, Undo2 } from "lucide-react";
import { LAYER } from "../shared/layers";

interface ContextMenuProps {
  x: number;
  y: number;
  elementId: string;
  isMaster?: boolean;
  multiSelectCount?: number;
  onClose: () => void;
  onDuplicate: (elementId: string) => void;
  onDelete: (elementId: string) => void;
  onDeleteAll?: () => void;
  onDuplicateAll?: () => void;
  onCopy: (elementIds: string[]) => void;
  onPaste: () => void;
  /** Save the control, or the selection, to use in any project. */
  onSaveCollection: (elementId: string) => void;
  onBringToFront: (elementId: string) => void;
  onSendToBack: (elementId: string) => void;
  onPromoteToMaster?: (elementId: string) => void;
  onDemoteFromMaster?: (elementId: string) => void;
  onDeleteMaster?: (elementId: string) => void;
  /** Why Make Master Element is not offered here; unset offers it. */
  promoteRefusal?: string;
  hasClipboard: boolean;
}

/** One row of the menu. */
interface MenuItem {
  label: string;
  icon: React.ReactNode;
  shortcut?: string;
  /** What the row does; the menu closes after it. */
  act: () => void;
  disabled?: boolean;
  title?: string;
  danger?: boolean;
  separator?: boolean;
}

/** The rows for a master element. */
function masterItems(p: ContextMenuProps): MenuItem[] {
  return [
    { label: "Move to Page", icon: <Undo2 size={14} />, act: () => p.onDemoteFromMaster?.(p.elementId) },
    { label: "Delete Master", icon: <Trash2 size={14} />, act: () => p.onDeleteMaster?.(p.elementId), danger: true },
  ];
}

/** The rows for a selection of `count` controls. */
function selectionItems(p: ContextMenuProps, count: number): MenuItem[] {
  return [
    { label: `Duplicate All (${count})`, icon: <CopyPlus size={14} />, act: () => p.onDuplicateAll?.() },
    { label: `Copy All (${count})`, icon: <Copy size={14} />, shortcut: "Ctrl+C", act: () => p.onCopy([p.elementId]) },
    { label: "Paste", icon: <Clipboard size={14} />, shortcut: "Ctrl+V", act: p.onPaste, disabled: !p.hasClipboard },
    { label: `Save as Collection (${count})`, icon: <Save size={14} />, act: () => p.onSaveCollection(p.elementId) },
    {
      label: `Delete All (${count})`, icon: <Trash2 size={14} />, shortcut: "Del",
      act: () => p.onDeleteAll?.(), danger: true,
    },
  ];
}

/** The rows for one control. */
function controlItems(p: ContextMenuProps): MenuItem[] {
  const id = p.elementId;
  return [
    { label: "Duplicate", icon: <CopyPlus size={14} />, shortcut: "Ctrl+D", act: () => p.onDuplicate(id) },
    { label: "Copy", icon: <Copy size={14} />, shortcut: "Ctrl+C", act: () => p.onCopy([id]) },
    { label: "Paste", icon: <Clipboard size={14} />, shortcut: "Ctrl+V", act: p.onPaste, disabled: !p.hasClipboard },
    { label: "Bring to Front", icon: <ArrowUpToLine size={14} />, act: () => p.onBringToFront(id) },
    { label: "Send to Back", icon: <ArrowDownToLine size={14} />, act: () => p.onSendToBack(id) },
    { label: "Save as Collection", icon: <Save size={14} />, act: () => p.onSaveCollection(id) },
    {
      label: "Make Master Element", icon: <Globe size={14} />, act: () => p.onPromoteToMaster?.(id),
      disabled: !!p.promoteRefusal, title: p.promoteRefusal, separator: true,
    },
    { label: "Delete", icon: <Trash2 size={14} />, shortcut: "Del", act: () => p.onDelete(id), danger: true },
  ];
}

/** The rows the menu shows: a master's, a selection's while several are selected, else one control's. */
function menuItems(p: ContextMenuProps): MenuItem[] {
  if (p.isMaster) return masterItems(p);
  const count = p.multiSelectCount ?? 0;
  return count > 1 ? selectionItems(p, count) : controlItems(p);
}

export function ContextMenu(props: ContextMenuProps) {
  const { x, y, onClose } = props;
  const ref = useRef<HTMLDivElement>(null);

  // Clamp menu position to viewport on mount
  useEffect(() => {
    if (ref.current) {
      const rect = ref.current.getBoundingClientRect();
      if (rect.right > window.innerWidth) {
        ref.current.style.left = `${Math.max(0, window.innerWidth - rect.width - 8)}px`;
      }
      if (rect.bottom > window.innerHeight) {
        ref.current.style.top = `${Math.max(0, window.innerHeight - rect.height - 8)}px`;
      }
    }
  }, [x, y]);

  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        onClose();
      }
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("mousedown", handleClick);
    document.addEventListener("keydown", handleKey);
    return () => {
      document.removeEventListener("mousedown", handleClick);
      document.removeEventListener("keydown", handleKey);
    };
  }, [onClose]);

  const items = menuItems(props);

  return (
    <div
      ref={ref}
      style={{
        position: "fixed",
        left: x,
        top: y,
        zIndex: LAYER.popover,
        background: "var(--bg-elevated)",
        border: "1px solid var(--border-color)",
        borderRadius: "var(--border-radius)",
        boxShadow: "var(--shadow-lg)",
        padding: "var(--space-xs)",
        minWidth: 180,
      }}
    >
      {items.map((item, i) => (
        <div key={i} title={item.title}>
        {item.separator && (
          <div style={{ borderTop: "1px solid var(--border-color)", margin: "4px 0" }} />
        )}
        <button
          onClick={() => { item.act(); onClose(); }}
          disabled={item.disabled}
          style={{
            display: "flex",
            alignItems: "center",
            gap: "var(--space-sm)",
            width: "100%",
            padding: "6px 10px",
            borderRadius: 4,
            fontSize: "var(--font-size-sm)",
            color: item.danger
              ? "var(--color-error)"
              : item.disabled
                ? "var(--text-muted)"
                : "var(--text-primary)",
            textAlign: "left",
            cursor: item.disabled ? "default" : "pointer",
            opacity: item.disabled ? 0.5 : 1,
          }}
          onMouseEnter={(e) => {
            if (!item.disabled) {
              (e.currentTarget as HTMLElement).style.background =
                "var(--bg-hover)";
            }
          }}
          onMouseLeave={(e) => {
            (e.currentTarget as HTMLElement).style.background = "transparent";
          }}
        >
          <span style={{ display: "flex", opacity: 0.7 }}>{item.icon}</span>
          <span style={{ flex: 1 }}>{item.label}</span>
          {item.shortcut && (
            <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
              {item.shortcut}
            </span>
          )}
        </button>
        </div>
      ))}
    </div>
  );
}
