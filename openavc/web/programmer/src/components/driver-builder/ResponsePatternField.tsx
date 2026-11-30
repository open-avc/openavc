import { IssueList } from "./IssueList";
import type { ValidationIssue } from "./validateDriver";

interface ResponsePatternFieldProps {
  value: string;
  onChange: (pattern: string) => void;
  /** The platform's issues placed at this pattern (`responseRuleIssues`). */
  issues: ValidationIssue[];
}

/** The Responses editor's field label. */
export const fieldLabelStyle = {
  display: "block",
  fontSize: "var(--font-size-sm)",
  color: "var(--text-secondary)",
  marginBottom: "var(--space-xs)",
} as const;

/** A text reply rule's Regex Pattern box. It is marked only by what the
 *  platform's check says about the pattern, never by the browser's own
 *  regular expressions. */
export function ResponsePatternField({ value, onChange, issues }: ResponsePatternFieldProps) {
  const refused = issues.some((issue) => issue.severity === "error");
  return (
    <>
      <label style={fieldLabelStyle}>Regex Pattern</label>
      <input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="e.g., In(\d+) All"
        aria-invalid={refused || undefined}
        style={{
          width: "100%",
          fontFamily: "var(--font-mono)",
          fontSize: "var(--font-size-sm)",
          borderColor: refused ? "var(--color-error, #f44336)" : undefined,
        }}
      />
      {issues.length > 0 && (
        <div style={{ marginTop: 2 }}>
          <IssueList issues={issues} compact />
        </div>
      )}
    </>
  );
}
