/**
 * Changing a collection that is kept: it is opened on a page of its own in
 * the project, edited there as any page is, and saved as that page then is or
 * closed with its changes dropped. Either way it leaves the project, and what
 * was on screen before is there again. What was changed elsewhere in the
 * project, before and meanwhile, can be undone then; while one is open, only
 * what was changed since is.
 *
 * What is open is in the project itself (`added_collections`), so it is still
 * open after a restart and in another browser. What was made for it since
 * belongs to it too, as the server says (`collectionsStore`'s `open`).
 */
import * as api from "../api/collectionsClient";
import type { CollectionSummary, KeepHow, LookFirst } from "../api/collectionsClient";
import { newClientId } from "../api/clientId";
import type { ProjectConfig } from "../api/types";
import { showBuilder } from "./builderSidebarStore";
import { planRemoval, repairWhatIsSelected } from "./collectionChanges";
import { sendKeep, sendOpen, sendTakeOut, why } from "./collectionRequests";
import { useCollectionsStore, type Closing, type CollectionSpot } from "./collectionsStore";
import { useNavigationStore } from "./navigationStore";
import { editOf, isPageGone, openEdits, partsOf, type OpenEdit, type PartOfEdit } from "./openEdits";
import { useProjectStore } from "./projectStore";
import { showError, showInfo, showSuccess } from "./toastStore";
import { useUIBuilderStore } from "./uiBuilderStore";
import { afterClosing } from "./undoOverEdit";

const builder = () => useUIBuilderStore.getState();
const project = () => useProjectStore.getState().project;

const openNow = () => openEdits(project(), useCollectionsStore.getState().open);

/** Deleting the page that one is open on closes it instead, asking first when
 *  that drops changes. Answers whether it is such a page. */
export function closedWithPage(page: string): boolean {
  const held = project();
  const without = held && { ...held, ui: { ...held.ui, pages: held.ui.pages.filter(({ id }) => id !== page) } };
  const edit = openNow().find((one) => one.editing.page === page && isPageGone(one, without));
  if (edit) void cancelEdit(edit);
  return !!edit;
}

/** Go to a part of one that is open. */
export function showPartOf({ kind, id }: PartOfEdit): void {
  if (kind === "page") return showPage(id);
  useNavigationStore.getState().navigateTo(kind === "macro" ? "macros" : "scripts", { type: kind, id });
}

/** The page that was on screen before each was opened. */
const pageBefore = new Map<string, string | null>();

const NO_SPOT: CollectionSpot = { page: "", container: "" };

let isUnderWay = false;

/** One at a time: a button pressed again before its first press is done does nothing. */
async function once(work: () => Promise<void>): Promise<void> {
  if (isUnderWay) return;
  isUnderWay = true;
  try {
    await work();
  } finally {
    isUnderWay = false;
  }
}

/** Open one to change it, or go to it when it is open already. A script that
 *  came in a file is read first. */
export async function editCollection(collection: CollectionSummary, isRead = !collection.unread): Promise<void> {
  const already = editOf(project(), collection.id);
  if (already) return showEdit(already);
  if (!isRead) {
    useCollectionsStore.setState({
      adding: { collection, spot: NO_SPOT, choosing: false, editing: true, answers: {}, questions: null, failure: null },
    });
    return;
  }
  await once(() => open(collection));
}

async function open(collection: CollectionSummary) {
  const page = builder().selectedPageId;
  try {
    const { id } = await sendOpen(collection, newClientId());
    setHistoryAside();
    pageBefore.set(id, page);
    useCollectionsStore.setState({ adding: null });
    const opened = editOf(project(), collection.id);
    if (opened) showEdit(opened);
  } catch (e) {
    showError(why(e, `${collection.name} was not opened`));
  }
  if (collection.unread || !editOf(project(), collection.id)) void useCollectionsStore.getState().load();
}

/** Go to one that is open: its page, or the first there is to change of one
 *  with nothing on a page. One whose page is gone can only be closed. */
export function showEdit(edit: OpenEdit): void {
  const place = firstOf(edit, project());
  if (place) showPartOf(place);
  else void closeWithoutPage(edit);
}

/** Close one whose page was deleted, and say so, since there is no page to go to. */
async function closeWithoutPage({ id, name, editing }: OpenEdit) {
  await cancelEdit({ id, name });
  if (!editOf(project(), editing.id)) showInfo(`${name} was closed, because its page was deleted. The collection did not change.`, 8000);
}

function firstOf(edit: OpenEdit, held: ProjectConfig | null): PartOfEdit | undefined {
  if (isPageGone(edit, held)) return undefined;
  const own = held?.ui.pages.find(({ id }) => id === edit.editing.page);
  return partsOf(edit, held)[0] ?? (own && { kind: "page", id: own.id, called: own.name });
}

function showPage(page: string) {
  showBuilder();
  if (builder().selectedPageId !== page) builder().selectPage(page);
  builder().selectElements([]);
}

type Named = Pick<OpenEdit, "id" | "name">;

/** Ask before the changes to one are dropped, saying what of it `stays` here. */
export const askToDrop = ({ id, name }: Named, stays: Closing["stays"] = []) =>
  useCollectionsStore.setState({ closing: { id, name, look: null, also: [], stays } });

/** What a person answered to what there was to know before one is saved. */
interface Looked extends Pick<KeepHow, "also" | "clash" | "as_mine"> {
  look: LookFirst;
}

const NOT_LOOKED: Looked = { look: { news: [], left_out: [], offers: [], stays: [], changed_since: false }, also: [], clash: "" };

/** Save one as it is, and close it. What there is to know is shown first, and
 *  again when it is something else once an offer was taken. */
export const saveEdit = (one: Named, looked = NOT_LOOKED) => once(() => save(one, looked));

/** Save one that is in a driver as one of your own instead, since it does something the driver does not. */
export const saveEditAsMine = (one: Named) => saveEdit(one, { ...NOT_LOOKED, as_mine: true });

async function save({ id, name }: Named, { look, also, clash, as_mine }: Looked) {
  useCollectionsStore.setState({ closing: null });
  const open = project();
  try {
    const { collection } = await sendKeep(id, name, { seen: seenIn(look), also, clash, as_mine });
    closed(id, open);
    showSuccess(savedWords(name, collection, openEdits(open, []).find((one) => one.id === id)), 6000);
    void useCollectionsStore.getState().load();
  } catch (e) {
    const refused = api.notForDriver(e);
    if (refused) return useCollectionsStore.setState({ closing: { id, name, also, stays: [], look: null, refused } });
    const now = api.lookFirst(e);
    if (!now) return showError(why(e, `${name} is not saved`));
    const taken = look.offers.filter((offer) => also.some(([kind, of]) => kind === offer.kind && of === offer.id));
    useCollectionsStore.setState({ closing: { id, name, also, stays: [], asMine: as_mine, look: { ...now, offers: [...taken, ...now.offers] } } });
  }
}

/** One is saved as another when the one it was opened from was deleted since, or is to stay as well. */
function savedWords(name: string, saved: CollectionSummary | undefined, was: OpenEdit | undefined): string {
  if (saved && was && saved.id !== was.editing.id) return `Saved as a new collection, ${saved.name}.`;
  return `${name} was saved. Projects that already have it did not change.`;
}

/** Each line of what a person was shown, as the server is told that it was. */
const seenIn = ({ news, left_out: leftOut, offers, stays }: LookFirst): KeepHow["seen"] => [
  ...[...news, ...leftOut].map(({ where, why: reason }): [string, string] => [where, reason]),
  ...offers.map(({ kind, id }): [string, string] => [kind, id]),
  ...stays.map(({ name, why: reason }): [string, string] => [name, reason]),
];

/** Close one, asking first when that drops changes or leaves some of it here, unless `anyway`. */
export const cancelEdit = (one: Named, anyway = false) => once(() => cancel(one, anyway));

async function cancel(one: Named, anyway: boolean) {
  const { id, name } = one;
  useCollectionsStore.setState({ closing: null });
  try {
    const { changed, stays } = anyway ? { changed: 0, stays: [] } : await planRemoval(id, true);
    if (changed > 0 || stays.length > 0) return askToDrop(one, stays);
    const open = project();
    await sendTakeOut(id, name, true);
    closed(id, open);
  } catch (e) {
    showError(why(e, `${name} is still open`));
  }
}

/** Back to what was on screen before one was opened. `open` is the project until it was closed. */
function closed(id: string, open: ProjectConfig | null) {
  const was = pageBefore.get(id);
  pageBefore.delete(id);
  bringHistoryBack(open, project());
  if (was && project()?.ui.pages.some((page) => page.id === was)) builder().selectPage(was);
  showBuilder();
  repairWhatIsSelected();
}

/** What came before is not undone while one is open: it would take its page away. */
function setHistoryAside() {
  const { undoBefore, undoStack } = builder();
  builder().clearUndoHistory();
  useUIBuilderStore.setState({ undoBefore: [...undoBefore, ...undoStack] });
}

/** How many changes can be undone. */
const MOST = 50;

/** The history of what is in the project still, all of it once nothing is open. */
function bringHistoryBack(open: ProjectConfig | null, now: ProjectConfig | null) {
  if (!open || !now) return builder().clearUndoHistory();
  const { undoBefore, undoStack } = builder();
  const all = afterClosing([...undoBefore, ...undoStack], open, now);
  const still = openNow().length > 0 ? undoBefore.length : 0;
  const [before, since] = [all.slice(0, still), all.slice(still)].map((some) => some.filter((entry) => entry !== null).slice(-MOST));
  useUIBuilderStore.setState({ undoBefore: before, undoStack: since, redoStack: [] });
}
