/**
 * A macro's own Overlap: what a start does while the macro is already
 * running, whatever starts it. Its words and its blank are the project
 * schema's, from the generated table (projectValues.gen.ts); only the word a
 * person reads for each is written here. A word this version doesn't know
 * shows as the one the macro runs as, and the blank is stored as no value.
 */
import { HelpCircle } from "lucide-react";
import { PROJECT_VALUES } from "../../api/projectValues.gen";
import { stepWord } from "../../api/projectValues";
import type { MacroConfig } from "../../api/types";

const OVERLAP = PROJECT_VALUES.MacroConfig.overlap;

export const MACRO_OVERLAP_LABELS: Record<(typeof OVERLAP.words)[number], string> = {
  allow: "Allow",
  skip: "Skip",
  queue: "Queue",
};

export function MacroOverlap({
  macro,
  onUpdate,
}: {
  macro: MacroConfig;
  onUpdate: (macro: MacroConfig) => void;
}) {
  return (
    <label style={{ fontSize: 11, color: "var(--text-muted)", display: "flex", alignItems: "center", gap: 4 }}>
      Overlap:
      <span title="What happens when this macro is fired again while it's still running, from any source (trigger, script, button, REST, AI, or another macro). Allow: run concurrently (default). Skip: ignore the new run while one is in progress. Queue: wait for the running one to finish, then run. A trigger can still add its own overlap rule; the stricter of the two applies.">
        <HelpCircle size={11} style={{ opacity: 0.5 }} />
      </span>
      <select
        value={stepWord(OVERLAP, macro.overlap)}
        onChange={(e) => onUpdate({
          ...macro,
          overlap: e.target.value === OVERLAP.default ? undefined : (e.target.value as MacroConfig["overlap"]),
        })}
        title="How concurrent re-runs of this macro are handled, from every entry point."
        style={{
          padding: "1px 4px",
          fontSize: 11,
          background: "var(--bg-primary)",
          border: "1px solid var(--border-color)",
          borderRadius: 3,
          color: "var(--text-primary)",
        }}
      >
        {Object.entries(MACRO_OVERLAP_LABELS).map(([word, label]) => (
          <option key={word} value={word}>{label}</option>
        ))}
      </select>
    </label>
  );
}
