import { useEffect, useState } from "react";
import * as api from "../../api/restClient";
import { WentBackBanner } from "./WentBackBanner";

/**
 * Keeps a change of who can connect, and says so once.
 *
 * When a change in Settings > Network > Accept connections from cut off the
 * browser making it, the server goes back to the previous choice after ten
 * minutes unless the Programmer is opened through the new one. Opening the
 * Programmer is what confirms it, so this asks the server on every page load,
 * whichever view is showing. The server answers with "Kept: ..." once after a
 * confirmation, or "Went back to ..." once after the deadline passed.
 */

type ConfirmAnswer = { kept: string | null; went_back: string | null };

// One call per page load: the component can mount again (signing in after a
// session ends) and the answer is handed over only once. A failed call (the
// session ended before it landed) is asked again on the next mount.
let confirmed: Promise<ConfirmAnswer> | null = null;

export function confirmOnLoad(): Promise<ConfirmAnswer> {
  if (!confirmed) {
    confirmed = api.confirmListen().catch((err) => {
      confirmed = null;
      throw err;
    });
  }
  return confirmed;
}

/** Tests only: forget this page load's call. */
export function resetConfirmOnLoad(): void {
  confirmed = null;
}

export function ListenNotice() {
  const [answer, setAnswer] = useState<ConfirmAnswer | null>(null);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    confirmOnLoad().then(setAnswer).catch(() => {});
  }, []);

  if (!answer || dismissed) return null;
  const message = answer.went_back || answer.kept;
  if (!message) return null;
  return (
    <WentBackBanner
      message={message}
      wentBack={!!answer.went_back}
      testId="listen-notice"
      onDismiss={() => setDismissed(true)}
    />
  );
}
