/**
 * THE words the Programmer shows for a catalog confidence level, and how the
 * levels rank. The levels are the driver contract's (`CONFIDENCE_LEVELS`,
 * strongest first); Browse Drivers, the Device Audit's driver picker and its
 * Report step all read them here. The audit's summary page says the same
 * words (`openavc/audit/confidence.py` `LEVEL_WORDS`).
 */
import { CONFIDENCE_LEVELS } from "../../api/types";
import type { ConfidenceLevel } from "../../api/types";

export const CONFIDENCE_WORDS: Record<ConfidenceLevel, string> = {
  full: "Full support",
  partial: "Partial support",
  untested: "Untested",
};

/** How strong a level is: higher for a stronger one, 0 for a value that is
 *  not a level. */
export function confidenceRank(level: string | null | undefined): number {
  const at = (CONFIDENCE_LEVELS as readonly string[]).indexOf(level ?? "");
  return at < 0 ? 0 : CONFIDENCE_LEVELS.length - at;
}
