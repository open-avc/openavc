/** What a person is told of the collections a driver came in with, whichever screen brought it in. */
import type { ArrivedCollections } from "../api/collectionsClient";
import { showError, useToastStore } from "./toastStore";

/** The message about each driver whose collections stayed as they were changed here. */
const said = new Map<string, string>();

/** Say what became of the collections a driver came in with, when a person would want to know. */
export function tellArrived(driver: string, arrived: ArrivedCollections | undefined): void {
  if (!arrived) return;
  notToldNow(driver);
  if (arrived.problem) showError(`${driver}: ${arrived.problem}`);
  if (arrived.stayed.length === 0) return;
  const [were, ones] = arrived.stayed.length === 1 ? ["was", "one"] : ["were", "ones"];
  said.set(driver, useToastStore.getState().addToast(
    `You changed ${arrived.stayed.join(", ")}, so yours ${were} kept. ` +
      `To have the ${ones} ${driver} came with instead, open the driver under Devices, Drivers, Installed.`,
    "info", 12000,
  ));
}

/** Take that message away, once it is no longer so. */
export function notToldNow(driver: string): void {
  useToastStore.getState().removeToast(said.get(driver) ?? "");
  said.delete(driver);
}

/** Which collections an imported driver brought, for the end of a sentence. */
export function withWhatArrived(arrived: ArrivedCollections | undefined): string {
  const names = arrived?.new ?? [];
  return names.length > 0 ? ` with the ${names.length === 1 ? "collection" : "collections"} ${names.join(", ")}` : "";
}
