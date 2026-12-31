/**
 * The collections kept on this system and in its drivers, what has been added to this project,
 * and what the collection dialogs are on (components/collections/).
 *
 * Changing the project (adding one, connecting it, taking it out) is
 * store/collectionChanges.ts.
 */
import { create } from "zustand";
import * as api from "../api/collectionsClient";
import type {
  AddedCollection,
  CollectionAnswers,
  CollectionChoice,
  CollectionContents,
  CollectionList,
  CollectionSummary,
  LookFirst,
  Misfit,
  OpenParts,
  PickedParts,
  Stays,
} from "../api/collectionsClient";
import { parseApiError } from "../api/errors";
import type { Draft } from "./collectionAnswers";
import { keepAnswers, readAnswers } from "./keptAnswers";

/** Where to put a collection's controls: a page, and on it where they were
 *  dropped, in percent of the page, in which of its arrangements, and the
 *  container that takes them. */
export interface CollectionSpot {
  page: string;
  x?: number;
  y?: number;
  layout?: string;
  container: string;
}

/** Parts of the project being saved as a collection, and a name to start from. */
export interface SavingParts {
  picked: PickedParts;
  name: string;
}

/** An add waiting on a person: to read its scripts, or to answer a question. */
export interface PendingAdd {
  collection: CollectionSummary;
  spot: CollectionSpot;
  /** What has been answered already, which the answers given now go over. */
  answers: CollectionAnswers;
  /** The device to pick before others that are as good. */
  first?: string;
  /** The person asked to choose what it connects to, so that everything there
   *  is to choose is shown before it is added. */
  choosing: boolean;
  /** Opened to be changed once its scripts are read, and not added. */
  editing?: boolean;
  /** Everything there is to choose; null while its scripts are to be read. */
  questions: CollectionChoice[] | null;
  /** Why the last try did not work. */
  failure: string | null;
}

/** Asked before one that is open is closed. */
export interface Closing {
  id: string;
  name: string;
  /** What there is to know before it is saved; null while it is its changes that would go. */
  look: LookFirst | null;
  /** The offers to save too that are taken. */
  also: [string, string][];
  /** What stays in the project when its changes are dropped. */
  stays: Stays[];
  /** Why it cannot go back in the driver it is in, as it now is. */
  refused?: { why: string; places: Misfit[] };
  /** It is to be saved as one of your own, and not where it is. */
  asMine?: boolean;
}

interface CollectionsStore extends CollectionList {
  /** A list has been read; before that there is nothing to say about it. */
  loaded: boolean;
  /** Why the list could not be read. */
  error: string | null;
  /** Everything in one, by its version, read when it is first drawn. */
  contents: Record<string, CollectionContents>;
  added: AddedCollection[];
  /** What belongs to each one that is open to be changed. */
  open: OpenParts[];
  /** The device whose page the Collections tab was opened from, for the next one added. */
  cameFrom: string;
  /** The list of them is open, on the Collections tab. */
  addedOpen: boolean;
  saving: SavingParts | null;
  adding: PendingAdd | null;
  /** One that was added, open to be connected. */
  connecting: AddedCollection | null;
  /** One that is open to be changed, about to be closed. */
  closing: Closing | null;
  /** What has been picked so far, by the window it was picked in. */
  drafts: Record<string, Draft>;
  /** What the server is doing to the project; nothing can be edited meanwhile. */
  busy: string | null;

  load: () => Promise<void>;
  /** Everything in one as it is now, which can be a newer version. */
  loadContents: (collection: CollectionSummary) => Promise<CollectionContents>;
  loadAdded: () => Promise<void>;
  startSaving: (picked: Partial<PickedParts>, name: string) => void;
  stopSaving: () => void;
  stopAdding: () => void;
  startConnecting: (one: AddedCollection) => void;
  stopConnecting: () => void;
  /** Keep what is picked in a window, or forget it. */
  keepDraft: (window: string, draft: Draft | null) => void;
}

/** Every collection there is to add, one's own first. */
export const allCollections = ({ collections, drivers }: Pick<CollectionList, "collections" | "drivers">): CollectionSummary[] =>
  [...collections, ...drivers.flatMap((driver) => driver.collections)];

/** The windows that questions are answered in. */
export const addingWindow = ({ collection }: PendingAdd) => `add ${collection.id}`;
export const connectingWindow = (id: string) => `connect ${id}`;

/** How often the list of what was added has been asked for: only the last
 *  answer asked for is of the project as it is. */
let addedAsked = 0;

const NOTHING_PICKED: PickedParts = { page: "", controls: null, macros: [], scripts: [], also: [] };

export const useCollectionsStore = create<CollectionsStore>((set, get) => ({
  collections: [],
  unusable: [],
  drivers: [],
  loaded: false,
  error: null,
  contents: {},
  added: [],
  open: [],
  cameFrom: "",
  addedOpen: false,
  saving: null,
  adding: null,
  connecting: null,
  closing: null,
  drafts: readAnswers(),
  busy: null,

  load: async () => {
    try {
      const held = await api.listCollections();
      const versions = new Set(allCollections(held).map((c) => c.version));
      const contents = Object.fromEntries(Object.entries(get().contents).filter(([version]) => versions.has(version)));
      set({ ...held, contents, loaded: true, error: null });
    } catch (e) {
      set({ error: parseApiError(e) });
    }
  },

  loadContents: async ({ id, version }) => {
    const held = get().contents[version];
    if (held) return held;
    const contents = await api.getCollection(id);
    set((s) => ({ contents: { ...s.contents, [contents.version]: contents } }));
    return contents;
  },

  loadAdded: async () => {
    const mine = ++addedAsked;
    try {
      const { added, open } = await api.listAddedCollections();
      if (mine === addedAsked) set({ added, open });
    } catch {
      // The project was replaced or the server is away: the list is read
      // again when the project is.
    }
  },

  startSaving: (picked, name) => set({ saving: { picked: { ...NOTHING_PICKED, ...picked }, name } }),
  stopSaving: () => set({ saving: null }),
  stopAdding: () => set({ adding: null }),
  startConnecting: (connecting) => set({ connecting }),
  stopConnecting: () => set({ connecting: null }),
  keepDraft: (window, draft) => set(({ drafts: { [window]: _old, ...others } }) => (
    { drafts: keepAnswers(draft ? { ...others, [window]: draft } : others) }
  )),
}));
