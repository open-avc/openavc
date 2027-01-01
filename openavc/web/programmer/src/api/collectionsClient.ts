/**
 * Collections: parts of a project (controls, pages, macros, scripts) kept on
 * this system or in a driver to add to any project, and the ones added to
 * this one. One in a driver is asked for by its id as any other is.
 *
 * A call that changes the project names the revision it was made against and
 * is made through the project store (`changeOnServer`), which takes in the
 * project it leaves. An add carries an id of the sender's, so the same add
 * sent again after a lost answer is answered with what it did.
 */
import type { UIPage } from "./types";
import type { ThemeDefinition } from "./systemClient";
import { request } from "./base";
import { downloadFromApi } from "./downloadFile";
import { ApiError, apiErrorCode } from "./errors";

export type PartKind = "control" | "page" | "macro" | "script" | "variable" | "image" | "theme";

/** A box in percent of the whole screen. */
export interface ScreenBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** The child entities of one type that a device in a collection uses. */
export interface UsedChildren {
  type: string;
  names: string[];
  /** Why they always stay the same; empty when they need not. */
  fixed: string;
}

export interface UsedDevice {
  id: string;
  name: string;
  driver: string;
  driver_name: string;
  children: UsedChildren[];
}

/** What a collection holds. */
export interface CollectionHolds {
  counts: Record<PartKind, number>;
  devices: UsedDevice[];
  /** The box round its loose controls, with the screen each way round; empty with none. */
  spans: Partial<Record<string, ScreenBox>>;
}

/** What draws it: its pages, the one holding the loose controls first, its images as base64, and the themes its pages have for their own, by id. */
export interface CollectionDrawing {
  pages: UIPage[];
  images: Record<string, string>;
  themes: Record<string, ThemeDefinition>;
  /** What its matrices would be showing, by state key. */
  state: Record<string, unknown>;
}

export interface CollectionSummary extends CollectionHolds {
  id: string;
  name: string;
  description: string;
  /** Another value whenever anything in it changes. */
  version: string;
  changed: string;
  /** It came from a file and holds a script nobody here has been shown. */
  unread: boolean;
  /** What it does that the driver it is in does not have any more. */
  misfits: Misfit[];
  /** The driver it is in came with it, and it was changed here since. */
  changed_here: boolean;
}

/** A place in a collection, and why a driver cannot do what it does. */
export interface Misfit {
  name: string;
  note: string;
}

/** The collections in one installed driver. */
export interface DriverCollections {
  driver: string;
  name: string;
  /** False for a driver that comes with OpenAVC or a plugin. */
  can_change: boolean;
  /** Those it came with that were changed or removed here since, by name. */
  changed_here: string[];
  collections: CollectionSummary[];
  unusable: UnusableCollection[];
}

export interface CollectionContents extends CollectionSummary, CollectionDrawing {
  scripts: Record<string, string>;
  /** What runs each script, a line for each: a control, a macro's step, or itself. */
  runs: Record<string, string[]>;
}

/** A file in the folder that cannot be used, and why. */
export interface UnusableCollection {
  id: string;
  /** What it is called; empty when the file does not say. */
  name: string;
  why: string;
}

export interface CollectionList {
  collections: CollectionSummary[];
  unusable: UnusableCollection[];
  /** Those in the installed drivers, one for each driver that has any. */
  drivers: DriverCollections[];
}

/** What to save: controls on a page or all of it (`controls` null), or macros or scripts. */
export interface PickedParts {
  page: string;
  controls: string[] | null;
  macros: string[];
  scripts: string[];
  /** Each offer taken, as kind and id. */
  also: [string, string][];
}

/** Something to look at once a collection is added, and why. `kind` and `id`
 *  are the part of the project it is in, empty when it is in none. */
export interface ToCheck {
  name: string;
  note: string;
  kind: PartKind | "";
  id: string;
}

/** One thing left to do in what was added. */
export interface LeftToDo extends ToCheck {
  /** Put right by choosing, where the collection is connected. */
  choose: boolean;
  /** A matrix of examples, whose device has said what it has to list. */
  list: boolean;
  /** The controls it is on, by way of a macro or a script they run too. */
  controls: string[];
}

/** Something saved in a collection, and what in it uses it. */
export interface SavedPart {
  kind: PartKind;
  id: string;
  name: string;
  used_by: string[];
  /** The functions of a script that nothing in the collection runs, which are not saved. */
  without: string[];
}

export interface CollectionPreview extends CollectionHolds, CollectionDrawing {
  contents: SavedPart[];
  /** What stays behind; `control` names one on the page being saved, or is empty. */
  left_out: { where: string; why: string; control: string }[];
  offers: Offer[];
  /** What its scripts keep as written in every project. */
  to_check: ToCheck[];
}

export interface CollectionSave {
  picked: PickedParts;
  name: string;
  description: string;
  clash: "" | "replace" | "keep_both";
  /** What a device is asked for as, by its id in the preview. */
  devices: Record<string, string>;
  /** The kinds of child entity that always stay the same, by device. */
  fixed: Record<string, string[]>;
}

/** One thing a collection connects to: a device, one of its child entities, a
 *  page, or what another make of device does or reports instead. */
export interface CollectionChoice {
  key: string;
  kind: string;
  name: string;
  chosen: string;
  /** Only a person can say, and nobody has: `chosen` is the likeliest, for them to look at. */
  ask: boolean;
  /** It has an answer that a person has to look at all the same. */
  unsure: boolean;
  /** Connected already, and there only to say what the rest is on. */
  settled: boolean;
  note: string;
  /** The controls, macros and scripts it is for. */
  used_by: string[];
  options: { id: string; name: string; note: string }[];
  /** Written in, and not picked from `options`. */
  typed: TypedValue | null;
}

/** A value to write in: any text, or a number and how far it goes. With
 *  `is_id` it is the id of a child entity: a whole number, or a name. */
export interface TypedValue {
  is_number: boolean;
  low: number | null;
  high: number | null;
  /** What stands in front of it in the answer, and is not shown. */
  before: string;
  is_id: boolean;
  /** The fewest digits a number has in the answer. */
  digits: number;
}

/** What was chosen, by a choice's key. Empty leaves it to connect later. */
export type CollectionAnswers = Record<string, string>;

export interface CollectionAdd {
  /** The sender's own name for this add. */
  id: string;
  page: string;
  /** The top left corner in percent of the page; without one, the first open place. */
  x?: number;
  y?: number;
  /** The arrangement of the page that corner is in; without one, the main one. */
  layout?: string;
  container: string;
  answers: CollectionAnswers;
  /** The device to pick before others that are as good. */
  first?: string;
  /** Only this version will do. */
  version: string;
}

/** A part of the project that could not be started after a change, and why. */
export interface NotRunning {
  kind: string;
  id: string;
  detail: string;
}

/** What a change to the project answers besides what it did. */
export interface ProjectChanged {
  /** The project as this change left it; empty when something has changed it
   *  since (an add asked for again after its answer was lost). */
  revision: string;
  not_running: NotRunning[];
}

/** What one add brought, and what is left to do with it. */
export interface AddedParts {
  id: string;
  name: string;
  parts: Partial<Record<PartKind, string[]>>;
  /** What is not connected yet. */
  waiting: (CollectionChoice & Pick<LeftToDo, "controls">)[];
  /** What the devices it is on would not do, read from the project as it is. */
  problems: LeftToDo[];
  /** What only a person can tell works, until they say they have looked. */
  to_check: LeftToDo[];
  /** Some of what is left can be chosen by connecting it. */
  can_connect: boolean;
}

export interface CollectionAdded extends AddedParts, ProjectChanged {
  /** What everything was connected to: the answers that add it the very same
   *  way again. Null when the server no longer knows. */
  connected: CollectionAnswers | null;
  /** The page had not enough room for its controls, so they are on a page of their own. */
  is_apart: boolean;
  /** The ways round in which there was not enough room on the page. */
  no_room: ("landscape" | "portrait")[];
}

/** A change that can be undone, by the name it is asked for with; empty when it cannot be. */
interface CanUndo {
  undo: string;
}

export interface CollectionConnected extends AddedParts, ProjectChanged, CanUndo {
  /** What everything was connected to, what nobody was asked about included. */
  connected: CollectionAnswers;
}

export interface AddedCollection extends AddedParts {
  /** The names of the pages it is on, and of the devices and child entities it uses. */
  pages: string[];
  uses: string[];
  /** The devices it is on, by id. */
  devices: string[];
  /** The collection it was added from, by id, and the name of the driver that is in, if any. */
  collection: string;
  driver: string;
}

/** Something that could be saved too, by its kind and id. */
export interface Offer {
  kind: string;
  id: string;
  name: string;
  why: string;
}

/** Something that stays in the project, and what uses it there. */
export interface Stays {
  kind: PartKind;
  name: string;
  why: string;
}

/** One that is open to be changed, by kind the ids of what belongs to it, what was made for it since included. */
export interface OpenParts {
  id: string;
  /** The names of the devices and child entities it is on here. */
  uses: string[];
  /** The devices it uses that this project does not have, by name. */
  lacks: string[];
  parts: Partial<Record<PartKind, string[]>>;
}

export interface TakeOut {
  goes: { kind: PartKind; name: string }[];
  stays: Stays[];
  /** How many of its parts somebody has changed since. */
  changed: number;
}

export interface TakenOut extends TakeOut, ProjectChanged, CanUndo {}

/** One that was changed and is saved. Not known once the server no longer says. */
export interface KeptChanged extends TakenOut {
  collection?: CollectionSummary;
}

/** One that is open to be changed, with the page it is on. */
export interface OpenedCollection extends ProjectChanged {
  id: string;
  page: string;
}

/** Something on the page of one that is open that a collection cannot hold. */
export interface LeftOut {
  where: string;
  why: string;
}

/** What there is to know before one that is open is kept. */
export interface LookFirst {
  /** What the collection is once it is saved that a person may not expect. */
  news: LeftOut[];
  /** What a collection cannot hold. */
  left_out: LeftOut[];
  offers: Offer[];
  stays: Stays[];
  /** The one kept here was changed since this one was opened. */
  changed_since: boolean;
}

/** How to keep one: what of that a person has seen, the offers they took, each
 *  its kind and id, and what to do about one changed since. */
export interface KeepHow {
  seen: [string, string][];
  also: [string, string][];
  clash: CollectionSave["clash"];
  /** Keep one that is in a driver as one of your own instead. */
  as_mine?: boolean;
}

const json = (method: string, body: unknown, etag?: string | null): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json", ...(etag ? { "If-Match": etag } : {}) },
  body: JSON.stringify(body),
});

const kept = (id: string) => `/collections/${encodeURIComponent(id)}`;
const added = (id: string) => `/project/collections/${encodeURIComponent(id)}`;

export const listCollections = () => request<CollectionList>("/collections");

export const getCollection = (id: string) => request<CollectionContents>(kept(id));

export const previewCollection = (picked: PickedParts) =>
  request<CollectionPreview>("/collections/preview", json("POST", { picked }));

export const saveCollection = (save: CollectionSave) =>
  request<CollectionSummary>("/collections", json("POST", save));

/** Keep a downloaded collection on this system. */
export const openCollectionFile = (file: Blob, clash: CollectionSave["clash"] = "") =>
  request<CollectionSummary>(`/collections/file?clash=${clash}`, { method: "POST", body: file });

export const describeCollection = (id: string, name: string, description: string) =>
  request<CollectionSummary>(kept(id), json("PATCH", { name, description }));

export const deleteCollection = (id: string) => request<unknown>(kept(id), { method: "DELETE" });

/** Put a copy of one in an installed driver, or with no driver among your own. */
export const copyCollection = (id: string, driver: string, clash: CollectionSave["clash"] = "") =>
  request<CollectionSummary>(`${kept(id)}/copy`, json("POST", { driver, clash }));

/** What became of a driver's collections as it came in. */
export interface ArrivedCollections {
  /** Those changed here, which stayed as they are. */
  stayed: string[];
  /** Why they could not be taken; empty when they were. */
  problem: string;
  /** Those that are here now and were not, or not like this. */
  new: string[];
}

const ofDriver = (driver: string) => `/drivers/installed/${encodeURIComponent(driver)}/collections`;

/** Get the collections the driver library has now for a driver, and nothing else of it. */
export const getDriverCollections = (driver: string, fileUrl: string) =>
  request<ArrivedCollections>(ofDriver(driver), json("POST", { file_url: fileUrl }));

/** Take a driver's collections as they came with it, over what was changed here: all, or the `one`. */
export const putBackDriverCollections = (driver: string, one = "") =>
  request<ArrivedCollections>(`${ofDriver(driver)}/as-they-came${one && `?collection=${encodeURIComponent(one)}`}`, { method: "POST" });

export const downloadCollection = (id: string, name: string) =>
  downloadFromApi(`${kept(id)}/file`, `${name}.collection.json`);

/** What there is to choose in adding one; `first` is the device to pick before others that are as good. */
export const collectionQuestions = async (id: string, answers: CollectionAnswers, first?: string) =>
  (await request<{ choices: CollectionChoice[] }>(`${kept(id)}/questions`, json("POST", { answers, first }))).choices;

export const addCollectionToProject = (id: string, add: CollectionAdd, etag: string | null) =>
  request<CollectionAdded>(`${kept(id)}/add`, json("POST", add, etag));

export const listAddedCollections = () =>
  request<{ added: AddedCollection[]; open: OpenParts[] }>("/project/collections");

/** What there is to choose in connecting one, once `answers` are given, or in what one `control` of it does and
 *  shows; nothing is changed. */
export const addedCollectionQuestions = async (id: string, answers: CollectionAnswers, control = "") =>
  (await request<{ choices: CollectionChoice[] }>(`${added(id)}/questions`, json("POST", { answers, control }))).choices;

export const connectAddedCollection = (id: string, answers: CollectionAnswers, etag: string | null) =>
  request<CollectionConnected>(`${added(id)}/connect`, json("POST", { answers }, etag));

export interface ListedAll extends AddedParts, ProjectChanged, CanUndo {}

/** List everything its device has in a matrix that lists examples. */
export const listAllInCollection = (id: string, control: string, etag: string | null) =>
  request<ListedAll>(`${added(id)}/list`, json("POST", { control }, etag));

/** One note on the list, for the parts of the project in `names`: `done` takes it off, else it is put back. */
export interface Checked {
  note: string;
  names: string[];
  done: boolean;
}

export const checkedAddedCollection = (id: string, checked: Checked, etag: string | null) =>
  request<ProjectChanged>(`${added(id)}/checked`, json("POST", checked, etag));

/** Taking it out, with what somebody has changed since or without. */
const out = (id: string, changed: boolean) => `${added(id)}/take-out${changed ? "?changed=true" : ""}`;

/** What taking it out would remove, and what would stay. */
export const planTakeOut = (id: string, changed: boolean) => request<TakeOut>(out(id, changed));

export const takeOutAddedCollection = (id: string, changed: boolean, etag: string | null) =>
  request<TakenOut>(out(id, changed), json("POST", {}, etag));

/** Undo connecting one, or taking one out. */
export const undoCollectionChange = (change: string, etag: string | null) =>
  request<ProjectChanged>(`/project/collections/undo/${encodeURIComponent(change)}`, json("POST", {}, etag));

/** Put one in the project to change it, on a page of its own. */
export const openCollection = (id: string, open: { id: string; version: string }, etag: string | null) =>
  request<OpenedCollection>(`${kept(id)}/open`, json("POST", open, etag));

/** Keep one that is open as it is now, and take it out of the project. */
export const keepChangedCollection = (id: string, how: KeepHow, etag: string | null) =>
  request<KeptChanged>(`${added(id)}/keep`, json("POST", how, etag));

/** What a person has to know before one is kept, or null when it was not that it was refused over. */
export function lookFirst(e: unknown): LookFirst | null {
  if (apiErrorCode(e) !== "look_first" || !(e instanceof ApiError)) return null;
  const { news, left_out, offers, stays, changed_since } = JSON.parse(e.body);
  return { news, left_out, offers, stays, changed_since };
}

/** Why one cannot be in the driver, with each place that does not fit, or null when it failed for another reason. */
export function notForDriver(e: unknown): { why: string; places: Misfit[] } | null {
  if (apiErrorCode(e) !== "not_for_driver" || !(e instanceof ApiError)) return null;
  const { detail, others } = JSON.parse(e.body);
  return { why: detail, places: others };
}

/** Everything there is to choose, which an add was refused with while one of
 *  them has no answer, or null when it failed for another reason. */
export function questionsAsked(e: unknown): CollectionChoice[] | null {
  if (apiErrorCode(e) !== "needs_answer" || !(e instanceof ApiError)) return null;
  const { choices } = JSON.parse(e.body);
  return Array.isArray(choices) ? choices : null;
}
