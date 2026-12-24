/** How a screen draws the server's pairing state: whether this system is
 *  paired with OpenAVC Cloud, connecting, connected, or not, and why.
 *
 *  The server decides the state and its words (cloud/config.py's
 *  pairing_state, served by /api/cloud/status as `state`, `state_label` and
 *  `state_sentence`). The Cloud Connection page and the Dashboard's Cloud tile
 *  both read it through here, so neither keeps its own test for "paired" or
 *  its own word for a stop. */
import type { CloudStatus } from "../../api/systemClient";
import { useConnectionStore } from "../../store/connectionStore";

export type CloudTone = "connected" | "connecting" | "faulted" | "unset";

/** Not set up is a choice not yet made, never a fault: grey, not red. A
 *  system the cloud stopped accepting is not paired too, and the server says
 *  why (`state_sentence`): that one is a fault. */
const NOT_PAIRED_LABEL = "Not set up";

/** Paired: the pair form is hidden and Unpair offered. False until the
 *  server has answered. */
export function cloudPaired(status: CloudStatus | null | undefined): boolean {
  return !!status && status.state !== "not_paired";
}

export function cloudTone(status: CloudStatus | null | undefined): CloudTone {
  if (!cloudPaired(status)) return status?.state_sentence ? "faulted" : "unset";
  const { state } = status!;
  return state === "connected" || state === "connecting" ? state : "faulted";
}

/** The short word for the state, as the server words it. */
export function cloudLabel(status: CloudStatus | null | undefined): string {
  return status?.state_label || NOT_PAIRED_LABEL;
}

/** Why nothing is trying to connect, and what fixes it: a stop's sentence,
 *  or why the cloud left this system unpaired. "" otherwise. */
export function cloudStopSentence(status: CloudStatus | null | undefined): string {
  const stoppedOrUnpaired = status?.state === "stopped" || status?.state === "not_paired";
  return stoppedOrUnpaired ? status!.state_sentence || "" : "";
}

/** What is happening or what to do, when the server has a sentence for it:
 *  a stop's reason and fix, a connection being made or tried again, or why a
 *  system is no longer paired. */
export function cloudSentence(status: CloudStatus | null | undefined): string {
  return status?.state_sentence || "";
}

/** Why the connection's last try failed, from the cloud connection's service
 *  record (`system.service.cloud_agent.*`, the Dashboard's Services line),
 *  while it is retrying; "" otherwise. */
export function cloudRetryReason(serviceState: unknown, serviceReason: unknown): string {
  return serviceState === "retrying" && typeof serviceReason === "string" ? serviceReason : "";
}

/** Changes when the cloud connection does: its service record's state and
 *  reason. A screen asks for the pairing state again when it does, so what it
 *  shows does not wait for the screen's own timer. */
export function useCloudConnectionMark(): string {
  return useConnectionStore((s) =>
    `${s.liveState["system.service.cloud_agent.state"] ?? ""}|${s.liveState["system.service.cloud_agent.reason"] ?? ""}`,
  );
}
