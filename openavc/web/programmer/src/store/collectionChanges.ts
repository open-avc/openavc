/**
 * Adding a collection to the project, connecting what it was waiting for and
 * taking it out again, as a person does it: the questions first, what came
 * shown and said after, and its place in the undo history. The server makes
 * each change (store/collectionRequests.ts).
 *
 * An add is one entry of the UI Builder's history: undo has the server take
 * out what it brought, scripts and images included, and redo has it made
 * again, connected to the very same things.
 */
import * as api from "../api/collectionsClient";
import type {
  AddedCollection, AddedParts, CollectionAdd, CollectionAdded, CollectionAnswers, CollectionSummary, LeftToDo, TakeOut,
} from "../api/collectionsClient";
import { newClientId } from "../api/clientId";
import { ApiError, apiErrorCode } from "../api/errors";
import type { ProjectConfig, UIPage } from "../api/types";
import { showBuilder, showBuilderTab } from "./builderSidebarStore";
import { answeredOver, forTheNext } from "./collectionAnswers";
import { firstControl, howMuch, things } from "./collectionLeft";
import { sendAdd, sendChecked, sendConnect, sendTakeOut, Unsaved, why } from "./collectionRequests";
import { addingWindow, connectingWindow, useCollectionsStore, type CollectionSpot, type PendingAdd } from "./collectionsStore";
import { useNavigationStore } from "./navigationStore";
import { useProjectStore } from "./projectStore";
import { saveNow } from "./saveState";
import { showBindings } from "./shownBindings";
import { showError, showInfo, showSuccess, useToastStore } from "./toastStore";
import { useUIBuilderStore, type ServerStep, type StepOutcome } from "./uiBuilderStore";
import { repairSelection } from "./uiBuilderStore.helpers";

/** One add as it was asked for. */
interface AddRequest {
  collection: CollectionSummary;
  spot: CollectionSpot;
  add: CollectionAdd;
}

const builder = () => useUIBuilderStore.getState();
const project = () => useProjectStore.getState().project;

// --- Adding ---

/** A press on the same collection this soon after the last that added it is
 *  part of that one: pressed twice. */
const SAME_PRESS_MS = 500;
let last = { press: "", at: -Infinity };

function samePress(press: string): boolean {
  const since = Date.now() - last.at;
  return press === last.press && since >= 0 && since < SAME_PRESS_MS;
}

/** Add a collection where `spot` says, asking first only what has to be asked,
 *  or everything there is to choose when the person is `choosing`. */
export async function addCollection(collection: CollectionSummary, spot: CollectionSpot, choosing = false): Promise<void> {
  const press = JSON.stringify([collection.id, spot]);
  if (samePress(press)) return;
  last = { press, at: Date.now() };
  const pending: PendingAdd = { collection, spot, choosing, answers: {}, questions: null, failure: null };
  if (collection.unread) useCollectionsStore.setState({ adding: pending });
  else await tryToAdd(pending, {});
  // A window that opened has the focus; without one, the button has it back.
  last = { press, at: useCollectionsStore.getState().adding ? -Infinity : Date.now() };
}

/** Add it with these answers. A question still open is asked in the window; a
 *  failure is said there too while it is open. */
export async function tryToAdd(pending: PendingAdd, answers: CollectionAnswers): Promise<void> {
  if (useCollectionsStore.getState().busy) return;
  const { collection, spot } = pending;
  const all = answeredOver(pending.answers, answers);
  if (pending.choosing && !pending.questions) return askEverything(pending);
  const request = { collection, spot, add: { ...spot, id: newClientId(), answers: all, version: collection.version } };
  try {
    const added = await sendAdd(collection, request.add);
    select(added.parts);
    builder().pushStep(stepOf(request, added), `Add ${collection.name}`);
    useCollectionsStore.setState({ adding: null });
    const { drafts, keepDraft } = useCollectionsStore.getState();
    const window = addingWindow(pending);
    if (drafts[window]) keepDraft(window, forTheNext(drafts[window]));
    sayWhatCame(added);
  } catch (e) {
    await notAdded(pending, e);
  }
  if (collection.unread) void useCollectionsStore.getState().load();
}

/** Show everything there is to choose, asked for or not. */
async function askEverything(pending: PendingAdd) {
  try {
    const questions = await api.collectionQuestions(pending.collection.id, pending.answers);
    useCollectionsStore.setState({ adding: { ...pending, questions, failure: null } });
  } catch (e) {
    await notAdded(pending, e);
  }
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

/** Say what cannot be seen on the page: what is left to do, or a macro or a
 *  script that came alone. */
function sayWhatCame(added: CollectionAdded) {
  const elsewhere = notOnAPage(added.parts);
  if (sayWhatIsLeft(added, (left) => `${added.name} was added. ${left}.`) || !elsewhere) return;
  const show = { label: "Show", run: elsewhere.show };
  useToastStore.getState().addToast(`${added.name} was added to ${elsewhere.called}.`, "success", 8000, show);
}

/** The message about each add that says how much is left to do in it. */
const leftSaid = new Map<string, string>();

/** Say how much is left to do, in place of what was said of it before: `said`
 *  puts it in a sentence. Answers whether there is any. */
function sayWhatIsLeft(added: AddedParts, said: (left: string) => string): boolean {
  const { addToast, removeToast } = useToastStore.getState();
  removeToast(leftSaid.get(added.id) ?? "");
  const left = howMuch(added);
  if (left === 0) return false;
  const show = { label: "Show", run: () => showWhatIsLeft(added) };
  leftSaid.set(added.id, addToast(said(`${things(left)} ${left === 1 ? "is" : "are"} left to do`), "warning", 12000, show));
  return true;
}

/** Show the first control with something left to do, whose properties say
 *  what, or the list where it is on none. */
function showWhatIsLeft(added: AddedParts) {
  const control = firstControl(added);
  if (control) {
    showBuilder();
    select({ control: [control] });
    return;
  }
  useCollectionsStore.setState({ addedOpen: true });
  showBuilderTab("collections");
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

/** Show the part of the project that something on the list is about. What is
 *  chosen for a control is first in its properties; what it does is further down. */
export function showPart({ kind, id, choose }: LeftToDo) {
  if (kind === "control" || kind === "page") {
    select({ [kind]: [id] });
    if (kind === "control" && !choose) showBindings(id);
  }
  else if (kind === "macro" || kind === "script") notOnAPage({ [kind]: [id] })?.show();
  else useNavigationStore.getState().navigateTo("variables");
}

// --- Undo and redo ---

/** One add made here: its entry in the history, what it brought when it was
 *  last made, and what it was connected to since, one for each time. */
interface Made {
  step: ServerStep;
  added: CollectionAdded;
  connected: CollectionAnswers[];
  /** Each time something on its list was said to be done. */
  checks: Set<ServerStep>;
}

/** Each of them, by its id. */
const made = new Map<string, Made>();

function stepOf(request: AddRequest, added: CollectionAdded): ServerStep {
  const { collection: { name }, add: { id } } = request;
  const one: Made = {
    added, connected: [], checks: new Set(),
    step: {
      back: () => stepped(async () => {
        const { stays } = await takeOut(id, name);
        if (stays.length > 0) return "part";
        // Made again it could be on other zones: what it was on is not known.
        return one.added.connected ? "done" : "gone";
      }, "it is still in the project"),
      again: () => stepped(() => addedAgain(request, one), "nothing was added"),
    },
  };
  made.set(id, one);
  return one.step;
}

/** Add one again on what it was on, and connect it as it was connected since. */
async function addedAgain(request: AddRequest, one: Made): Promise<StepOutcome> {
  const { collection, add } = request;
  const answers = one.added.connected ?? add.answers;
  const before = one.added;
  try {
    one.added = await sendAdd(collection, { ...add, answers });
  } catch (e) {
    if (await askedAfresh({ ...request, add: { ...add, answers } }, e)) return "gone";
    throw e;
  }
  select(one.added.parts);
  let same = JSON.stringify(one.added.parts) === JSON.stringify(before.parts);
  for (const chosen of one.connected) same = await connectedAgain(add.id, collection.name, chosen) && same;
  if (same) return "done";
  if (builder().redoStack.length > 1) {
    showInfo(`${collection.name} was added again, but not quite as it was, so changes made after it can no longer be redone.`, 8000);
  }
  return "differs";
}

/** Connect one made again as it was. One that cannot be is on the list of what
 *  is not connected. */
async function connectedAgain(id: string, name: string, answers: CollectionAnswers): Promise<boolean> {
  try {
    await sendConnect(id, name, answers);
    return true;
  } catch (e) {
    showError(why(e, `${name} is not connected`));
    return false;
  }
}

/** Redo cannot make an add as it was once the collection or what it connects
 *  to has changed, so it is added as a new one, what is no longer there asked
 *  again. */
async function askedAfresh({ collection, spot, add }: AddRequest, refusal: unknown): Promise<boolean> {
  const pending: PendingAdd = { collection, spot, choosing: false, answers: add.answers, questions: null, failure: null };
  if (api.questionsAsked(refusal)) {
    await notAdded(pending, refusal);
    return true;
  }
  if (apiErrorCode(refusal) !== "changed") return false;
  const now = await asItIsNow(pending);
  if (now.collection.unread) useCollectionsStore.setState({ adding: now });
  else await tryToAdd(now, {});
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

async function takeOut(id: string, name: string, changed = false): Promise<TakeOut> {
  const out = await sendTakeOut(id, name, changed);
  repairWhatIsSelected();
  sayWhatStayed(name, out.stays);
  return out;
}

export function repairWhatIsSelected() {
  const pages = project()?.ui.pages ?? [];
  const { selectedPageId, selectedElementIds, selectedMasterElementId } = builder();
  const masters = project()?.ui.master_elements ?? [];
  useUIBuilderStore.setState(repairSelection({}, { selectedPageId, selectedElementIds, selectedMasterElementId }, { pages, masters }));
}

export function sayWhatStayed(name: string, stays: TakeOut["stays"]) {
  if (stays.length === 0) return;
  const each = stays.map((part) => `${part.name}: ${part.why}`).join("\n");
  showInfo(`Part of ${name} stays in the project.\n${each}`, 12000);
}

const STILL_BUSY = "Another change to the project is still being made. Try again.";

/** What taking one out would remove and what would stay, with this tab's edits
 *  counted. `changed` takes what somebody has changed since too. */
export async function planRemoval(id: string, changed: boolean): Promise<TakeOut> {
  if (!(await saveNow())) throw new Error(why(new Unsaved(), "what would go is not known"));
  return api.planTakeOut(id, changed);
}

/** Take out what one add brought, from the list of what has been added.
 *  Answers why it could not, or null. */
export async function removeAdded(id: string, name: string, changed: boolean): Promise<string | null> {
  if (useCollectionsStore.getState().busy) return STILL_BUSY;
  try {
    await takeOut(id, name, changed);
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
    const done = await sendConnect(id, name, answers);
    const undo = keepHistoryThatFits(id, done.connected, before) ? "" : " Changes made before this can no longer be undone.";
    useCollectionsStore.getState().keepDraft(connectingWindow(id), null);
    if (!sayWhatIsLeft(done, (left) => `Saved. ${left} in ${name}.${undo}`)) showSuccess(`${name} is connected.${undo}`);
    return null;
  } catch (e) {
    return why(e, "nothing was connected");
  }
}

/** Take one note about what an add brought off the list, for each it is about.
 *  Undo puts it back. */
export async function markChecked({ id, name }: AddedCollection, about: LeftToDo[]): Promise<void> {
  if (useCollectionsStore.getState().busy) return;
  const mark = (done: boolean) => sendChecked(id, name, { note: about[0].note, names: about.map((part) => part.name), done });
  try {
    await mark(true);
  } catch (e) {
    showError(why(e, "it is still on the list"));
    return;
  }
  const step: ServerStep = {
    back: () => stepped(async () => { await mark(false); return "done"; }, "it is still off the list"),
    again: () => stepped(async () => { await mark(true); return "done"; }, "it is still on the list"),
  };
  made.get(id)?.checks.add(step);
  builder().pushStep(step, `Done in ${name}`);
}

/** Whether nothing was done since one was added but look at what it brought. */
function isTheLast({ step, checks }: Made): boolean {
  const others = builder().undoStack.filter((entry) => !entry.step || !checks.has(entry.step));
  return others[others.length - 1]?.step === step;
}

/** Connecting has no undo of its own. Right after the add it is part of it,
 *  undone and made again with it; later, entries that would write a page back
 *  as it was before go. Answers whether all of them are kept. */
function keepHistoryThatFits(id: string, connected: CollectionAnswers, before: ProjectConfig | null): boolean {
  const mine = made.get(id);
  mine?.connected.push(connected);
  if (!mine || !isTheLast(mine)) return !builder().clearUndoHistoryIfStale(before, project());
  useUIBuilderStore.setState({ redoStack: [] });
  return true;
}
