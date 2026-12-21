/**
 * The Updates view's Rollback card: the version a rollback goes back to, what
 * happens to the projects, and what does not work on that version.
 */
import { RotateCcw } from "lucide-react";
import type { UpdateStatus } from "../api/systemClient";
import { semverLt } from "./updatesHelpers";
import { cardStyle, secondaryBtn, sectionTitle } from "./updatesStyles";

/** The release that added sub-pages, Web Page elements and condition values
 *  that start with `$` (another key's value). A project saved since opens on an
 *  older version with them kept, but they do not work there. */
const SUBPAGES_RELEASE = "0.42.0";

/** The line the card adds when the previous version is older than
 *  SUBPAGES_RELEASE; null when it is not, or is not a version. */
export function rollbackFeatureLine(status: Pick<UpdateStatus, "rollback_version">): string | null {
  const version = status.rollback_version;
  if (!version || !semverLt(version, SUBPAGES_RELEASE)) return null;
  return (
    `v${version} has no sub-pages, Web Page elements or condition values that start with $. ` +
    "They stay in your projects but do not work until you update again."
  );
}

const noteStyle = { fontSize: 12, color: "var(--text-muted)", marginTop: 2 } as const;

export function RollbackSection({
  status,
  disabled,
  onRollback,
}: {
  status: UpdateStatus;
  disabled: boolean;
  onRollback: () => void;
}) {
  const featureLine = rollbackFeatureLine(status);
  return (
    <div style={{ marginBottom: "var(--space-xl)" }}>
      <h3 style={sectionTitle}>Rollback</h3>
      <div style={{ ...cardStyle, display: "flex", alignItems: "center", justifyContent: "space-between", gap: "var(--space-lg)" }}>
        <div>
          <div style={{ fontSize: "var(--font-size-sm)" }}>
            {"Previous version: v" + (status.rollback_version || "unknown")}
          </div>
          <div style={noteStyle}>
            Reverts the application code. Your projects stay as they are, and a copy of the running
            project is kept under Backups. If the previous version cannot open it, it starts on the
            newest backup it can.
          </div>
          {featureLine && <div style={noteStyle}>{featureLine}</div>}
        </div>
        <button style={secondaryBtn} onClick={onRollback} disabled={disabled}>
          <RotateCcw size={14} />
          <span>{"Rollback to v" + (status.rollback_version || "?")}</span>
        </button>
      </div>
    </div>
  );
}
