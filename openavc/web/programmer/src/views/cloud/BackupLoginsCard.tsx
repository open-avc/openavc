import { useCallback, useEffect, useId, useState } from "react";
import * as api from "../../api/restClient";
import { parseApiError } from "../../api/errors";
import { passphraseProblem, sealedDay } from "../projectLoginDialogs";
import { RestoredLoginsPrompt } from "../../components/shared/RestoredLoginsWatcher";

/**
 * Whether OpenAVC Cloud's backups of this system include its logins (devices',
 * plugins', the Inter-System key and the values saved in macro steps and
 * controls), sealed with a passphrase set here. The cloud stores them sealed
 * and cannot open them; a replacement system restored from a backup asks for
 * the passphrase and gets every login back. While a restored backup's logins
 * wait for it, the card offers that prompt in place of a new passphrase.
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
const labelStyle: React.CSSProperties = {
  display: "block",
  fontSize: "var(--font-size-sm)",
  color: "var(--text-secondary)",
  marginBottom: "var(--space-xs)",
};
const inputStyle: React.CSSProperties = {
  padding: "6px 10px",
  fontSize: "var(--font-size-sm)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  color: "var(--text-primary)",
  width: "100%",
  boxSizing: "border-box",
  marginBottom: "var(--space-md)",
};
const btnStyle: React.CSSProperties = {
  padding: "6px 16px",
  fontSize: "var(--font-size-sm)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--accent-bg)",
  color: "#fff",
  cursor: "pointer",
  fontWeight: 500,
};
const quietBtnStyle: React.CSSProperties = {
  ...btnStyle,
  background: "transparent",
  color: "var(--text-primary)",
};

function statusSentence(status: api.BackupLoginsStatus): string {
  if (status.restored_sealed_at) {
    return `A restored backup's logins, sealed on ${sealedDay(status.restored_sealed_at)}, wait for their passphrase. The right one restores them and includes logins in cloud backups with it.`;
  }
  if (status.included) {
    const since = status.set_at ? `, set on ${sealedDay(status.set_at)}` : "";
    return `Included. Cloud backups hold this system's logins sealed with a passphrase${since}. OpenAVC Cloud can't open them.`;
  }
  if (status.project_holds_logins) {
    return "Not included. A system restored from a cloud backup asks for each login again. Set a backup passphrase so a replacement system restores with its logins.";
  }
  return "Not included. This project has no logins saved on this system yet.";
}

/** The passphrase typed twice, and what pressing its button does. */
function PassphraseForm({
  label,
  busy,
  onSave,
  onCancel,
}: {
  label: string;
  busy: boolean;
  onSave: (passphrase: string) => void;
  onCancel?: () => void;
}) {
  const id = useId();
  const [passphrase, setPassphrase] = useState("");
  const [again, setAgain] = useState("");
  const problem = passphraseProblem(passphrase, again);
  return (
    <div>
      <p style={textStyle}>
        Anyone restoring a backup onto another system needs this passphrase. A forgotten passphrase
        can't be recovered, so keep it with the system's records.
      </p>
      <label htmlFor={`${id}-one`} style={labelStyle}>Passphrase</label>
      <input id={`${id}-one`} type="password" autoComplete="new-password" style={inputStyle}
        value={passphrase} onChange={(e) => setPassphrase(e.target.value)} />
      <label htmlFor={`${id}-two`} style={labelStyle}>Passphrase again</label>
      <input id={`${id}-two`} type="password" autoComplete="new-password" style={inputStyle}
        value={again} onChange={(e) => setAgain(e.target.value)} />
      {passphrase !== "" && problem && <p style={textStyle}>{problem}</p>}
      <div style={{ display: "flex", gap: "var(--space-sm)" }}>
        <button style={{ ...btnStyle, opacity: busy || problem ? 0.5 : 1 }}
          disabled={busy || problem !== null} onClick={() => onSave(passphrase)}>
          {busy ? "Saving..." : label}
        </button>
        {onCancel && <button style={quietBtnStyle} onClick={onCancel} disabled={busy}>Cancel</button>}
      </div>
    </div>
  );
}

/** Shown on a paired system whose cloud takes sealed logins. */
export function BackupLoginsCard({ paired = true }: { paired?: boolean }) {
  return paired ? <PairedBackupLoginsCard /> : null;
}

function PairedBackupLoginsCard() {
  const [status, setStatus] = useState<api.BackupLoginsStatus | null>(null);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setStatus(await api.getBackupLogins());
    } catch (e) {
      setError(parseApiError(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  const act = async (run: () => Promise<api.BackupLoginsStatus>, done: string) => {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      setStatus(await run());
      setEditing(false);
      setNote(done);
    } catch (e) {
      setError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  if (!status || !shown(status)) return null;
  return (
    <div style={cardStyle}>
      <h3 style={headingStyle}>Logins in Cloud Backups</h3>
      <p style={textStyle}>{statusSentence(status)}</p>
      <CardActions
        status={status}
        editing={editing}
        busy={busy}
        onEdit={setEditing}
        onInclude={(passphrase) => void act(() => api.includeBackupLogins(passphrase), status.included
          ? "New passphrase saved. Backups already in OpenAVC Cloud keep the passphrase they were sealed with."
          : "Cloud backups include logins from the next backup.")}
        onLeaveOut={() => void act(api.leaveOutBackupLogins,
          "Logins are left out from the next backup. Backups already in OpenAVC Cloud keep the logins they hold until they age out.")}
        onRestored={() => void load()}
      />
      <Message text={note} role="status" />
      <Message text={error} role="alert" />
    </div>
  );
}

/** A cloud that does not take sealed logins would make the switch do
 *  nothing; one already on can still be turned off, and a restored backup's
 *  logins can still be brought in. */
function shown(status: api.BackupLoginsStatus): boolean {
  return status.cloud_takes_them || status.included || status.restored_sealed_at !== null;
}

/** Enter passphrase, opening the restored backup's prompt; Later closes it. */
function WaitingLogins({ sealedAt, onDone }: { sealedAt: string; onDone: () => void }) {
  const [asking, setAsking] = useState(false);
  return (
    <>
      <button style={btnStyle} onClick={() => setAsking(true)}>Enter passphrase</button>
      {asking && (
        <RestoredLoginsPrompt
          sealedAt={sealedAt}
          onLater={() => setAsking(false)}
          onDone={() => {
            setAsking(false);
            onDone();
          }}
        />
      )}
    </>
  );
}

/** A restored backup's waiting logins first; then the passphrase form while
 *  one is wanted, else Change and Stop once on. */
function CardActions({ status, editing, busy, onEdit, onInclude, onLeaveOut, onRestored }: {
  status: api.BackupLoginsStatus;
  editing: boolean;
  busy: boolean;
  onEdit: (editing: boolean) => void;
  onInclude: (passphrase: string) => void;
  onLeaveOut: () => void;
  onRestored: () => void;
}) {
  if (status.restored_sealed_at) {
    return <WaitingLogins sealedAt={status.restored_sealed_at} onDone={onRestored} />;
  }
  const asking = editing || (!status.included && status.project_holds_logins);
  if (asking) {
    return (
      <PassphraseForm
        label={status.included ? "Save passphrase" : "Include logins"}
        busy={busy}
        onSave={onInclude}
        onCancel={status.included ? () => onEdit(false) : undefined}
      />
    );
  }
  if (!status.included) return null;
  return (
    <div style={{ display: "flex", gap: "var(--space-sm)" }}>
      <button style={quietBtnStyle} onClick={() => onEdit(true)} disabled={busy}>Change passphrase</button>
      <button style={quietBtnStyle} disabled={busy} onClick={onLeaveOut}>Stop including logins</button>
    </div>
  );
}

function Message({ text, role }: { text: string | null; role: "status" | "alert" }) {
  if (!text) return null;
  const color = role === "alert" ? "var(--color-error)" : textStyle.color;
  return <p role={role} style={{ ...textStyle, color, marginTop: "var(--space-md)", marginBottom: 0 }}>{text}</p>;
}
