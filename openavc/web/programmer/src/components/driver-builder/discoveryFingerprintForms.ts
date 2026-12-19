// The short and long forms of a discovery fingerprint. A fingerprint with only
// its required field set is written as that field alone, so the YAML an edit
// writes stays minimal; the editor reads either form as the long one.
import type {
  DriverDiscoveryMdnsFingerprint,
  DriverDiscoveryPython,
  DriverDiscoverySsdpFingerprint,
} from "../../api/types";

/** The object with its undefined members left out. */
function withoutUnset<T extends object>(value: T): Partial<T> {
  return Object.fromEntries(
    Object.entries(value).filter(([, member]) => member !== undefined),
  ) as Partial<T>;
}

/** A TXT filter that names at least one key, else undefined. */
function namedTxt<T extends object>(txt: T | undefined): T | undefined {
  return txt && Object.keys(txt).length > 0 ? txt : undefined;
}

export const readMdns = (raw: string | DriverDiscoveryMdnsFingerprint) =>
  typeof raw === "string" ? { service: raw } : raw;

/** An mDNS entry with its empty options left out: the service alone when no
 *  option is set. */
export function writeMdns(
  fp: DriverDiscoveryMdnsFingerprint,
): string | DriverDiscoveryMdnsFingerprint {
  const options = withoutUnset({
    txt: namedTxt(fp.txt),
    instance_pattern: fp.instance_pattern || undefined,
    cross_vendor: fp.cross_vendor || undefined,
  });
  return Object.keys(options).length === 0 ? fp.service : { service: fp.service, ...options };
}

export const readSsdp = (raw: string | DriverDiscoverySsdpFingerprint) =>
  typeof raw === "string" ? { device_type: raw } : raw;

export const writeSsdp = (fp: DriverDiscoverySsdpFingerprint) =>
  fp.cross_vendor || fp.model || fp.manufacturer || fp.friendly_name
    ? fp
    : fp.device_type;

export const readPython = (raw: string | DriverDiscoveryPython) =>
  typeof raw === "string" ? { file: raw } : raw;

export const writePython = (fp: DriverDiscoveryPython) =>
  fp.cross_vendor ? fp : fp.file;

/** The fingerprint lists a row is added to and typed into on the Discovery
 *  tab. */
const ROW_LISTS = ["mdns", "ssdp", "amx_ddp", "ws_discovery"] as const;

/** A value with nothing written in it. */
function unwritten(value: unknown): boolean {
  if (value === undefined || value === null || value === false) return true;
  if (typeof value === "string") return value.trim() === "";
  if (Array.isArray(value)) return value.length === 0;
  if (typeof value === "object") return Object.values(value).every(unwritten);
  return false;
}

/** The driver as a save sends it: a fingerprint row that was added and has
 *  nothing written in it is left out, and a list left with no row with it.
 *  The discovery reader refuses an empty service or device type, and the
 *  row stays on the tab while it is typed into, so it is dropped here rather
 *  than on each change. A row with anything written in it is sent as it is,
 *  so a missing service is named rather than the row lost. */
export function withoutBlankFingerprintRows<T extends { discovery?: object }>(draft: T): T {
  const discovery = draft.discovery as Record<string, unknown> | undefined;
  if (!discovery) return draft;
  const kept: Record<string, unknown> = { ...discovery };
  let dropped = false;
  for (const list of ROW_LISTS) {
    const rows = discovery[list];
    if (!Array.isArray(rows) || !rows.some(unwritten)) continue;
    dropped = true;
    const written = rows.filter((row) => !unwritten(row));
    if (written.length > 0) kept[list] = written;
    else delete kept[list];
  }
  if (!dropped) return draft;
  return { ...draft, discovery: Object.keys(kept).length > 0 ? kept : undefined };
}
