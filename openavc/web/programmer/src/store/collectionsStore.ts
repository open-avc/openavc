/**
 * The collections kept on this system, what has been added to this project,
 * and what the collection dialogs are on (components/collections/).
 *
 * Changing the project (adding one, connecting it, taking it out) is
 * store/collectionChanges.ts.
 */
import { create } from "zustand";
import * as api from "../api/collectionsClient";
import type {
  AddedCollection,
  CollectionChoice,
  CollectionContents,
  CollectionList,
  CollectionSummary,
  PickedParts,
} from "../api/collectionsClient";
import { parseApiError } from "../api/errors";

/** Where to put a collection's controls: a page, and on it where they were
 *  dropped, in percent of the page, and the container that takes them. */
export interface CollectionSpot {
  page: string;
  x?: number;
  y?: number;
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
  /** What is asked; null while its scripts are to be read. */
  questions: CollectionChoice[] | null;
  /** Why the last try did not work. */
  failure: string | null;
}

interface CollectionsStore extends CollectionList {
  /** A list has been read; before that there is nothing to say about it. */
  loaded: boolean;
  /** Why the list could not be read. */
  error: string | null;
  /** Everything in one, by its version, read when it is first drawn. */
  contents: Record<string, CollectionContents>;
  added: AddedCollection[];
  saving: SavingParts | null;
  adding: PendingAdd | null;
  /** What the server is doing to the project; nothing can be edited meanwhile. */
  busy: string | null;

  load: () => Promise<void>;
  /** Everything in one as it is now, which can be a newer version. */
  loadContents: (collection: CollectionSummary) => Promise<CollectionContents>;
  loadAdded: () => Promise<void>;
  startSaving: (picked: Partial<PickedParts>, name: string) => void;
  stopSaving: () => void;
  stopAdding: () => void;
}

const NOTHING_PICKED: PickedParts = { page: "", controls: null, macros: [], scripts: [], also: [] };

export const useCollectionsStore = create<CollectionsStore>((set, get) => ({
  collections: [],
  unusable: [],
  loaded: false,
  error: null,
  contents: {},
  added: [],
  saving: null,
  adding: null,
  busy: null,

  load: async () => {
    try {
      const { collections, unusable } = await api.listCollections();
      const versions = new Set(collections.map((c) => c.version));
      const contents = Object.fromEntries(Object.entries(get().contents).filter(([version]) => versions.has(version)));
      set({ collections, unusable, contents, loaded: true, error: null });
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
    try {
      set({ added: await api.listAddedCollections() });
    } catch {
      // The project was replaced or the server is away: the list is read
      // again when the project is.
    }
  },

  startSaving: (picked, name) => set({ saving: { picked: { ...NOTHING_PICKED, ...picked }, name } }),
  stopSaving: () => set({ saving: null }),
  stopAdding: () => set({ adding: null }),
}));
