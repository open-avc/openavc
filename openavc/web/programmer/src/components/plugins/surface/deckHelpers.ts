/**
 * React-free helpers for the surface editors: the edits the Stream Deck view
 * makes to a plugin's config (adding and removing a virtual deck, the network
 * deck entries it lists, the sections a deck's own layout copies). What the
 * deck itself does with a setting is deckReaders.ts, held to the plugin.
 * Companion to routingMatrixHelpers.ts next door.
 */
import { forEachNavigateTarget, infoIdleMode, isObject, objectsOf, virtualEntrySerial } from "./deckReaders";

export function addVirtualUnit(
  config: Record<string, unknown>,
  model: string
): { next: Record<string, unknown>; serial: string } {
  const entries =
    (config.virtual_decks as { model?: string; serial?: string }[] | undefined) ?? [];
  const serial = `VIRT-${Date.now().toString(36).toUpperCase()}`;
  return {
    next: { ...config, virtual_decks: [...entries, { model, serial }] },
    serial,
  };
}

// The config with the virtual deck `serial` gone: every entry that names it,
// so no later entry makes it again.
export function removeVirtualUnit(
  config: Record<string, unknown>,
  serial: string
): Record<string, unknown> {
  const entries = config.virtual_decks;
  if (!Array.isArray(entries)) return config;
  return {
    ...config,
    virtual_decks: entries.filter((e) => virtualEntrySerial(e) !== serial),
  };
}

interface NetworkDeckEntry {
  host?: string;
  port?: number;
  serial?: string;
  // The serial the unit advertises over mDNS (the dock's alias for the
  // deck). Same physical deck as `serial`; used only to suppress a
  // duplicate card and to follow the deck across address changes.
  mdns_sn?: string;
}

export function networkEntriesOf(config: Record<string, unknown>): NetworkDeckEntry[] {
  const raw = config.network_decks;
  if (!Array.isArray(raw)) return [];
  return raw.filter(
    (e): e is NetworkDeckEntry =>
      Boolean(e) && typeof e === "object" && typeof (e as NetworkDeckEntry).host === "string"
  );
}

// The sections a deck's own layout starts as a copy of: the ones the Stream
// Deck plugin reads from a deck's layout rather than the unit's settings.
export const DECK_SECTION_KEYS = [
  "buttons", "global_buttons", "auto_page", "dials", "touchscreen",
  "info_strip", "auto_brightness", "idle_dim", "page_names",
];

export type InfoScreenMode = "clock" | "blank" | "state" | "text" | "items";

// The Info Screen editor's mode for an info_strip setting: what the deck
// draws, or, while the deck still shows the clock, the kind of content the
// author picked and has not filled in yet.
export function infoScreenMode(info: unknown): InfoScreenMode {
  const idle = infoIdleMode(info);
  if (idle === "blank") return "blank";
  const cfg = isObject(info) ? info : {};
  return idle === null ? drawnMode(cfg) : pickedMode(cfg);
}

// What a drawn info screen shows: its items, else one text or state element.
function drawnMode(cfg: Record<string, unknown>): InfoScreenMode {
  if (objectsOf(cfg.items).length > 0) return "items";
  return cfg.source === "text" ? "text" : "state";
}

// The content picked for an info screen that still shows the clock.
function pickedMode(cfg: Record<string, unknown>): InfoScreenMode {
  if (cfg.source === "text" || cfg.source === "state") return cfg.source;
  return Array.isArray(cfg.items) && cfg.source !== "clock" ? "items" : "clock";
}

export function hasAnyNavigate(view: Record<string, unknown>): boolean {
  let found = false;
  forEachNavigateTarget(view, () => {
    found = true;
  });
  return found;
}
