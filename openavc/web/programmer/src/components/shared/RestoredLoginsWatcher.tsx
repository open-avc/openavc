import { useEffect, useState } from "react";
import * as api from "../../api/restClient";
import { useProjectStore } from "../../store/projectStore";
import { showLastingWarning, showSuccess } from "../../store/toastStore";
import { SealedLoginsDialog, sealedDay } from "../../views/projectLoginDialogs";
import { waitingSentence } from "../../views/devices/deviceLogins";

/**
 * A backup restored from OpenAVC Cloud that brought its logins sealed with a
 * passphrase: asks for it on whatever page is open, once someone is signed
 * in, and again whenever the project changes (a restore from the portal can
 * arrive while the Programmer is open). The right passphrase restores the
 * logins and turns on including them in cloud backups with it; Skip leaves
 * them out, and what waited for them keeps asking for its login.
 */
export function RestoredLoginsWatcher() {
  const revision = useProjectStore((s) => s.revision);
  const [sealedAt, setSealedAt] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.getBackupLogins()
      .then((status) => {
        if (!cancelled) setSealedAt(status.restored_sealed_at);
      })
      .catch(() => {
        /* asked again at the next project change */
      });
    return () => {
      cancelled = true;
    };
  }, [revision]);

  if (!sealedAt) return null;
  return (
    <SealedLoginsDialog
      intro={`This backup includes logins, sealed on ${sealedDay(sealedAt)}. Enter its passphrase to restore them, or skip.`}
      open={async (passphrase) => {
        const answer = await api.openRestoredLogins(passphrase);
        showSuccess("Logins restored. Cloud backups of this system now include logins, sealed with this passphrase.");
        const still = waitingSentence(answer);
        if (still) showLastingWarning(still);
      }}
      skip={async () => {
        await api.skipRestoredLogins();
      }}
      onDone={() => setSealedAt(null)}
    />
  );
}
