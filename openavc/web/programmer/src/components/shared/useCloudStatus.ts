import { useEffect, useState } from "react";
import { getCloudStatus, type CloudStatus } from "../../api/restClient";
import { useCloudConnectionMark } from "./cloudPairing";

/** The server's pairing state, asked for every `everyMs` and as soon as the
 *  connection changes; null until it has answered, the last answer kept while
 *  it cannot be reached. */
export function useCloudStatus(everyMs: number): CloudStatus | null {
  const [status, setStatus] = useState<CloudStatus | null>(null);
  const mark = useCloudConnectionMark();
  useEffect(() => {
    const ask = () => { getCloudStatus().then(setStatus).catch(() => {}); };
    ask();
    const interval = setInterval(ask, everyMs);
    return () => clearInterval(interval);
  }, [everyMs, mark]);
  return status;
}
