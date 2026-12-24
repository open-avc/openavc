/**
 * The header of one entry in a Driver Builder list: a command, an action, a
 * config field, a device setting or a child type. It shows the entry's id and a
 * muted summary, opens or closes the entry's card, and removes the entry
 * without opening it.
 */
import type { ReactNode } from "react";
import { ChevronDown, ChevronRight, Trash2 } from "lucide-react";

interface EntryRowHeaderProps {
  id: string;
  summary: ReactNode;
  isOpen: boolean;
  onToggle: () => void;
  /** What the remove button does, in words: its tooltip and its accessible name. */
  removeLabel: string;
  onRemove: () => void;
  testId?: string;
}

export function EntryRowHeader({
  id, summary, isOpen, onToggle, removeLabel, onRemove, testId,
}: EntryRowHeaderProps) {
  return (
    <button
      data-testid={testId}
      onClick={onToggle}
      style={{
        display: "flex",
        alignItems: "center",
        width: "100%",
        padding: "var(--space-sm) var(--space-md)",
        gap: "var(--space-sm)",
        textAlign: "left",
      }}
    >
      {isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      <span style={{ flex: 1, fontFamily: "var(--font-mono)", fontSize: "var(--font-size-sm)" }}>{id}</span>
      <span style={{ color: "var(--text-muted)", fontSize: "11px" }}>{summary}</span>
      <button
        title={removeLabel}
        onClick={(e) => {
          e.stopPropagation();
          onRemove();
        }}
        style={{ padding: "2px", color: "var(--text-muted)" }}
      >
        <Trash2 size={14} />
      </button>
    </button>
  );
}
