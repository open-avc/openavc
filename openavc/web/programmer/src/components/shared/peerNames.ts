import { useEffect, useState } from "react";
import { getTunnelPrefix } from "../../api/restClient";

/**
 * The Inter-System peers' names by instance id (`GET /api/isc/instances`),
 * read when `wanted` (there is a peer's key to list). Empty until then, or
 * when they cannot be read, so a group is headed by the peer's id.
 */
export function usePeerNames(wanted: boolean): Readonly<Record<string, string>> {
  const [names, setNames] = useState<Readonly<Record<string, string>>>({});
  useEffect(() => {
    if (!wanted) return;
    let current = true;
    fetch(`${getTunnelPrefix()}/api/isc/instances`)
      .then((res) => (res.ok ? res.json() : null))
      .then((body) => {
        if (current && Array.isArray(body?.instances)) setNames(namesOf(body.instances));
      })
      .catch(() => undefined);
    return () => {
      current = false;
    };
  }, [wanted]);
  return names;
}

/** Each listed peer's name by its instance id; one without both is left out. */
export function namesOf(instances: readonly unknown[]): Record<string, string> {
  const names: Record<string, string> = {};
  for (const instance of instances) {
    const { instance_id: id, name } = (instance ?? {}) as { instance_id?: unknown; name?: unknown };
    if (typeof id !== "string" || typeof name !== "string") continue;
    if (name) names[id] = name;
  }
  return names;
}
