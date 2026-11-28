/**
 * Starting the audit's network check, from the first step and again from the
 * network step. A refusal (a project device at the address is not paused,
 * say) is kept in the audit store, so the network step shows it beside its
 * Start button and the check can run once it is fixed.
 */
import * as audit from "../../../api/auditClient";
import { parseApiError } from "../../../api/errors";
import { useAuditStore } from "../../../store/auditStore";

export async function startCheck(sessionId: string): Promise<void> {
  const store = useAuditStore.getState();
  store.setCheckRefusal("");
  try {
    const { session } = await audit.startNetworkCheck(sessionId);
    store.setSession(session);
  } catch (e) {
    store.setCheckRefusal(parseApiError(e));
  }
}
