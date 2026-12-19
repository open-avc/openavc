/**
 * What the state key picker (VariableKeyPicker) calls a device's keys: the
 * driver's label for each of its properties, and for a sub-unit's key the
 * sub-unit's name and the property's label ("Lectern · Mute"). A sub-unit is
 * named as the Child Entities panel and the UI Builder's Value picker name it
 * (`liveChildNames`): the project's name, else the name the device reports,
 * read live, else the type and the id.
 *
 * What is fetched (the property labels and the sub-units) is kept for the
 * session, read the first time a picker opens. The per-device endpoints are
 * read because a driver that builds its properties per instance lists them on
 * the live instance only. A device that could not be read shows each key's
 * own name. The names are worked out from live state each time the picker's
 * rows are, so a name the device reports after the fetch, or changes, shows.
 */
import { getDevice, listChildEntities } from "../../api/restClient";
import { liveChildNames } from "../../api/liveChildNames";
import type { ChildEntitiesListResponse } from "../../api/types";

/** What one device's key labels are made from. */
export interface DeviceLabelSource {
  /** The driver's label for each of the device's own properties. */
  properties: Record<string, string>;
  /** The device's sub-units as fetched; null when they could not be read. */
  children: ChildEntitiesListResponse | null;
}

const sources = new Map<string, DeviceLabelSource>();
const inflight = new Map<string, Promise<void>>();

const NOTHING: DeviceLabelSource = { properties: {}, children: null };

/** Read what a device's labels are made from, once a session. */
export function fetchDeviceLabelSource(deviceId: string): Promise<void> {
  if (sources.has(deviceId)) return Promise.resolve();
  const running = inflight.get(deviceId);
  if (running) return running;
  const fetching = Promise.all([getDevice(deviceId), listChildEntities(deviceId).catch(() => null)])
    .then(([info, children]) => {
      sources.set(deviceId, { properties: propertyLabels(info.driver_info), children });
    })
    .catch(() => {
      sources.set(deviceId, NOTHING);
    })
    .finally(() => {
      inflight.delete(deviceId);
    });
  inflight.set(deviceId, fetching);
  return fetching;
}

function propertyLabels(driverInfo: unknown): Record<string, string> {
  const vars = (driverInfo as { state_variables?: Record<string, { label?: string }> } | undefined)
    ?.state_variables ?? {};
  const labels: Record<string, string> = {};
  for (const [key, def] of Object.entries(vars)) {
    if (def?.label) labels[key] = def.label;
  }
  return labels;
}

/** Each of a device's keys after `device.<id>.` that has a label, with it. */
export function deviceKeyLabels(
  source: DeviceLabelSource,
  liveState: Record<string, unknown>,
  deviceId: string,
): Record<string, string> {
  const labels = { ...source.properties };
  const kids = source.children;
  if (!kids) return labels;
  const names = liveChildNames(kids, liveState, deviceId);
  for (const [ctype, tdef] of Object.entries(kids.child_entity_types ?? {})) {
    for (const child of kids.children?.[ctype] ?? []) {
      const childKey = `${ctype}.${child.local_id_padded}`;
      const name = names.get(childKey) ?? childKey;
      const schema = child.schema ?? tdef.state_variables ?? {};
      for (const [prop, def] of Object.entries(schema)) {
        labels[`${childKey}.${prop}`] = `${name} · ${def?.label || prop}`;
      }
    }
  }
  return labels;
}

/** A reader of each device's labels against one copy of live state, each
 *  device worked out once, on its first read; undefined for a device not
 *  read yet. */
export function deviceLabelsReader(
  liveState: Record<string, unknown>,
): (deviceId: string) => Record<string, string> | undefined {
  const worked = new Map<string, Record<string, string>>();
  return (deviceId) => {
    const source = sources.get(deviceId);
    if (!source) return undefined;
    let labels = worked.get(deviceId);
    if (!labels) {
      labels = deviceKeyLabels(source, liveState, deviceId);
      worked.set(deviceId, labels);
    }
    return labels;
  };
}
