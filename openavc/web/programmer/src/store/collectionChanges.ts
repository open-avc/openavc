/**
 * Adding a collection to the project, connecting what it was waiting for and
 * taking it out again: the changes the server makes, as this tab asks for them.
 *
 * Each waits for this tab's unsaved edits to be saved, since the server
 * changes the project as saved, and names the revision it is made against, so
 * a project someone else has changed is left alone. One whose answer never
 * came is looked for in the project before it is said to have failed. An add
 * is one entry of the UI Builder's history: undo has the server take out what
 * it brought, scripts and images included, and redo has it made again.
 */
import * as api from "../api/collectionsClient";
import type {
  AddedCollection, CollectionAdd, CollectionAdded, CollectionAnswers, CollectionSummary, NotRunning, PartKind,
  ProjectChanged, TakeOut,
} from "../api/collectionsClient";
import { newClientId } from "../api/clientId";
import { ApiError, apiErrorCode, noAnswerCame, parseApiError } from "../api/errors";
import type { ProjectConfig, UIPage } from "../api/types";
import { useCollectionsStore, type CollectionSpot, type PendingAdd } from "./collectionsStore";
import { useNavigationStore } from "./navigationStore";
import { useProjectStore } from "./projectStore";
import { saveNow } from "./saveState";
import { dropStaleHistory } from "./staleHistory";
import { showError, showInfo, useToastStore } from "./toastStore";
import { useUIBuilderStore, type ServerStep, type StepOutcome } from "./uiBuilderStore";
import { repairSelection } from "./uiBuilderStore.helpers";

/** One add as it was asked for, which redo asks for again. */
interface AddRequest {
  collection: CollectionSummary;
  spot: CollectionSpot;
  add: CollectionAdd;
}

const builder = () => useUIBuilderStore.getState();
const project = () => useProjectStore.getState().project;

/** The waits before asking again when no answer came. */
const ASK_AGAIN_MS = [500, 2000];

class Unsaved extends Error {}

/** Ask, and ask again when nothing came back. Only for what the server
 *  answers the same the second time. */
async function asked<T>(ask: () => Promise<T>): Promise<T> {
  for (const wait of ASK_AGAIN_MS) {
    try {
      return await ask();
    } catch (e) {
      if (!noAnswerCame(e)) throw e;
      await new Promise((resolve) => setTimeout(resolve, wait));
    }
  }
  return ask();
}

/** A change made on the project as saved, with everything here saved first
 *  and nothing to be edited until it is done. */
async function change<T extends ProjectChanged>(doing: string, make: (etag: string | null) => Promise<T>): Promise<T> {
  useCollectionsStore.setState({ busy: doing });
  try {
    if (!(await saveNow())) throw new Unsaved();
    return await alone(make);
  } finally {
    useCollectionsStore.setState({ busy: null });
  }
}

/** Make a change, and drop the undo history when somebody else's came with it
 *  into the project it left. */
async function alone<T extends ProjectChanged>(make: (etag: string | null) => Promise<T>): Promise<T> {
  const before = project();
  let left: string | null = null;
  try {
    const answer = await useProjectStore.getState().changeOnServer(make);
    left = answer.revision;
    return answer;
  } finally {
    if (project() !== before && useProjectStore.getState().revision !== left) dropStaleHistory(before);
  }
}

/** What one add left in the project, as the project held here says; undefined
 *  when it is not in it. */
const inProject = (id: string) => project()?.added_collections?.find((one) => one.id === id);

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

/** A press this soon after the last is part of it: a key held down, or pressed
 *  twice. */
const SAME_PRESS_MS = 500;
let pressed = -Infinity;

function samePress(): boolean {
  const since = Date.now() - pressed;
  pressed = Date.now();
  return since >= 0 && since < SAME_PRESS_MS;
}

/** Add a collection where `spot` says, asking first only what has to be asked. */
export async function addCollection(collection: CollectionSummary, spot: CollectionSpot): Promise<void> {
  if (samePress()) return;
  const pending: PendingAdd = { collection, spot, questions: null, failure: null };
  if (collection.unread) useCollectionsStore.setState({ adding: pending });
  else await tryToAdd(pending, {});
  // A window that opened has the focus; without one, the button has it back.
  pressed = useCollectionsStore.getState().adding ? -Infinity : Date.now();
}

/** Add it with these answers. A question still open is asked in the window; a
 *  failure is said there too while it is open. */
export async function tryToAdd(pending: PendingAdd, answers: CollectionAnswers): Promise<void> {
  if (useCollectionsStore.getState().busy) return;
  const { collection, spot } = pending;
  const request = { collection, spot, add: { ...spot, id: newClientId(), answers, version: collection.version } };
  try {
    const added = await sendAdd(request);
    builder().pushStep(stepOf(request), `Add ${collection.name}`);
    useCollectionsStore.setState({ adding: null });
    showWhatCame(added);
  } catch (e) {
    await notAdded(pending, e);
  }
  if (collection.unread) void useCollectionsStore.getState().load();
}

const ASKED_AGAIN = "Something this connects to was just changed. Check these, then choose Add.";

async function notAdded(pending: PendingAdd, e: unknown) {
  const questions = api.questionsAsked(e);
  if (questions) {
    useCollectionsStore.setState({ adding: { ...pending, questions, failure: pending.questions && ASKED_AGAIN } });
    return;
  }
  const failure = why(e, "nothing was added");
  const now = apiErrorCode(e) === "changed" ? await asItIsNow(pending) : pending;
  if (useCollectionsStore.getState().adding) useCollectionsStore.setState({ adding: { ...now, failure } });
  else showError(failure);
}

/** The same add of the collection as it is now, any script new to this person
 *  to be read first. */
async function asItIsNow(pending: PendingAdd): Promise<PendingAdd> {
  await useCollectionsStore.getState().load();
  const collection = useCollectionsStore.getState().collections.find((one) => one.id === pending.collection.id);
  if (!collection) return pending;
  return { ...pending, collection, questions: collection.unread ? null : pending.questions };
}

async function sendAdd({ collection: { id, name }, add }: AddRequest): Promise<CollectionAdded> {
  const added = await change(`Adding ${name}`, (etag) => asked(() => api.addCollectionToProject(id, add, etag)))
    .catch((e) => {
      const came = inProject(add.id);
      if (!came) throw e;
      return asAdded(came);
    });
  select(added.parts);
  sayNotRunning(added.not_running);
  return added;
}

/** The answer to an add that never came, from what is in the project. What is
 *  not connected is on the Collections tab. */
function asAdded({ id, name, parts }: NonNullable<ReturnType<typeof inProject>>): CollectionAdded {
  const ids = Object.fromEntries(Object.entries(parts).map(([kind, held]) => [kind as PartKind, Object.keys(held)]));
  return { id, name, parts: ids, waiting: [], to_check: [], not_running: [], revision: "" };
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

/** Each add made here, by its id: its entry in the history, and the answers it
 *  was connected with since, a set for each time. */
const made = new Map<string, { step: ServerStep; connected: CollectionAnswers[] }>();

function stepOf(request: AddRequest): ServerStep {
  const { collection: { name }, add: { id } } = request;
  const step: ServerStep = {
    back: () => stepped(async () => {
      const { stays } = await sendTakeOut(id, name);
      sayWhatStayed(name, stays);
      return stays.length > 0 ? "part" : "done";
    }, "it is still in the project"),
    again: () => stepped(async () => {
      try {
        await sendAdd(request);
      } catch (e) {
        if (await askedAfresh(request, e)) return "gone";
        throw e;
      }
      for (const answers of made.get(id)!.connected) await connectAgain(id, name, answers);
      return "done";
    }, "nothing was added"),
  };
  made.set(id, { step, connected: [] });
  return step;
}

/** Connect one made again as it was. One that cannot be is on the list of what
 *  is not connected. */
async function connectAgain(id: string, name: string, answers: CollectionAnswers) {
  try {
    await sendConnect(id, name, answers);
  } catch (e) {
    showError(why(e, `${name} is not connected`));
  }
}

/** Redo cannot make an add as it was once the collection or what it connects
 *  to has changed, so it is added as a new one, the questions asked again. */
async function askedAfresh({ collection, spot, add }: AddRequest, refusal: unknown): Promise<boolean> {
  const pending: PendingAdd = { collection, spot, questions: null, failure: null };
  if (api.questionsAsked(refusal)) {
    await notAdded(pending, refusal);
    return true;
  }
  if (apiErrorCode(refusal) !== "changed") return false;
  const now = await asItIsNow(pending);
  if (now.collection.unread) useCollectionsStore.setState({ adding: now });
  else await tryToAdd(now, add.answers);
  return true;
}

/** A refusal that will be the same however often it is tried: what it is about
 *  is no longer there. */
const forGood = (e: unknown) => e instanceof ApiError && (e.status === 404 || e.status === 422);

async function stepped(take: () => Promise<StepOutcome>, nothing: string): Promise<StepOutcome> {
  try {
    return await take();
  } catch (e) {
    showError(why(e, nothing));
    return forGood(e) ? "gone" : "failed";
  }
}

// --- Taking out ---

async function sendTakeOut(id: string, name: string): Promise<TakeOut> {
  const out = await change(`Taking out ${name}`, (etag) => asked(() => api.takeOutAddedCollection(id, etag)))
    .catch((e) => {
      if (inProject(id)) throw e;
      // It is out: by this, its answer lost, or by somebody else.
      return { goes: [], stays: [], not_running: [], revision: "" };
    });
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

const STILL_BUSY = "Another change to the project is still being made. Try again.";

/** What taking one out would remove and what would stay, with this tab's edits
 *  counted. */
export async function planRemoval(id: string): Promise<TakeOut> {
  if (!(await saveNow())) throw new Error(why(new Unsaved(), "what would go is not known"));
  return api.planTakeOut(id);
}

/** Take out what one add brought, from the list of what has been added.
 *  Answers why it could not, or null. */
export async function removeAdded(id: string, name: string): Promise<string | null> {
  if (useCollectionsStore.getState().busy) return STILL_BUSY;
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
  if (useCollectionsStore.getState().busy) return STILL_BUSY;
  const before = project();
  try {
    await sendConnect(id, name, answers);
  } catch (e) {
    return why(e, "nothing was connected");
  }
  keepHistoryThatFits(id, answers, before);
  return null;
}

async function sendConnect(id: string, name: string, answers: CollectionAnswers): Promise<void> {
  try {
    const { not_running } = await change(`Connecting ${name}`, (etag) => api.connectAddedCollection(id, answers, etag));
    sayNotRunning(not_running);
  } catch (e) {
    if (!isConnected(id, answers)) throw e;
  }
}

/** Whether nothing `answers` names is still waiting: connected after all, the
 *  answer lost. */
function isConnected(id: string, answers: CollectionAnswers): boolean {
  const waiting = inProject(id)?.waiting;
  return !!waiting && !Object.keys(answers).some((key) => key in waiting);
}

/** Connecting has no undo of its own. Right after the add it is part of it,
 *  undone and made again with it; later, entries that would write a page back
 *  as it was before go. */
function keepHistoryThatFits(id: string, answers: CollectionAnswers, before: ProjectConfig | null) {
  const mine = made.get(id);
  mine?.connected.push(answers);
  const { undoStack } = builder();
  if (mine && undoStack[undoStack.length - 1]?.step === mine.step) useUIBuilderStore.setState({ redoStack: [] });
  else if (builder().clearUndoHistoryIfStale(before, project())) {
    showInfo("Connected. Changes made before this can no longer be undone.", 8000);
  }
}
