import { useState } from "react";
import { inRemoteSession } from "../../api/auth";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import { newProgrammerUrl, type Ipv4Question } from "./useIpv4Change";

const line: React.CSSProperties = { marginBottom: "var(--space-sm)" };

/** Where the Programmer is found after the change. */
function WhereNext({ address, live }: { address: string; live: boolean }) {
  if (inRemoteSession()) {
    return (
      <p style={line}>
        If this changes the address this device uses for the internet, Remote
        Access drops for a few minutes. If this page does not come back, open
        the system again from OpenAVC Cloud.
      </p>
    );
  }
  return (
    <p style={line}>
      If this changes the address you are connected through, the
      Programmer becomes unreachable here.
      {address && (
        <> Reconnect at <code>{newProgrammerUrl(address)}</code>{" "}
        {live ? "after about 10 seconds." : "after it restarts (about a minute)."}</>
      )}
    </p>
  );
}

/** "Change network settings on eth0?": what the change does to this page, and
 *  what the device does if nobody can reach it afterwards. */
export function Ipv4ChangeDialog({ device, live, question, onCancel, onConfirm }: {
  device: string;
  /** Applied at once, not by restarting the device. */
  live: boolean;
  question: Ipv4Question;
  onCancel: () => void;
  onConfirm: (keepAnyway: boolean) => void;
}) {
  const [keepAnyway, setKeepAnyway] = useState(false);
  const { settings, warnings, minutes } = question;
  return (
    <ConfirmDialog
      title={`Change network settings on ${device}?`}
      destructive
      confirmLabel="Apply"
      onCancel={onCancel}
      onConfirm={() => onConfirm(keepAnyway)}
      message={
        <div>
          {warnings.map((w) => <p key={w} style={line}>⚠ {w}</p>)}
          <WhereNext address={settings.method === "manual" ? (settings.address ?? "") : ""} live={live} />
          <p style={line}>
            {live
              ? "If the new settings fail to activate, the previous configuration is restored automatically."
              : "The device restarts to apply the change. If the new settings are wrong, fix them from the device's own screen."}
          </p>
          {minutes !== null && (
            <>
              <p style={line}>
                {keepAnyway
                  ? "The new address stays, even if nobody can reach the device there."
                  : `If nobody opens the Programmer ${inRemoteSession() ? "again" : "at the new address"} within ${minutes} minutes, the device goes back to its current settings.`}
              </p>
              <label style={{ display: "flex", alignItems: "flex-start", gap: "var(--space-sm)", cursor: "pointer" }}>
                <input type="checkbox" checked={keepAnyway} onChange={(e) => setKeepAnyway(e.target.checked)} />
                <span>Keep the new address anyway. Use this to set the device up for another network.</span>
              </label>
            </>
          )}
        </div>
      }
    />
  );
}
