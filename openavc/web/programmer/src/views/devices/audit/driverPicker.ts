/**
 * "Which driver?": the manufacturer, model and driver lists, built from the
 * community catalog and the drivers this system already has.
 *
 * Built from the Community browser's own helpers (a driver fans out into one
 * entry per manufacturer it lists models for), so the audit offers a driver
 * under exactly the brands the browser shows it under. Drivers the catalog
 * does not list (imported by the person, or built into OpenAVC) join under
 * their own manufacturer.
 */
import { expandDriverToCards } from "../../../components/driver-builder/CommunityBrowser";
import { blockedByPlatform } from "../../../components/shared/catalogUpdates";
import { hasUpdate } from "../../../api/types";
import type { CommunityDriver, ConfidenceLevel, DriverInfo, InstalledDriver } from "../../../api/types";
import { CONFIDENCE_WORDS, confidenceRank } from "../../../components/shared/confidenceLevels";
import { modelKey, sameModel } from "../../../components/shared/modelKey";

export type DriverSource = "catalog" | "imported" | "built_in";
export type ModelConfidence = ConfidenceLevel;

export interface DriverOption {
  id: string;
  name: string;
  /** The manufacturer this entry is listed under. */
  brand: string;
  /** The models the driver lists for that manufacturer. */
  models: string[];
  /** The strongest confidence the driver gives any model of this manufacturer. */
  confidence: ModelConfidence | null;
  /** The confidence the driver gives each listed model, by its `modelKey`. */
  modelConfidence: Record<string, ModelConfidence>;
  /** A driver named for another manufacturer (a generic protocol driver). */
  isVia: boolean;
  verified: boolean;
  source: DriverSource;
  installed: boolean;
  installedVersion: string;
  catalogVersion: string;
  updateAvailable: boolean;
  /** The OpenAVC version the driver needs, when this system is older. */
  blockedBy: string;
  /** The catalog path an install fetches ("" when not in the catalog). */
  file: string;
  minPlatform?: string;
  deprecated: boolean;
}

const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

/** Each model's confidence under one manufacturer. A driver that names one
 *  manufacturer only is shown under that name, whatever case its model
 *  groups spell it in, so every group counts there. */
function confidenceByModel(
  groups: CommunityDriver["compatible_models"],
  brand: string,
): Record<string, ModelConfidence> {
  const list = groups ?? [];
  const single = new Set(list.map((g) => g.manufacturer.trim().toLowerCase())).size <= 1;
  const out: Record<string, ModelConfidence> = {};
  for (const group of list) {
    if (!single && !same(group.manufacturer, brand)) continue;
    const confidence = group.confidence as ModelConfidence;
    for (const model of group.models ?? []) {
      const key = modelKey(model);
      const held = out[key];
      if (!held || confidenceRank(confidence) > confidenceRank(held)) {
        out[key] = confidence;
      }
    }
  }
  return out;
}

/** The confidence to show for a driver: the chosen model's, when one is
 *  chosen and listed. With no model chosen there is none to show: the
 *  catalog gives confidence per model. */
export function optionConfidence(o: DriverOption, model: string | null): ModelConfidence | null {
  if (!model) return null;
  return o.modelConfidence[modelKey(model)] ?? null;
}

/** Every entry the picker can offer: catalog drivers per brand, then the
 *  installed drivers the catalog does not list. */
export function buildDriverOptions(
  catalog: CommunityDriver[],
  registered: DriverInfo[],
  installed: InstalledDriver[],
  runningVersion: string,
): DriverOption[] {
  const registeredById = new Map(registered.map((d) => [d.id, d]));
  const inRepo = new Set(installed.map((d) => d.id));
  const out: DriverOption[] = [];
  const catalogIds = new Set<string>();
  for (const driver of catalog) {
    catalogIds.add(driver.id);
    const reg = registeredById.get(driver.id);
    // A deprecated driver is offered only where it is already installed.
    if (driver.deprecated && !reg) continue;
    for (const card of expandDriverToCards(driver)) {
      out.push({
        id: driver.id,
        name: driver.name,
        brand: card.brand,
        models: card.brandModels,
        confidence: card.brandConfidence,
        modelConfidence: confidenceByModel(driver.compatible_models, card.brand),
        isVia: card.isViaCard,
        verified: !!driver.verified,
        source: "catalog",
        installed: !!reg,
        installedVersion: reg?.version ?? "",
        catalogVersion: driver.version,
        updateAvailable: !!reg && hasUpdate(reg.version ?? "", driver.version),
        blockedBy: blockedByPlatform(runningVersion, driver.min_platform_version),
        file: driver.file,
        minPlatform: driver.min_platform_version,
        deprecated: !!driver.deprecated,
      });
    }
  }
  for (const reg of registered) {
    if (catalogIds.has(reg.id)) continue;
    // The same fan-out as a catalog driver, from the models the driver lists.
    const cards = expandDriverToCards({
      id: reg.id,
      name: reg.name || reg.id,
      manufacturer: reg.manufacturer || "Other",
      compatible_models: reg.compatible_models,
    } as CommunityDriver);
    for (const card of cards) {
      out.push({
        id: reg.id,
        name: reg.name || reg.id,
        brand: card.brand,
        models: card.brandModels,
        confidence: card.brandConfidence,
        modelConfidence: confidenceByModel(reg.compatible_models, card.brand),
        isVia: card.isViaCard,
        verified: false,
        source: inRepo.has(reg.id) ? "imported" : "built_in",
        installed: true,
        installedVersion: reg.version ?? "",
        catalogVersion: "",
        updateAvailable: false,
        blockedBy: "",
        file: "",
        deprecated: false,
      });
    }
  }
  return out;
}

/** Every manufacturer, once each, alphabetical. */
export function manufacturers(options: DriverOption[]): string[] {
  const seen = new Map<string, string>();
  for (const o of options) {
    const key = o.brand.trim().toLowerCase();
    if (key && !seen.has(key)) seen.set(key, o.brand.trim());
  }
  return [...seen.values()].sort((a, b) => a.localeCompare(b));
}

/** The models the drivers list for one manufacturer, once each however the
 *  drivers spell it (`modelKey`). */
export function modelsFor(options: DriverOption[], brand: string): string[] {
  const seen = new Map<string, string>();
  for (const o of options) {
    if (!same(o.brand, brand)) continue;
    for (const m of o.models) {
      const key = modelKey(m);
      if (key && !seen.has(key)) seen.set(key, m.trim());
    }
  }
  return [...seen.values()].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
}

/** The listed model a typed one is, however it is spelled, or null when no
 *  driver lists it. The report asks the same rule of the driver chosen. */
export function listedModel(options: DriverOption[], brand: string, typed: string): string | null {
  return modelsFor(options, brand).find((m) => sameModel(m, typed)) ?? null;
}

/**
 * The drivers for a manufacturer, and for one of its models when ``model`` is
 * given (null: every driver of that manufacturer, for "My model is not
 * listed"). The manufacturer's own drivers come before generic ones, then the
 * strongest confidence, then the name.
 */
export function driversFor(
  options: DriverOption[],
  brand: string,
  model: string | null,
): DriverOption[] {
  const picked = options.filter(
    (o) =>
      same(o.brand, brand) &&
      (model === null || o.models.some((m) => sameModel(m, model))),
  );
  const seen = new Set<string>();
  return picked
    .sort(
      (a, b) =>
        Number(a.isVia) - Number(b.isVia) ||
        confidenceRank(b.confidence) - confidenceRank(a.confidence) ||
        a.name.localeCompare(b.name),
    )
    .filter((o) => (seen.has(o.id) ? false : (seen.add(o.id), true)));
}

export interface Preselection {
  brand: string;
  /** null when no listed model matches what the device reported. */
  model: string | null;
  driverId: string;
}

/**
 * What to select first: the driver the verdict identified (or its first
 * candidate), under the manufacturer the device reported when that driver
 * lists it, and the model the device reported when that driver lists it.
 */
export function preselect(
  options: DriverOption[],
  verdictDriver: string | null,
  candidates: string[],
  reported: { manufacturer?: string | null; model?: string | null },
  replies: string[] = [],
): Preselection | null {
  const driverId = verdictDriver || candidates[0] || "";
  if (!driverId) return null;
  const entries = options.filter((o) => o.id === driverId);
  if (entries.length === 0) return null;
  const maker = reported.manufacturer ?? "";
  const entry =
    entries.find((o) => maker && same(o.brand, maker)) ??
    entries.find((o) => !o.isVia) ??
    entries[0];
  const model =
    matchModel(entry.models, reported.model ?? "") ?? modelNamedIn(entry.models, replies);
  return { brand: entry.brand, model, driverId };
}

function words(text: string): string[] {
  return text.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
}

/**
 * The listed model a device's reply names: every word of the model, in order,
 * among the reply's words ("Connect Series 352D" in "Connect Series Model 352D",
 * never "Connect Series 352", whose 352 is not a word there), or every word of
 * the part number in its parentheses. The model with the most words matched
 * wins; two that tie name nothing.
 */
export function modelNamedIn(models: string[], replies: string[]): string | null {
  const said = replies.map(words);
  const inOrder = (want: string[], have: string[]) => {
    let at = 0;
    for (const w of have) if (w === want[at]) at++;
    return at === want.length;
  };
  // A listing may carry its part number in parentheses ("Control Pro
  // (TAV-CHAZY-CLTPRO)"), and a greeting may name only that.
  const forms = (m: string) => {
    const part = /\(([^()]+)\)\s*$/.exec(m)?.[1];
    return part ? [words(m), words(part)] : [words(m)];
  };
  const found = models
    .map((m) => ({
      m,
      w: forms(m)
        .filter((w) => w.length > 0 && said.some((have) => inOrder(w, have)))
        .sort((a, b) => b.length - a.length)[0] ?? [],
    }))
    .filter(({ w }) => w.length > 0)
    .sort((a, b) => b.w.length - a.w.length);
  if (found.length === 0) return null;
  if (found.length > 1 && found[1].w.length === found[0].w.length) return null;
  return found[0].m;
}

/**
 * What the person picked, when they come back to "Which driver?": the
 * manufacturer and model they entered, and the driver they chose while it has
 * not connected yet (or their answer that there is none). Null on a first
 * visit, and after Test another driver, where the step starts again from the
 * network check's pick. A null model is "My model is not listed".
 */
export function returningPick(
  options: DriverOption[],
  entered: { manufacturer?: string; model?: string } | undefined,
  pendingDriver: string | null,
  noDriver: boolean,
): { brand: string; model: string | null; typedModel: string; driverId: string } | null {
  const maker = entered?.manufacturer?.trim() ?? "";
  if (!maker || (!pendingDriver && !noDriver)) return null;
  const brand = manufacturers(options).find((b) => same(b, maker));
  if (!brand) return null;
  const typed = entered?.model?.trim() ?? "";
  const listed = listedModel(options, brand, typed);
  return {
    brand,
    model: listed ?? (typed ? null : ""),
    typedModel: listed ? "" : typed,
    driverId: pendingDriver ?? "",
  };
}

/** The listed model a reported model string names, if any. A device often
 *  reports more than the model ("DM75E AllShare1.0"), so a listed model the
 *  report starts with, followed by a space, counts. */
export function matchModel(models: string[], reported: string): string | null {
  const text = reported.trim().toLowerCase();
  if (!text) return null;
  const exact = models.find((m) => sameModel(m, reported));
  if (exact) return exact;
  const prefixed = models
    .filter((m) => text.startsWith(`${m.trim().toLowerCase()} `))
    .sort((a, b) => b.length - a.length);
  return prefixed[0] ?? null;
}

/** What the driver row offers: an installed driver runs as it is (an
 *  update this system is too old for is simply not offered); one that is
 *  not installed can be, unless it needs a newer OpenAVC. */
export function installState(
  o: DriverOption,
): "installed" | "install" | "update" | "blocked" | "unavailable" {
  if (o.installed) return o.updateAvailable && !o.blockedBy ? "update" : "installed";
  if (!o.file) return "unavailable";
  return o.blockedBy ? "blocked" : "install";
}

/** The confidence the catalog gives a model, in Browse Drivers' words. */
export function confidenceText(c: ModelConfidence | null): string {
  if (!c || !(c in CONFIDENCE_WORDS)) return "";
  return `${CONFIDENCE_WORDS[c]} ${c === "untested" ? "on" : "for"} this model`;
}
