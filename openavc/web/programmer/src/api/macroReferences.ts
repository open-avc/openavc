/**
 * What still names a macro, asked of the platform before it is deleted: another
 * macro's step or its trigger on this macro's runs, a control that runs it or
 * shows its progress, a custom control whose own code runs it, a plugin's
 * setting, a script.
 *
 * The rule is `openavc/core/macro_references.py`'s, asked over
 * `POST /api/macros/{id}/references` with the macros and UI as they stand
 * here, unsaved; a plugin's settings are saved as they are edited, so the
 * platform reads its own. It is what the AI's `check_references` reports, and
 * only the platform can read the project's scripts and custom controls' files
 * and an installed plugin's layout.
 */
import { request } from "./base";

/** The part of a project the question is about. */
interface HeldProject {
  macros: unknown[];
  ui: unknown;
}

interface Reply {
  references?: { message?: unknown }[];
}

/**
 * Each place that still names `macroId`, as a sentence, in the platform's
 * order. Never throws and never rejects: a failed request answers
 * `undefined`, "not known", which is not the same as "nothing names it".
 */
export async function macroReferences(macroId: string, project: HeldProject): Promise<string[] | undefined> {
  try {
    const reply = await request<Reply>(`/macros/${encodeURIComponent(macroId)}/references`, {
      method: "POST",
      body: JSON.stringify({ macros: project.macros, ui: project.ui }),
    });
    const refs = reply?.references;
    if (!Array.isArray(refs) || !refs.every((ref) => typeof ref?.message === "string")) return undefined;
    return refs.map((ref) => ref.message as string);
  } catch {
    return undefined;
  }
}
