// The Discovery tab's styles, shared by its editor and the controls it
// draws from their own files.

export const LABEL: React.CSSProperties = {
  display: "block",
  fontSize: "var(--font-size-sm)",
  fontWeight: 600,
  color: "var(--text-secondary)",
  marginTop: "var(--space-md)",
  marginBottom: "var(--space-xs)",
};
export const HELP: React.CSSProperties = {
  fontSize: 11,
  color: "var(--text-muted)",
  marginTop: "var(--space-xs)",
};
export const ROW: React.CSSProperties = {
  display: "flex",
  gap: "var(--space-xs)",
  alignItems: "center",
  marginBottom: "var(--space-xs)",
};
export const CARD: React.CSSProperties = {
  padding: "var(--space-sm)",
  border: "1px solid var(--border-color)",
  borderRadius: "var(--radius)",
  marginBottom: "var(--space-sm)",
  display: "flex",
  flexDirection: "column",
  gap: "var(--space-xs)",
};
export const ADD: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "var(--space-xs)",
  fontSize: "var(--font-size-sm)",
  color: "var(--accent)",
  padding: "var(--space-xs) 0",
};
export const MONO: React.CSSProperties = {
  flex: 1,
  fontFamily: "var(--font-mono)",
  fontSize: "var(--font-size-sm)",
};
export const FIELD_W: React.CSSProperties = { width: 110 };
/** A checkbox and the words beside it, on one line. */
export const CHECK: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: 4,
  fontSize: 11,
  color: "var(--text-muted)",
};
