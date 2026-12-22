import type { HostNetworkInterface } from "../../api/restClient";
import type { Ipv4Settings } from "./useIpv4Change";

/** An interface's IPv4 settings as they are typed. */
export interface Ipv4Form {
  method: "auto" | "manual";
  address: string;
  gateway: string;
  dns: string;
}

/** What the fields start with: the saved settings, or where none are saved,
 *  what the interface is using now. */
export function ipv4FormOf({ config, ip4 }: HostNetworkInterface): Ipv4Form {
  return {
    method: config?.method === "manual" ? "manual" : "auto",
    address: config?.addresses[0] ?? ip4.addresses[0] ?? "",
    gateway: config?.gateway ?? ip4.gateway ?? "",
    dns: (config?.dns?.length ? config.dns : ip4.dns).join(", "),
  };
}

export function settingsFrom(form: Ipv4Form, connection: string): Ipv4Settings {
  return {
    connection,
    method: form.method,
    address: form.address.trim() || null,
    gateway: form.gateway.trim() || null,
    dns: form.dns.split(",").map((s) => s.trim()).filter(Boolean),
  };
}
