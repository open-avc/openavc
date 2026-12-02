import type { ReactNode } from "react";

interface ViewContainerProps {
  title: ReactNode;
  actions?: ReactNode;
  /** The content fills the view edge to edge and scrolls itself (a frame). */
  flush?: boolean;
  children: ReactNode;
}

export function ViewContainer({ title, actions, flush = false, children }: ViewContainerProps) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        height: "100%",
        overflow: "hidden",
      }}
    >
      <header
        style={{
          height: "var(--header-height)",
          padding: "0 var(--space-lg)",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          borderBottom: "1px solid var(--border-color)",
          flexShrink: 0,
        }}
      >
        <h1
          style={{
            fontSize: "var(--font-size-lg)",
            fontWeight: 600,
          }}
        >
          {title}
        </h1>
        {actions && <div style={{ display: "flex", gap: "var(--space-sm)" }}>{actions}</div>}
      </header>
      <div
        style={{
          flex: 1,
          minHeight: 0,
          overflow: flush ? "hidden" : "auto",
          padding: flush ? 0 : "var(--space-lg)",
          display: "flex",
          flexDirection: "column",
        }}
      >
        {children}
      </div>
    </div>
  );
}
