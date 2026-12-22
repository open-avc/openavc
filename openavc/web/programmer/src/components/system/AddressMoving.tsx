import { ExternalLink } from "lucide-react";
import { inRemoteSession } from "../../api/auth";
import { useHostAddressStore, type AddressMove } from "../../store/hostAddressStore";
import { newProgrammerUrl } from "./useIpv4Change";

function whatToDo({ minutes }: AddressMove, remote: boolean): string {
  if (minutes === null) return remote ? "Remote Access comes back if the device can reach the internet there." : "";
  if (remote) {
    return `If this page does not come back, open the system again from OpenAVC Cloud. If nobody opens the Programmer within ${minutes} minutes, the device goes back to its previous settings.`;
  }
  return `Open the Programmer there to keep the address. If nobody does within ${minutes} minutes, the device goes back to its previous settings.`;
}

/** Under an interface whose address is changing: where the device is going,
 *  and what keeps it there. Gone once the outcome is heard. */
export function AddressMoving({ device }: { device: string }) {
  const move = useHostAddressStore((s) => s.moving);
  // The same address as this page's: nothing to open, and the page itself
  // hears the outcome.
  if (!move || move.device !== device || move.ip === window.location.hostname) return null;
  const remote = inRemoteSession();
  return (
    <div
      role="status"
      data-testid="address-moving"
      style={{
        marginTop: "var(--space-md)", padding: "var(--space-md)",
        borderRadius: "var(--border-radius)", border: "1px solid var(--border-color)",
        borderLeft: "3px solid var(--accent)", background: "var(--bg-surface)",
        fontSize: "var(--font-size-sm)", color: "var(--text-primary)",
      }}
    >
      <p style={{ marginBottom: remote ? 0 : "var(--space-sm)" }}>
        {device} is changing to {move.ip}. {whatToDo(move, remote)}
      </p>
      {!remote && (
        <a
          href={newProgrammerUrl(move.ip)}
          style={{ display: "inline-flex", alignItems: "center", gap: "var(--space-xs)", color: "var(--accent)" }}
        >
          <ExternalLink size={14} /> Open the Programmer at {move.ip}
        </a>
      )}
    </div>
  );
}
