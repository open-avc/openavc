/**
 * The Dashboard's notices about the project itself, above everything else on
 * the page: what the last boot had to do to get a project (a recovery), and
 * what loading it changed when an earlier release saved it (an update). The
 * figures below either may be describing other settings than the ones whoever
 * is reading this last saved.
 */
import { ArrowRight } from "lucide-react";
import * as api from "../api/restClient";
import { useConnectionStore } from "../store/connectionStore";
import { useNavigationStore } from "../store/navigationStore";
import { recoveryNotice, type RecoveryNotice as RecoveryNoticeCopy } from "./recoveryNotice";
import { NoticeCard } from "./NoticeCard";
import { SettingsNotice } from "./SettingsNotice";
import { UpdateNotice } from "./UpdateNotice";

/** A backup's name in the notice, as the Backups list shows it. */
const BACKUP_NAME_STYLE = {
  display: "block",
  fontSize: 11,
  color: "var(--text-muted)",
  fontFamily: "var(--font-mono)",
  wordBreak: "break-all",
} as const;

/** The settings file's notice, the recovery notice, then the update notice;
 *  each draws nothing when it has nothing to say. */
export function ProjectNotices() {
  const liveState = useConnectionStore((s) => s.liveState);
  const recovery = recoveryNotice(liveState);
  return (
    <>
      <SettingsNotice />
      {recovery.show && <RecoveryNotice notice={recovery} />}
      <UpdateNotice />
    </>
  );
}

/** What a startup recovery left behind, said where somebody will see it.
 *
 *  The recovery itself works. Before this card the only trace was two log
 *  lines, so the integrator whose last edit fell between the backup and the
 *  corrupt save had no way to learn it was gone. The record on the server
 *  survives restarts, and dismissing here is the only thing that clears it.
 */
function RecoveryNotice({ notice }: { notice: RecoveryNoticeCopy }) {
  return (
    <NoticeCard notice={notice} dismiss={api.dismissRecoveryNotice}>
      {!!notice.backupFile && (
        <code style={{ ...BACKUP_NAME_STYLE, marginTop: 6 }}>
          {notice.backupFile}
        </code>
      )}
      {notice.triedFiles.length > 0 && (
        <div style={{ marginTop: 6 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>{notice.triedHeading}</div>
          {notice.triedFiles.map((name) => (
            <code key={name} style={{ ...BACKUP_NAME_STYLE, marginTop: 2 }}>{name}</code>
          ))}
          {!!notice.triedMore && (
            <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>{notice.triedMore}</div>
          )}
        </div>
      )}
      <button
        type="button"
        onClick={() => useNavigationStore.getState().navigateTo("project", { type: "backups", id: "" })}
        style={{
          marginTop: "var(--space-md)",
          display: "inline-flex",
          alignItems: "center",
          gap: 6,
          background: "var(--bg-hover)",
          border: "1px solid var(--border-color)",
          color: "var(--text-primary)",
          borderRadius: "var(--border-radius)",
          padding: "6px 12px",
          cursor: "pointer",
          fontSize: "var(--font-size-sm)",
        }}
      >
        {notice.action}
        <ArrowRight size={13} />
      </button>
    </NoticeCard>
  );
}
