import type { ReactNode } from "react";
import { AlertTriangle } from "lucide-react";
import type { UpdateStatus } from "../api/restClient";
import { cardStyle } from "./updatesStyles";

/** True when a card below takes the place of "You're up to date". */
export function hasUpdateWarning(status: UpdateStatus | null): boolean {
  return !!status?.deferred_version || !!status?.last_update_version;
}

function WarningCard({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div style={{ ...cardStyle, marginBottom: "var(--space-xl)", borderColor: "var(--color-warning)", display: "flex", alignItems: "center", gap: "var(--space-md)" }}>
      <AlertTriangle size={20} style={{ color: "var(--color-warning)", flexShrink: 0 }} />
      <div>
        <div style={{ fontWeight: 500, fontSize: "var(--font-size-sm)" }}>{title}</div>
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>{children}</div>
      </div>
    </div>
  );
}

/** Why an update the helper (or the Windows installer) set aside is not installed, and what happens next. */
function deferredSentence(status: UpdateStatus | null): string {
  const attempts = status?.deferred_attempts ?? 0;
  const reason = status?.deferred_reason ?? "";
  if (!status?.deferred_final) {
    return "The last attempt stopped because it " + reason + ". It will try again the next time this system restarts.";
  }
  const stopped = attempts > 1 ? "It has stopped " + attempts + " times, most recently because it " : "It stopped because it ";
  return stopped + reason + ". Nothing will try again on its own, so install it again once that is sorted out.";
}

/** The files the start kept because they were changed on this system, each
 *  with OpenAVC's version saved beside it as <path>.new, listed until that
 *  .new is deleted. */
function KeptFilesCard({ paths }: { paths: string[] }) {
  const title = paths.length === 1
    ? "A file changed on this system was kept"
    : paths.length + " files changed on this system were kept";
  return (
    <WarningCard title={title}>
      {"This system goes on using " + (paths.length === 1 ? "it" : "them") + ". OpenAVC's version of " + (paths.length === 1 ? "it" : "each") + " is saved beside it, with .new added to the name: compare the two, copy across what you need, then delete the .new file to clear this notice."}
      {paths.map((path) => (
        <div key={path} style={{ fontFamily: "var(--font-mono)", marginTop: 2 }}>{path}</div>
      ))}
    </WarningCard>
  );
}

/**
 * The cards that say this system is not running what was meant to be
 * installed, and the files an update left as someone changed them.
 * Everything else on the Updates page reads healthy in each case.
 */
export function UpdateWarnings({ status, currentVersion }: { status: UpdateStatus | null; currentVersion: string }) {
  // An update the pre-start helper could not apply. The install still works,
  // so without this the box looks fine while running the version somebody
  // was trying to leave.
  const deferredVersion = status?.deferred_version ?? "";
  // Something other than an update put an older version on this system.
  const lastUpdateVersion = status?.last_update_version ?? "";
  // Files outside the code an update did not replace, because someone changed
  // them here (a Raspberry Pi's launcher or rules, a Mac's launch settings).
  const kept = status?.kept_host_files ?? [];
  return (
    <>
      {!!deferredVersion && (
        <WarningCard title={"Update to v" + deferredVersion + " has not been installed"}>
          {deferredSentence(status)}
        </WarningCard>
      )}
      {!!lastUpdateVersion && (
        <WarningCard title={"This system is running v" + currentVersion + ", but its last update installed v" + lastUpdateVersion}>
          Something other than an update installed the older version, such as an older installer run by hand. If that was not intended, check for updates and install the latest. This notice clears after the next update.
        </WarningCard>
      )}
      {kept.length > 0 && <KeptFilesCard paths={kept} />}
    </>
  );
}
