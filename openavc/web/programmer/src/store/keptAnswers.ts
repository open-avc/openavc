/**
 * What has been picked in the windows of collection questions, kept in this
 * browser: a page that is loaded again has it, and so has the next project the
 * same collection is added to.
 */
import type { Draft } from "./collectionAnswers";

const KEY = "openavc_collection_answers";
/** The most windows remembered, the last ones used. */
const MOST = 30;

export type Drafts = Record<string, Draft>;

export function readAnswers(): Drafts {
  try {
    const held: unknown = JSON.parse(localStorage.getItem(KEY) ?? "{}");
    return Object.fromEntries(Object.entries(held ?? {}).filter(([, draft]) => isDraft(draft)));
  } catch {
    return {};
  }
}

/** Keep them, the window used last at the end. */
export function keepAnswers(drafts: Drafts): Drafts {
  const kept = Object.fromEntries(Object.entries(drafts).slice(-MOST));
  try {
    localStorage.setItem(KEY, JSON.stringify(kept));
  } catch {
    // No room, or not allowed: they last as long as the page does.
  }
  return kept;
}

const isMap = (value: unknown): value is object => typeof value === "object" && value !== null;

function isDraft(value: unknown): value is Draft {
  return isMap(value) && ["answers", "byDevice", "byMake"].every((part) => isMap((value as Record<string, unknown>)[part]));
}
