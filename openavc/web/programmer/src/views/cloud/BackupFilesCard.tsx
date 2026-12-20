import { useEffect, useState } from "react";
import * as api from "../../api/restClient";
import { parseApiError } from "../../api/errors";
import { Toggle } from "../settings/settingsControls";

/**
 * Whether OpenAVC Cloud's backups of this system include its project files
 * beside the project file: scripts, images, audio, custom controls, themes,
 * and the drivers and plugins the project uses. On unless someone turns it
 * off here. Shown on a paired system whose cloud takes them, or while it is
 * off, so it can be turned back on.
 */

const cardStyle: React.CSSProperties = {
  background: "var(--bg-surface)",
  border: "1px solid var(--border-color)",
  borderRadius: "var(--border-radius)",
  padding: "var(--space-lg)",
  marginBottom: "var(--space-lg)",
};
const headingStyle: React.CSSProperties = {
  fontSize: "var(--font-size-base)",
  fontWeight: 600,
  marginBottom: "var(--space-md)",
};
const textStyle: React.CSSProperties = {
  fontSize: "var(--font-size-sm)",
  color: "var(--text-secondary)",
  lineHeight: 1.5,
  marginBottom: "var(--space-md)",
};

const SWITCH_LABEL = "Include project files in cloud backups";

function statusSentence(included: boolean): string {
  if (included) {
    return "Included. Cloud backups hold the project's scripts, images, audio, custom controls, "
      + "themes, and the drivers and plugins it uses, so a system restored from a backup gets them back.";
  }
  return "Left out. Cloud backups hold the project file only. A system restored from a backup "
    + "needs these files brought over another way, such as an Export from this Programmer.";
}

export function BackupFilesCard({ paired = true }: { paired?: boolean }) {
  return paired ? <PairedBackupFilesCard /> : null;
}

function PairedBackupFilesCard() {
  const [status, setStatus] = useState<api.BackupFilesStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        setStatus(await api.getBackupFiles());
      } catch (e) {
        setError(parseApiError(e));
      }
    };
    void load();
  }, []);

  const change = async (included: boolean) => {
    setBusy(true);
    setError(null);
    try {
      setStatus(await api.setBackupFiles(included));
    } catch (e) {
      setError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  if (!status || !(status.cloud_takes_them || !status.included)) return null;
  return (
    <div style={cardStyle}>
      <h3 style={headingStyle}>Project Files in Cloud Backups</h3>
      <p style={textStyle}>{statusSentence(status.included)}</p>
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", opacity: busy ? 0.5 : 1 }}>
        <Toggle checked={status.included} label={SWITCH_LABEL}
          onChange={(included) => { if (!busy) void change(included); }} />
        <span style={{ fontSize: "var(--font-size-sm)" }}>{SWITCH_LABEL}</span>
      </div>
      {error && (
        <p role="alert" style={{ ...textStyle, color: "var(--color-error)", marginTop: "var(--space-md)", marginBottom: 0 }}>
          {error}
        </p>
      )}
    </div>
  );
}
