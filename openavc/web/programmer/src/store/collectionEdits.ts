/**
 * Changing a collection that is kept: it is opened on a page of its own in
 * the project, edited there as any page is, and saved as that page then is or
 * closed with its changes dropped. Either way it leaves the project, and what
 * was on screen before is there again, with its undo history while nothing
 * else in the project was changed meanwhile.
 *
 * What is open is in the project itself (`added_collections`), so it is still
 * open after a restart and in another browser.
 */
import * as api from "../api/collectionsClient";
import type { CollectionSummary } from "../api/collectionsClient";
import { newClientId } from "../api/clientId";
import { apiErrorCode } from "../api/errors";
import type { ProjectConfig } from "../api/types";
import { showBuilder } from "./builderSidebarStore";
import { planRemoval, repairWhatIsSelected, sayWhatStayed } from "./collectionChanges";
import { sendKeep, sendOpen, sendTakeOut, why } from "./collectionRequests";
import { useCollectionsStore, type CollectionSpot } from "./collectionsStore";
import { useProjectStore } from "./projectStore";
import { showError, showSuccess } from "./toastStore";
import { useUIBuilderStore, type UndoEntry } from "./uiBuilderStore";
import { undoHistoryIsStale } from "./uiBuilderStore.helpers";

type InProject = NonNullable<ProjectConfig["added_collections"]>[number];
/** One that is open, as the project has it. */
export type OpenEdit = InProject & { editing: NonNullable<InProject["editing"]> };

const builder = () => useUIBuilderStore.getState();
const project = () => useProjectStore.getState().project;

function isOpen(one: InProject): one is OpenEdit {
  return !!one.editing;
}

/** The one a collection is open as, with a page to show it on. */
export function editOf(held: ProjectConfig | null, collection: string): OpenEdit | undefined {
  const pages = new Set(held?.ui.pages.map((page) => page.id));
  return held?.added_collections?.filter(isOpen).find(({ editing }) => editing.id === collection && pages.has(editing.page));
}

/** The one a page belongs to. */
export function editOnPage(held: ProjectConfig | null, page: string | undefined): OpenEdit | undefined {
  return page === undefined ? undefined : held?.added_collections?.filter(isOpen).find((one) => page in (one.parts.page ?? {}));
}

/** What there was before one was opened: the page on screen, the undo history and the project it is of. */
interface Before {
  page: string | null;
  undo: UndoEntry[];
  project: ProjectConfig | null;
}

const before = new Map<string, Before>();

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
  const was: Before = { page: builder().selectedPageId, undo: builder().undoStack, project: project() };
  try {
    const { id, page } = await sendOpen(collection, newClientId());
    builder().clearUndoHistory();
    before.set(id, was);
    useCollectionsStore.setState({ adding: null });
    show(page);
  } catch (e) {
    showError(why(e, `${collection.name} was not opened`));
  }
  if (collection.unread || !editOf(project(), collection.id)) void useCollectionsStore.getState().load();
}

export function showEdit({ editing }: OpenEdit): void {
  show(editing.page);
}

function show(page: string) {
  showBuilder();
  if (builder().selectedPageId !== page) builder().selectPage(page);
  builder().selectElements([]);
}

type Named = Pick<OpenEdit, "id" | "name">;

/** Save one as it is on its page, and close it. What a collection cannot hold
 *  is asked about first, unless `anyway`. */
export const saveEdit = (one: Named, anyway = false) => once(() => save(one, anyway));

async function save({ id, name }: Named, anyway: boolean) {
  useCollectionsStore.setState({ closing: null });
  try {
    closed(id, name, await sendKeep(id, name, anyway));
    showSuccess(`${name} was saved. Projects that already have it did not change.`, 6000);
    void useCollectionsStore.getState().load();
  } catch (e) {
    const without = api.staysBehind(e);
    if (without) useCollectionsStore.setState({ closing: { id, name, without } });
    else showError(apiErrorCode(e) === "nothing_to_save" ? EMPTY : why(e, `${name} is not saved`));
  }
}

const EMPTY = "There is nothing on this page to save. Add a control, or choose Cancel.";

/** Close one, asking first when that drops changes, unless `anyway`. */
export const cancelEdit = (one: Named, anyway = false) => once(() => cancel(one, anyway));

async function cancel({ id, name }: Named, anyway: boolean) {
  useCollectionsStore.setState({ closing: null });
  try {
    if (!anyway && (await planRemoval(id, true)).changed > 0) {
      useCollectionsStore.setState({ closing: { id, name, without: null } });
      return;
    }
    closed(id, name, await sendTakeOut(id, name, true));
  } catch (e) {
    showError(why(e, `${name} is still open`));
  }
}

/** Back to what was on screen before one was opened. Its undo history fits
 *  only a project that is as it was. */
function closed(id: string, name: string, { stays }: api.TakeOut) {
  const was = before.get(id);
  before.delete(id);
  builder().clearUndoHistory();
  if (was && !undoHistoryIsStale(was.undo, was.project, project())) useUIBuilderStore.setState({ undoStack: was.undo });
  if (project()?.ui.pages.some((page) => page.id === was?.page)) builder().selectPage(was!.page!);
  repairWhatIsSelected();
  sayWhatStayed(name, stays);
}
