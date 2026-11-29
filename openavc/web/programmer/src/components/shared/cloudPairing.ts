/** How a screen draws the server's pairing state: whether this system is
 *  paired with OpenAVC Cloud, connected, or stopped and why.
 *
 *  The server decides the state and its words (cloud/config.py's
 *  pairing_state, served by /api/cloud/status as `state`, `state_label` and
 *  `state_sentence`). The Cloud Connection page and the Dashboard's Cloud tile
 *  both read it through here, so neither keeps its own test for "paired" or
 *  its own word for a stop. */
import type { CloudStatus } from "../../api/systemClient";

export type CloudTone = "connected" | "faulted" | "unset";

/** Not set up is a choice not yet made, never a fault: grey, not red. */
const NOT_PAIRED_LABEL = "Not set up";

/** Paired: the pair form is hidden and Unpair offered. False until the
 *  server has answered. */
export function cloudPaired(status: CloudStatus | null | undefined): boolean {
  return !!status && status.state !== "not_paired";
}

export function cloudTone(status: CloudStatus | null | undefined): CloudTone {
  if (!cloudPaired(status)) return "unset";
  return status!.state === "connected" ? "connected" : "faulted";
}

/** The short word for the state, as the server words it. */
export function cloudLabel(status: CloudStatus | null | undefined): string {
  return status?.state_label || NOT_PAIRED_LABEL;
}

/** What happened and what to do, when the server has a sentence for it:
 *  a stop's reason and fix, or a connection still being tried. */
export function cloudSentence(status: CloudStatus | null | undefined): string {
  return cloudPaired(status) ? status!.state_sentence || "" : "";
}
