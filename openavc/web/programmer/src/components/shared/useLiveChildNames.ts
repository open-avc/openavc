import { useMemo } from "react";
import { liveChildNames } from "../../api/liveChildNames";
import type { ChildEntitiesListResponse } from "../../api/types";
import { useConnectionStore } from "../../store/connectionStore";

/** What each of one device's children is called now, keyed
 *  `<type>.<padded id>`, in the order the Child Entities panel and a command's
 *  child picker use (`liveChildNames`): the project's name, else the name the
 *  device reports, read live, else the type and the id.
 *
 *  It follows live state through one string, so a tick that renames nothing
 *  redraws nothing. The UI Builder's Value picker reads its names here. */
export function useLiveChildNames(
  resp: ChildEntitiesListResponse | null,
  deviceId: string,
): Map<string, string> {
  const key = useConnectionStore((s) =>
    resp && deviceId ? JSON.stringify([...liveChildNames(resp, s.liveState, deviceId)]) : "",
  );
  return useMemo(
    () => new Map<string, string>(key ? (JSON.parse(key) as [string, string][]) : []),
    [key],
  );
}
