/**
 * Adding a collection to the project, connecting what it was waiting for and
 * taking it out again: the changes the server makes, as this tab asks for them.
 *
 * Each waits for this tab's unsaved edits to be saved, since the server
 * changes the project as saved, and names the revision it is made against, so
 * a project someone else has changed is left alone. An add is one entry of the
 * UI Builder's history: undo has the server take out what it brought, scripts
 * and images included, and redo has it made again.
 */
import * as api from "../api/collectionsClient";
import type { AddedCollection, CollectionAdd, CollectionAdded, CollectionAnswers, CollectionSummary, NotRunning, TakeOut } from "../api/collectionsClient";
import { newClientId } from "../api/clientId";
import { ApiError, apiErrorCode, isNoAnswerError, parseApiError } from "../api/errors";
import type { ProjectConfig, UIPage } from "../api/types";
import { useCollectionsStore, type CollectionSpot, type PendingAdd } from "./collectionsStore";
import { useNavigationStore } from "./navigationStore";
import { useProjectStore } from "./projectStore";
import { saveNow } from "./saveState";
import { showError, showInfo, useToastStore } from "./toastStore";
import { useUIBuilderStore, type ServerStep, type StepOutcome } from "./uiBuilderStore";
import { repairSelection } from "./uiBuilderStore.helpers";

/** One add as it was asked for, which redo asks for again. */
interface AddRequest {
  collectionId: string;
  name: string;
  add: CollectionAdd;
}

const builder = () => useUIBuilderStore.getState();
const project = () => useProjectStore.getState().project;

/** The waits before asking again when no answer came. */
const ASK_AGAIN_MS = [500, 2000];
const NO_ANSWER_STATUS = new Set([502, 503, 504]);

class Unsaved extends Error {}

/** Ask, and ask again when nothing came back. Only for what the server
 *  answers the same the second time. */
async function asked<T>(ask: () => Promise<T>): Promise<T> {
  for (const wait of ASK_AGAIN_MS) {
    try {
      return await ask();
    } catch (e) {
      if (!isNoAnswerError(e) && !(e instanceof ApiError && NO_ANSWER_STATUS.has(e.status))) throw e;
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
  }
  return ask();
}

/** A change made on the project as saved, with everything here saved first
 *  and nothing to be edited until it is done. */
async function change<T>(doing: string, make: (etag: string | null) => Promise<T>): Promise<T> {
  useCollectionsStore.setState({ busy: doing });
  try {
    if (!(await saveNow())) throw new Unsaved();
    return await useProjectStore.getState().changeOnServer(make);
  } finally {
    useCollectionsStore.setState({ busy: null });
  }
}

/** Why a change did not happen. `nothing` is what was left undone. */
function why(e: unknown, nothing: string): string {
  if (e instanceof Unsaved) return `Your last change is not saved yet, so ${nothing}. Save it, then try again.`;
  if (apiErrorCode(e) === "conflict") return `The project was just changed somewhere else, so ${nothing}. Try again.`;
  return parseApiError(e);
}

function sayNotRunning(parts: NotRunning[]) {
  for (const part of parts) showError(part.detail);
}

// --- Adding ---

/** Add a collection where `spot` says, asking first only what has to be asked. */
export async function addCollection(collection: CollectionSummary, spot: CollectionSpot): Promise<void> {
  useCollectionsStore.setState({ addFailure: null });
  const pending: PendingAdd = { collection, spot, questions: null, failure: null };
  if (collection.unread) useCollectionsStore.setState({ adding: pending });
  else await tryToAdd(pending, {});
}

/** Add it with these answers. A question still open, or a failure, is left on
 *  screen: in the dialog when one is open, else on the Collections tab. */
export async function tryToAdd(pending: PendingAdd, answers: CollectionAnswers): Promise<void> {
  const { collection, spot } = pending;
  const request: AddRequest = {
    collectionId: collection.id,
    name: collection.name,
    add: { ...spot, id: newClientId(), answers, version: collection.version },
  };
  try {
    const added = await sendAdd(request);
    builder().pushStep(stepOf(request), `Add ${collection.name}`);
    useCollectionsStore.setState({ adding: null });
    showWhatCame(added);
  } catch (e) {
    const questions = api.questionsAsked(e);
    if (questions) useCollectionsStore.setState({ adding: { ...pending, questions, failure: null } });
    else failedToAdd(pending, why(e, "nothing was added"));
  }
  if (collection.unread) void useCollectionsStore.getState().load();
}

function failedToAdd(pending: PendingAdd, failure: string) {
  const { adding } = useCollectionsStore.getState();
  useCollectionsStore.setState(adding ? { adding: { ...pending, failure } } : { addFailure: failure });
}

async function sendAdd({ collectionId, name, add }: AddRequest): Promise<CollectionAdded> {
  const added = await change(`Adding ${name}`, (etag) => asked(() => api.addCollectionToProject(collectionId, add, etag)));
  select(added.parts);
  sayNotRunning(added.not_running);
  return added;
}

type Parts = CollectionAdded["parts"];

/** Show what one brought: its page, or its controls, selected, each container
 *  standing for what is in it. */
function select(parts: Parts) {
  const pages = project()?.ui.pages ?? [];
  const came = new Set(parts.control);
  const page = pages.find((p) => parts.control?.length ? p.elements.some((el) => came.has(el.id)) : p.id === parts.page?.[0]);
  if (!page) return;
  if (builder().selectedPageId !== page.id) builder().selectPage(page.id);
  builder().selectElements(outermost(page, came));
}

function outermost(page: UIPage, ids: Set<string>): string[] {
  return page.elements.filter((el) => ids.has(el.id) && !(el.parent && ids.has(el.parent))).map((el) => el.id);
}

/** Say what cannot be seen on the page: a macro or a script that came alone,
 *  and anything not connected yet. */
function showWhatCame({ name, parts, waiting, to_check: toCheck }: CollectionAdded) {
  const { addToast } = useToastStore.getState();
  if (toCheck.length > 0) addToast(toCheck.map((c) => `${c.name}: ${c.note}`).join("\n"), "warning", 12000);
  const elsewhere = notOnAPage(parts);
  if (waiting.length > 0) {
    addToast(`${name} was added. Not connected yet: ${waiting.map((w) => w.name).join(", ")}. Connect it on the Collections tab.`, "warning", 10000);
  } else if (elsewhere) {
    addToast(`${name} was added to ${elsewhere.called}.`, "success", 8000, { label: "Show", run: elsewhere.show });
  }
}

/** The view a macro or a script alone goes to; null for what is on a page. */
function notOnAPage(parts: Parts): { called: string; show: () => void } | null {
  if (parts.control?.length || parts.page?.length) return null;
  const { navigateTo } = useNavigationStore.getState();
  const [macro] = parts.macro ?? [];
  if (macro) return { called: "Macros", show: () => navigateTo("macros", { type: "macro", id: macro }) };
  return { called: "Code", show: () => navigateTo("scripts", { type: "script", id: parts.script?.[0] ?? "" }) };
}

/** Show one that was added before. */
export function showAdded({ parts }: AddedCollection) {
  const elsewhere = notOnAPage(parts);
  if (elsewhere) elsewhere.show();
  else select(parts);
}

// --- Undo and redo ---

/** Each add made here, by its id: what it was asked with, answers given since
 *  included, and its entry in the history. */
const made = new Map<string, { request: AddRequest; step: ServerStep }>();

function stepOf(request: AddRequest): ServerStep {
  const { name, add: { id } } = request;
  const step: ServerStep = {
    back: () => stepped(async () => {
      const { stays } = await sendTakeOut(id, name);
      sayWhatStayed(name, stays);
      return stays.length > 0 ? "part" : "done";
    }, "it is still in the project"),
    again: () => stepped(async () => {
      await sendAdd(made.get(id)!.request);
      return "done";
    }, "nothing was added"),
  };
  made.set(id, { request, step });
  return step;
}

async function stepped(take: () => Promise<StepOutcome>, nothing: string): Promise<StepOutcome> {
  try {
    return await take();
  } catch (e) {
    showError(why(e, nothing));
    return "failed";
  }
}

// --- Taking out ---

async function sendTakeOut(id: string, name: string): Promise<TakeOut> {
  let tries = 0;
  const out = await change(`Taking out ${name}`, (etag) => asked(async () => {
    tries += 1;
    try {
      return await api.takeOutAddedCollection(id, etag);
    } catch (e) {
      // Asked again after no answer, one that is gone was taken out the first time.
      if (tries > 1 && e instanceof ApiError && e.status === 404) return { goes: [], stays: [], not_running: [] };
      throw e;
    }
  }));
  repairWhatIsSelected();
  sayNotRunning(out.not_running);
  return out;
}

function repairWhatIsSelected() {
  const pages = project()?.ui.pages ?? [];
  const { selectedPageId, selectedElementIds, selectedMasterElementId } = builder();
  const masters = project()?.ui.master_elements ?? [];
  useUIBuilderStore.setState(repairSelection({}, { selectedPageId, selectedElementIds, selectedMasterElementId }, { pages, masters }));
}

function sayWhatStayed(name: string, stays: TakeOut["stays"]) {
  if (stays.length === 0) return;
  const each = stays.map((part) => `${part.name}: ${part.why}`).join("\n");
  showInfo(`Part of ${name} stays in the project.\n${each}`, 12000);
}

/** Take out what one add brought, from the list of what has been added.
 *  Answers why it could not, or null. */
export async function removeAdded(id: string, name: string): Promise<string | null> {
  try {
    const { stays } = await sendTakeOut(id, name);
    sayWhatStayed(name, stays);
  } catch (e) {
    return why(e, "nothing was removed");
  }
  // Entries made while it was in the project would write it back.
  builder().clearUndoHistory();
  return null;
}

// --- Connecting ---

/** Connect what `answers` names in what one add brought. Answers why it could
 *  not, or null. */
export async function connectAdded(id: string, name: string, answers: CollectionAnswers): Promise<string | null> {
  const before = project();
  try {
    const { not_running } = await change(`Connecting ${name}`, (etag) => api.connectAddedCollection(id, answers, etag));
    sayNotRunning(not_running);
  } catch (e) {
    return why(e, "nothing was connected");
  }
  keepHistoryThatFits(id, answers, before);
  return null;
}

/** Connecting has no undo of its own. Right after the add it is part of it,
 *  undone and made again with it; later, entries that would write a page back
 *  as it was before go. */
function keepHistoryThatFits(id: string, answers: CollectionAnswers, before: ProjectConfig | null) {
  const mine = made.get(id);
  if (mine) mine.request.add.answers = { ...mine.request.add.answers, ...answers };
  const { undoStack } = builder();
  if (mine && undoStack[undoStack.length - 1]?.step === mine.step) useUIBuilderStore.setState({ redoStack: [] });
  else builder().clearUndoHistoryIfStale(before, project());
}
