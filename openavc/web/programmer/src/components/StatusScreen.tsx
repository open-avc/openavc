import type { ReactNode } from "react";

interface StatusScreenProps {
  /** The sentence that says what happened and what to do. */
  children: ReactNode;
  /** A second, quieter line under it. */
  note?: ReactNode;
}

/** A whole-window message in place of the Programmer, when nothing in the tab
 *  can be used: a Remote Access session that ended, or a page opened at a name
 *  the system does not answer to. */
export function StatusScreen({ children, note }: StatusScreenProps) {
  return (
    <div
      style={{
        height: "100vh",
        width: "100vw",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: "var(--bg-primary, #1a1a2e)",
        color: "var(--text-primary, #fff)",
      }}
    >
      <div
        role="status"
        style={{
          width: 360,
          padding: 32,
          borderRadius: 8,
          background: "var(--bg-secondary, #232342)",
          boxShadow: "0 4px 20px rgba(0,0,0,0.4)",
          textAlign: "center",
        }}
      >
        <h2 style={{ margin: 0, fontSize: 20 }}>OpenAVC Programmer</h2>
        <p style={{ marginTop: 12, marginBottom: 0, fontSize: 14 }}>{children}</p>
        {note && (
          <p style={{ marginTop: 8, marginBottom: 0, fontSize: 13, opacity: 0.8 }}>{note}</p>
        )}
      </div>
    </div>
  );
}
