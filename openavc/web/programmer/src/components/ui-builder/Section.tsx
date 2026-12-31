/** One heading of the Properties panel, with what is under it. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useShownBindings } from "../../store/shownBindings";

export function Section({
  title,
  of,
  defaultOpen,
  icon,
  highlight,
  children,
}: {
  title: string;
  /** The control these are the actions of, brought into view when they are asked for. */
  of?: string;
  defaultOpen?: boolean;
  icon?: ReactNode;
  highlight?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen ?? true);
  const ref = useRef<HTMLDivElement>(null);
  const isAsked = useShownBindings((s) => s.of !== null && s.of === of);
  useEffect(() => {
    if (!isAsked) return;
    setOpen(true);
    ref.current?.scrollIntoView({ block: "start" });
    useShownBindings.setState({ of: null });
  }, [isAsked]);

  return (
    <div
      ref={ref}
      style={{
        border: `1px solid ${highlight ? "var(--accent)" : "var(--border-color)"}`,
        borderRadius: "var(--border-radius)",
        overflow: "hidden",
      }}
    >
      <button
        onClick={() => setOpen(!open)}
        style={{
          display: "flex",
          alignItems: "center",
          gap: "var(--space-xs)",
          width: "100%",
          padding: "6px 8px",
          fontSize: "var(--font-size-sm)",
          fontWeight: 600,
          background: highlight ? "rgba(138,180,147,0.06)" : "var(--bg-surface)",
          color: "var(--text-primary)",
          textAlign: "left",
        }}
      >
        {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        {icon}
        {title}
      </button>
      {open && (
        <div
          style={{
            padding: "var(--space-sm)",
            background: "var(--bg-elevated)",
          }}
        >
          {children}
        </div>
      )}
    </div>
  );
}
