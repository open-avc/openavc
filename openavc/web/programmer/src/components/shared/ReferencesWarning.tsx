/** The places in the project that still use what is about to be deleted: the
 *  first five, then how many more. Nothing when there are none. The device
 *  delete and the macro delete show it. */
export function ReferencesWarning({ subject, refs }: { subject: string; refs: string[] }) {
  if (refs.length === 0) return null;
  return (
    <div style={{ marginTop: "var(--space-xs)", padding: "var(--space-sm)", background: "rgba(244,67,54,0.08)", borderRadius: "var(--border-radius)", fontSize: 12, color: "var(--text-secondary)" }}>
      <strong>Warning:</strong> This {subject} is referenced in {refs.length} place(s):
      <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>
        {refs.slice(0, 5).map((r, i) => <li key={i}>{r}</li>)}
        {refs.length > 5 && <li>...and {refs.length - 5} more</li>}
      </ul>
    </div>
  );
}
