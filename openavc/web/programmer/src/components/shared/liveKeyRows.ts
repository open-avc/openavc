// The state key picker's rows for the keys in live state (VariableKeyPicker):
// a device's, the system's, a plugin's, a peer's and a ui. override's, each
// under the group its first part names. Pure, so each row is tested without
// React.

/** One row of the picker: the key, what it is called, and the group it is under. */
export interface KeyRow {
  key: string;
  label: string;
  group: string;
  groupDesc: string;
  deviceName?: string;
}

/** What the rows are named by: each device's name, a device's driver labels
 *  for its properties once read, each Inter-System peer's name, and each
 *  macro's. */
export interface LiveKeyNames {
  devices: Readonly<Record<string, string>>;
  deviceLabels: (deviceId: string) => Readonly<Record<string, string>> | undefined;
  peers: Readonly<Record<string, string>>;
  macros: Readonly<Record<string, string>>;
}

/** Where a `ui.` key's element is: the keys the project already offers, the
 *  elements it has, and the page each is on. */
export interface UiPlaces {
  offered: ReadonlySet<string>;
  elements: ReadonlySet<string>;
  pageNames: Readonly<Record<string, string>>;
}

type Row = Omit<KeyRow, "key">;

/** Each one's name, by its id. */
export function namesById(items: readonly { id: string; name: string }[] | undefined): Record<string, string> {
  return Object.fromEntries((items ?? []).map((item) => [item.id, item.name]));
}

/** The name of the page each element is on, by the element's id. */
export function pageNamesOf(pages: readonly { name: string; elements?: readonly { id: string }[] }[]): Record<string, string> {
  return Object.fromEntries(pages.flatMap((page) => (page.elements ?? []).map((el) => [el.id, page.name])));
}

/** A device's property, labelled by its driver's name for it once read; the
 *  full key still shows under it, so nothing is hidden. */
function deviceRow([, id = "", ...rest]: readonly string[], names: LiveKeyNames): Row {
  const property = rest.join(".");
  return {
    label: names.deviceLabels(id)?.[property] || property,
    group: `device:${id}`,
    groupDesc: "Live hardware state reported by this device",
    deviceName: names.devices[id] || id,
  };
}

function pluginRow([, id = "", ...rest]: readonly string[]): Row {
  return { label: rest.join("."), group: `plugin:${id}`, groupDesc: "State from a running plugin", deviceName: id };
}

/** How far a macro is (`system.macro.<id>.<property>`), in words. */
const MACRO_PROPERTIES: Readonly<Record<string, string>> = {
  running: "Running",
  progress: "Progress, 0 to 100",
  step: "Step it is on",
};

function systemRow([, first, id = "", ...property]: readonly string[], names: LiveKeyNames): Row {
  if (first === "macro") {
    return {
      label: MACRO_PROPERTIES[property.join(".")] ?? property.join("."),
      group: `macro:${id}`,
      groupDesc: "How far this macro is, for a label, a gauge or a level meter",
      deviceName: names.macros[id] || id,
    };
  }
  return systemValueRow([first, id, ...property].filter(Boolean));
}

function systemValueRow(rest: readonly string[]): Row {
  return { label: rest.join("."), group: "system", groupDesc: "System-level values (uptime, status)" };
}

/** A peer's key, `isc.<peer>.<key>`: by the key it shares, under the peer's
 *  name (its instance id until the name is known). */
function peerRow([, peer = "", ...rest]: readonly string[], names: LiveKeyNames): Row {
  return {
    label: rest.join("."),
    group: `isc:${peer}`,
    groupDesc: "State this peer shares through Inter-System",
    deviceName: names.peers[peer] || peer,
  };
}

const LIVE_ROWS = new Map<string, (parts: readonly string[], names: LiveKeyNames) => Row>([
  ["device", deviceRow],
  ["plugin", pluginRow],
  ["system", systemRow],
  ["isc", peerRow],
]);

/** The row for a live key of a device, the system, a plugin or a peer, or null for any other. */
export function liveKeyRow(key: string, names: LiveKeyNames): KeyRow | null {
  const parts = key.split(".");
  const row = LIVE_ROWS.get(parts[0] ?? "");
  return row ? { key, ...row(parts, names) } : null;
}

/** The row for a `ui.` key the project does not already offer, or null. */
export function uiKeyRow(key: string, places: UiPlaces): KeyRow | null {
  if (!key.startsWith("ui.") || places.offered.has(key)) return null;
  const [, elementId = "", ...rest] = key.split(".");
  return {
    key,
    label: [elementId, ...rest].join("."),
    group: places.elements.has(elementId) ? `ui:${elementId}` : "ui",
    groupDesc: "Override element appearance from macros or scripts",
    deviceName: places.pageNames[elementId] || "",
  };
}
