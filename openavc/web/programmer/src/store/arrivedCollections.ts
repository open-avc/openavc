/** What a person is told of the collections a driver came in with, whichever screen brought it in. */
import type { ArrivedCollections } from "../api/collectionsClient";
import { showError, showInfo } from "./toastStore";

/** Say what became of the collections a driver came in with, when a person would want to know. */
export function tellArrived(driver: string, arrived: ArrivedCollections | undefined): void {
  if (!arrived) return;
  if (arrived.problem) showError(`${driver}: ${arrived.problem}`);
  if (arrived.stayed.length === 0) return;
  showInfo(
    `${driver} came with a newer version of ${arrived.stayed.join(", ")}. Yours was kept, because you changed it. ` +
      "To have theirs instead, open the driver under Devices, Drivers, Installed.",
    12000,
  );
}
