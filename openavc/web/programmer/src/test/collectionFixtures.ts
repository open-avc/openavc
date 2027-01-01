// Invented collections and what the server answers about them, each filled in
// with what its test does not care about.
import type {
  AddedCollection,
  CollectionAdded,
  CollectionChoice,
  CollectionPreview,
  CollectionSummary,
  LeftToDo,
  OpenParts,
} from "../api/collectionsClient";
import { ApiError } from "../api/errors";
import type { ProjectConfig, UIPage } from "../api/types";

const NONE = { control: 0, page: 0, macro: 0, script: 0, variable: 0, image: 0, theme: 0 };

const MIXER = {
  id: "mixer", name: "House Mixer", driver: "acme_mixer", driver_name: "Acme Mixer",
  children: [{ type: "zone", names: ["Bar (zone 02)"], fixed: "" }],
};

export function summary(over: Partial<CollectionSummary> = {}): CollectionSummary {
  return {
    id: "c1", name: "Zone audio", description: "", version: "v1", changed: "2026-01-01T00:00:00Z", unread: false, misfits: [], changed_here: false,
    counts: { ...NONE, control: 2, macro: 1 }, devices: [MIXER],
    spans: { landscape: { x: 0, y: 0, w: 40, h: 50 }, portrait: { x: 0, y: 0, w: 60, h: 30 } },
    ...over,
  };
}

export function preview(over: Partial<CollectionPreview> = {}): CollectionPreview {
  return {
    counts: { ...NONE, control: 2 }, devices: [MIXER], spans: {}, pages: [], images: {}, themes: {}, state: {},
    contents: [], left_out: [], offers: [], to_check: [], ...over,
  };
}

export function choice(over: Partial<CollectionChoice> = {}): CollectionChoice {
  return {
    key: "device:mixer", kind: "device", name: "House Mixer (Acme Mixer)", chosen: "", ask: true, unsure: false, settled: false, note: "", used_by: [], typed: null,
    options: [{ id: "east", name: "East Mixer", note: "" }, { id: "west", name: "West Mixer", note: "" }],
    ...over,
  };
}

/** What the server answers an add with. */
export function cameIn(over: Partial<CollectionAdded> = {}): CollectionAdded {
  return { id: "a1", name: "Zone audio", parts: { control: ["level"] }, waiting: [], problems: [], connected: {}, to_check: [], can_connect: false, not_running: [], revision: "", is_apart: false, no_room: [], ...over };
}

export function added(over: Partial<AddedCollection> = {}): AddedCollection {
  return { id: "a1", name: "Zone audio", parts: { control: ["level"] }, waiting: [], problems: [], to_check: [], can_connect: false, pages: ["Home"], uses: ["East Mixer"], devices: ["east"], collection: "c1", driver: "", ...over };
}

/** The list of what was added to a project, as the server answers it, and what is open. */
export const listed = (added: AddedCollection[], open: OpenParts[] = []) => ({ added, open });

/** One thing left to do, on the control it names. */
export function leftToDo(name: string, over: Partial<LeftToDo> = {}): LeftToDo {
  const id = name.toLowerCase();
  return { name, note: `${name} is not set yet.`, kind: "control", id, choose: false, list: false, controls: [id], ...over };
}

export const refused = (status: number, body: Record<string, unknown>) => new ApiError(status, JSON.stringify(body));

/** A project of pages alone, each with the controls named, `parent>child` for one in a container. */
export function projectOf(pages: Record<string, string[]>, over: Partial<ProjectConfig> = {}): ProjectConfig {
  const drawn = Object.entries(pages).map(([id, controls]) => ({
    id,
    name: id,
    layouts: [{ id: "wide", orientation: "landscape", primary: true, placements: {} }],
    elements: controls.map((name) => {
      const [own, parent] = name.split(">").reverse();
      return { id: own, type: "button", ...(parent ? { parent } : {}) };
    }),
  }));
  return { macros: [], scripts: [], variables: [], devices: [], ui: { pages: drawn as unknown as UIPage[] }, ...over } as unknown as ProjectConfig;
}
