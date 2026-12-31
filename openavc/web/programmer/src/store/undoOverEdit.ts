/**
 * The undo history over a collection that was open to be changed and is closed
 * now. What was changed elsewhere in the project meanwhile can still be
 * undone, and putting that back brings nothing of the collection with it.
 */
import type { ProjectConfig } from "../api/types";
import { SCOPE_SECTIONS, type UndoEntry, type UndoScope } from "./uiBuilderStore.helpers";

type Scope = keyof UndoScope;

/** What closing one took out of the project, by id. */
interface Gone {
  pages: Set<string>;
  macros: Set<string>;
  variables: Set<string>;
  scripts: Set<string>;
  added: Set<string>;
}

/** Each entry of a history as it is once the project went from `open` to
 *  `closed`, or null for one that changed only what is gone. */
export function afterClosing(history: UndoEntry[], open: ProjectConfig, closed: ProjectConfig): (UndoEntry | null)[] {
  const gone = goneFrom(open, closed);
  const then = new Then(open, gone);
  // The last first: each was made in the project as the one after it found it.
  return history.reduceRight<(UndoEntry | null)[]>((after, entry) => [then.before(entry), ...after], []);
}

/** The project as each entry left it, going back through them. */
class Then {
  /** What is known of it, as text; nothing on the other side of a change the server made. */
  private readonly held = new Map<Scope, string>();

  constructor(open: ProjectConfig, private readonly gone: Gone) {
    for (const scope of Object.keys(SCOPE_SECTIONS) as Scope[]) this.held.set(scope, textOf(this.without(scope, SCOPE_SECTIONS[scope](open))));
  }

  /** An entry without what is gone, null when nothing is left of it. */
  before(entry: UndoEntry): UndoEntry | null {
    if (entry.step) return this.beforeStep(entry, entry.step.of);
    const snapshot = Object.fromEntries(scopesOf(entry).map((scope) => [scope, this.without(scope, entry.snapshot[scope])])) as UndoScope;
    const changed = scopesOf(entry).filter((scope) => this.held.get(scope) !== textOf(snapshot[scope]));
    for (const scope of changed) this.held.set(scope, textOf(snapshot[scope]));
    return changed.length > 0 ? { ...entry, snapshot } : null;
  }

  private beforeStep(entry: UndoEntry, of: string): UndoEntry | null {
    this.held.clear();
    return this.gone.added.has(of) ? null : entry;
  }

  private without(scope: Scope, held: unknown): unknown {
    const kept = scope === "pages" || scope === "macros" || scope === "variables" ? notIn(this.gone[scope], held as Item[]) : held;
    return this.gone.scripts.size > 0 ? this.withoutScripts(kept) : kept;
  }

  /** A call that opening the collection put one of its scripts on, as it was. */
  private withoutScripts(held: unknown): unknown {
    return JSON.parse(textOf(held), (key, value) => (key === "script" && this.gone.scripts.has(value) ? undefined : value));
  }
}

interface Item {
  id: string;
}

const scopesOf = (entry: UndoEntry) => Object.keys(entry.snapshot) as Scope[];

const textOf = (held: unknown) => JSON.stringify(held ?? null);

const notIn = (gone: Set<string>, all: Item[] = []) => all.filter(({ id }) => !gone.has(id));

function goneFrom(open: ProjectConfig, closed: ProjectConfig): Gone {
  const gone = (of: (project: ProjectConfig) => Item[] | undefined) => {
    const here = new Set(of(closed)?.map(({ id }) => id));
    return new Set((of(open) ?? []).map(({ id }) => id).filter((id) => !here.has(id)));
  };
  return {
    pages: gone((p) => p.ui.pages), macros: gone((p) => p.macros), variables: gone((p) => p.variables),
    scripts: gone((p) => p.scripts), added: gone((p) => p.added_collections),
  };
}
