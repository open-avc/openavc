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
