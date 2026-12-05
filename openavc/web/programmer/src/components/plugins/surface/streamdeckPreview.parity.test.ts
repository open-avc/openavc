import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import {
  SURFACE_ACTIONS, STRIP_WIDTH, baseLevel, deckAssignment, deckNumber, defaultZonesFromDials,
  effectivePageCount, idleDimSetting, infoIdleMode, layOutZones, lockedKeyIndexes, meterDraws,
  meterRange, networkDeckKey, pageNumber, ruleLevel, slotNumber, stripIdleMode, virtualEntrySerial,
} from "./deckReaders";

// What a Stream Deck does with its settings, as the Stream Deck plugin's own
// readers answer: tests/fixtures/streamdeck_preview_cases.json is a copy of
// openavc-plugins' file of the same name, whose answers its
// tests/test_streamdeck_preview_cases.py writes from the plugin's readers and
// checks, along with this copy. Each case here runs the view's copy of the
// reader (deckReaders.ts). A failing case is the view previewing a deck
// differently from how the deck runs it. Read off disk: vitest runs with
// openavc/web/programmer as its cwd.
type Obj = Record<string, unknown>;
type Case = Obj & { name?: string };

const corpus = JSON.parse(
  readFileSync(resolve(process.cwd(), "../../../tests/fixtures/streamdeck_preview_cases.json"), "utf-8")
) as Record<string, Case[]> & { action_kinds: string[]; strip_width: number };

function nameOf(c: Case): string {
  return c.name ?? JSON.stringify(c.value ?? c.entry);
}

// A zone without the fields it leaves empty, which the deck reads as left out.
function trimmed(zone: object): Obj {
  return Object.fromEntries(
    Object.entries(zone).filter(([, v]) => v !== undefined && v !== null && v !== "")
  );
}

function label(entry: Obj | undefined): unknown {
  return entry === undefined ? null : (entry.label ?? null);
}

// Each section: what the view's copy answers for a case, in the case's own fields.
const SECTIONS: Record<string, (c: Case) => Obj> = {
  numbers: (c) => ({ number: deckNumber(c.value) }),
  slots: (c) => ({ slot: slotNumber(c.value) }),
  pages: (c) => ({ page: pageNumber(c.value) }),
  keys: (c) => {
    const view = c.view as Obj;
    const pages = effectivePageCount(view);
    return {
      page_count: pages,
      locked: [...lockedKeyIndexes(view)].sort((a, b) => a - b),
      runs: Array.from({ length: pages + 1 }, (_, page) =>
        Array.from({ length: c.key_count as number }, (_, key) =>
          label(deckAssignment(view, key, page))
        )
      ),
    };
  },
  info_screens: (c) => ({ idle: infoIdleMode(c.info) }),
  strip_screens: (c) => ({ idle: stripIdleMode(c.view as Obj) }),
  base_levels: (c) => ({ level: baseLevel(c.config as Obj, c.serial as string) }),
  idle_dims: (c) => ({ setting: idleDimSetting(c.idle_dim) }),
  auto_brightness: (c) => ({
    levels: Array.isArray(c.rules) ? c.rules.map(ruleLevel).filter((l) => l !== null) : [],
  }),
  meters: (c) => ({ draws: meterDraws(c.meter, c.bounds), range: meterRange(c.meter, c.bounds) }),
  zones: (c) => ({
    zones: layOutZones(c.view as Obj, c.dial_count as number, c.width as number).map((z) => [z.x, z.w]),
  }),
  dial_zones: (c) => ({
    zones: defaultZonesFromDials((c.view as Obj).dials, c.dial_count as number).map(trimmed),
  }),
  virtual_serials: (c) => ({ serial: virtualEntrySerial(c.entry) }),
  network_keys: (c) => ({ key: networkDeckKey(c.entry) }),
};

describe("the Stream Deck view previews a deck as the deck runs it", () => {
  it("has every section the plugin answers", () => {
    for (const section of Object.keys(SECTIONS)) expect(corpus[section]?.length).toBeGreaterThan(0);
  });

  it("offers the action types a deck runs", () => {
    expect(SURFACE_ACTIONS).toEqual(corpus.action_kinds);
  });

  it("lays the strip out on the width the deck takes when it cannot say", () => {
    expect(STRIP_WIDTH).toBe(corpus.strip_width);
  });

  for (const [section, read] of Object.entries(SECTIONS)) {
    describe(section, () => {
      for (const c of corpus[section] ?? []) {
        it(nameOf(c), () => {
          const answer = read(c);
          const expected = Object.fromEntries(Object.keys(answer).map((k) => [k, c[k]]));
          expect(answer).toEqual(expected);
        });
      }
    });
  }
});
