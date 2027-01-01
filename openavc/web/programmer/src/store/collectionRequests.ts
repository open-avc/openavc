/**
 * The changes to the project that a collection makes, as this tab asks the
 * server for them: adding one, connecting it, and taking it out again.
 *
 * Each waits for this tab's unsaved edits to be saved, since the server
 * changes the project as saved, and names the revision it is made against, so
 * a project someone else has changed is left alone. One whose answer never
 * came is looked for in the project. When it was made after all, the server is
 * asked again: it answers its last change the same however often it is asked.
 */
import * as api from "../api/collectionsClient";
import type {
  AddedParts, CollectionAdd, CollectionAdded, CollectionAnswers, CollectionConnected, CollectionSummary, KeptChanged, OpenedCollection, PartKind,
  ProjectChanged, TakenOut, TakeOut,
} from "../api/collectionsClient";
import { ApiError, apiErrorCode, noAnswerCame, parseApiError } from "../api/errors";
import type { ProjectConfig } from "../api/types";
import { useCollectionsStore } from "./collectionsStore";
import { useProjectStore } from "./projectStore";
import { saveNow } from "./saveState";
import { dropStaleHistory } from "./staleHistory";
import { showError } from "./toastStore";

const project = () => useProjectStore.getState().project;

/** The waits before asking again when no answer came. */
const ASK_AGAIN_MS = [500, 2000];

export class Unsaved extends Error {}

/** One change to ask for. */
interface Change<T> {
  /** What is on screen while it is made. */
  doing: string;
  ask: (etag: string | null) => Promise<T>;
  /** Whether the project here holds it all the same, after `refusal`. `lost`
   *  says an answer did not come, so that it may have been made. */
  made: (refusal: unknown, lost: boolean) => boolean;
  /** Its answer as far as the project here tells, when the server no longer says. */
  asMade: () => T;
}

/** Make a change on the project as saved, with everything here saved first
 *  and nothing to be edited until it is done. */
async function change<T extends ProjectChanged>(one: Change<T>): Promise<T> {
  useCollectionsStore.setState({ busy: one.doing });
  try {
    if (!(await saveNow())) throw new Unsaved();
    const answer = await alone(one);
    for (const part of answer.not_running) showError(part.detail);
    return answer;
  } finally {
    useCollectionsStore.setState({ busy: null });
  }
}

const UNANSWERED = "The system did not answer for a moment, so changes made before this can no longer be undone.";

/** Make a change, and drop the undo history when somebody else's came with it
 *  into the project it left. */
async function alone<T extends ProjectChanged>({ ask, made, asMade }: Change<T>): Promise<T> {
  const before = project();
  const asking = new Asking(ask);
  let left: string | null = null;
  try {
    const answer = await useProjectStore.getState().changeOnServer((etag) => asking.send(etag)).catch((e) => {
      if (!made(e, asking.lost)) throw e;
      return ask(useProjectStore.getState().etag).catch(asMade);
    });
    left = answer.revision;
    return answer;
  } finally {
    const { project: after, revision } = useProjectStore.getState();
    if (after !== before && revision !== left) dropStaleHistory(before, null, asking.lost ? UNANSWERED : undefined);
  }
}

/** Asks, and asks again when nothing came back: the server answers the same
 *  the second time. */
class Asking<T> {
  /** An answer did not come. */
  lost = false;

  constructor(private readonly ask: (etag: string | null) => Promise<T>) {}

  async send(etag: string | null): Promise<T> {
    for (const wait of ASK_AGAIN_MS) {
      const answer = await this.once(etag);
      if (answer !== NOTHING) return answer as T;
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
    return this.ask(etag);
  }

  private async once(etag: string | null): Promise<T | typeof NOTHING> {
    try {
      return await this.ask(etag);
    } catch (e) {
      if (!noAnswerCame(e)) throw e;
      this.lost = true;
      return NOTHING;
    }
  }
}

const NOTHING = Symbol("no answer");

/** Why a change did not happen. `nothing` is what was left undone. */
export function why(e: unknown, nothing: string): string {
  if (e instanceof Unsaved) return `Your last change is not saved yet, so ${nothing}. Save it, then try again.`;
  if (apiErrorCode(e) === "conflict") return `The project was just changed somewhere else, so ${nothing}. Try again.`;
  return parseApiError(e);
}

/** What one add left in the project, as the project held here says; undefined
 *  when it is not in it. */
const inProject = (id: string) => project()?.added_collections?.find((one) => one.id === id);
type InProject = NonNullable<ReturnType<typeof inProject>>;

// --- Each of them ---

export const sendAdd = ({ id, name }: CollectionSummary, add: CollectionAdd): Promise<CollectionAdded> => change({
  doing: `Adding ${name}`,
  ask: (etag) => api.addCollectionToProject(id, add, etag),
  made: () => !!inProject(add.id),
  asMade: () => ({ ...asParts(inProject(add.id)!), connected: null, is_apart: false, no_room: [] }),
});

/** What an add brought; what is left to do is on the Collections tab. */
function asParts({ id, name, parts }: InProject): AddedParts & ProjectChanged {
  const ids = Object.fromEntries(Object.entries(parts).map(([kind, held]) => [kind as PartKind, Object.keys(held)]));
  return { id, name, parts: ids, waiting: [], problems: [], to_check: [], can_connect: false, not_running: [], revision: "" };
}

export function sendConnect(id: string, name: string, answers: CollectionAnswers): Promise<CollectionConnected> {
  return change({
    doing: `Connecting ${name}`,
    ask: (etag) => api.connectAddedCollection(id, answers, etag),
    made: (_refusal, lost) => lost && isConnected(id, answers),
    asMade: () => ({ ...asParts(inProject(id)!), connected: answers, undo: "" }),
  });
}

/** List everything its device has in a matrix. Listed already, it is not on the list any more. */
export const sendListAll = (id: string, name: string, control: string): Promise<api.ListedAll> => change({
  doing: `Updating ${name}`,
  ask: (etag) => api.listAllInCollection(id, control, etag),
  made: () => false,
  asMade: () => ({ ...asParts(inProject(id)!), undo: "" }),
});

/** Undo connecting one or taking one out, by the name that change has. */
export const sendUndo = (made: string, name: string): Promise<ProjectChanged> => change({
  doing: `Undoing the change to ${name}`,
  ask: (etag) => api.undoCollectionChange(made, etag),
  made: () => false,
  asMade: () => ({ not_running: [], revision: "" }),
});

/** Once is as good as twice: what is off the list stays off. */
export const sendChecked = (id: string, name: string, checked: api.Checked): Promise<ProjectChanged> => change({
  doing: `Updating ${name}`,
  ask: (etag) => api.checkedAddedCollection(id, checked, etag),
  made: () => false,
  asMade: () => ({ not_running: [], revision: "" }),
});

/** Whether nothing that was chosen is still waiting. */
function isConnected(id: string, answers: CollectionAnswers): boolean {
  const waiting = inProject(id)?.waiting;
  return !!waiting && !Object.entries(answers).some(([key, chosen]) => chosen && key in waiting);
}

export const sendTakeOut = (id: string, name: string, changed: boolean) =>
  out(id, `Taking out ${name}`, (etag) => api.takeOutAddedCollection(id, changed, etag));

/** Keep one that is open as it is, which takes it out too. */
export const sendKeep = (id: string, name: string, how: api.KeepHow): Promise<KeptChanged> =>
  out(id, `Saving ${name}`, (etag) => api.keepChangedCollection(id, how, etag));

/** Put one in the project to be changed. One that is open is open, whoever opened it. */
export function sendOpen({ id, name, version }: CollectionSummary, as: string): Promise<OpenedCollection> {
  const open = () => project()?.added_collections?.find((one) => one.editing?.id === id);
  return change({
    doing: `Opening ${name}`,
    ask: (etag) => api.openCollection(id, { id: as, version }, etag),
    made: () => !!open(),
    asMade: () => ({ id: open()!.id, page: open()!.editing!.page, not_running: [], revision: "" }),
  });
}

/** One that is no longer in the project is out, whoever took it out. */
function out(
  id: string, doing: string, ask: (etag: string | null) => Promise<TakenOut>,
): Promise<TakenOut> {
  let came: InProject | undefined;
  return change({
    doing,
    ask: (etag) => {
      came ??= inProject(id);
      return ask(etag);
    },
    made: (refusal) => !inProject(id) && (!!came || isNotThere(refusal)),
    asMade: () => ({ goes: [], stays: stillHere(came), changed: 0, undo: "", not_running: [], revision: "" }),
  });
}

const isNotThere = (e: unknown) => e instanceof ApiError && e.status === 404;

/** The parts of one that are in the project after it was taken out. */
function stillHere(came: InProject | undefined): TakeOut["stays"] {
  return Object.entries(came?.parts ?? {}).flatMap(([kind, held]) => (
    Object.keys(held).map((id) => nameOf(kind, id)).filter((name) => name !== null)
      .map((name) => ({ kind: kind as PartKind, name, why: "It has been changed, or something else uses it." }))
  ));
}

interface Named {
  id: string;
  name?: string;
  label?: string | null;
  text?: string | null;
}

/** Where the project holds each kind of part. What an image is used by is not known here. */
const HELD: Record<string, (project: ProjectConfig) => Named[]> = {
  control: (p) => p.ui.pages.flatMap((page) => page.elements),
  page: (p) => p.ui.pages,
  macro: (p) => p.macros,
  variable: (p) => p.variables,
  script: (p) => p.scripts.map(({ id }) => ({ id, name: `${id}.py` })),
};

/** What a part is called, or null when the project has none such. */
function nameOf(kind: string, id: string): string | null {
  const now = project();
  const part = now && HELD[kind]?.(now).find((one) => one.id === id);
  return part ? part.label || part.name || part.text || part.id : null;
}
