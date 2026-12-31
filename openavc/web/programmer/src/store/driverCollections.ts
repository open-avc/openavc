/**
 * What a person does with the collections in the installed drivers: puts a
 * copy of one in, takes one out as their own, gets what the driver library
 * has now, or has those the driver came with again.
 */
import * as api from "../api/collectionsClient";
import type { ArrivedCollections, CollectionSave, CollectionSummary } from "../api/collectionsClient";
import { apiErrorCode, parseApiError } from "../api/errors";
import { tellArrived } from "./arrivedCollections";
import { useCollectionsStore } from "./collectionsStore";
import { useDriverBuilderStore } from "./driverBuilderStore";
import { showError, showSuccess } from "./toastStore";

type Clash = CollectionSave["clash"];

/** What became of a copy: it is in, one of its name is there already, or it was refused. */
export type Copied = { is: "in" } | { is: "taken" } | { is: "refused"; why: string; places: api.Misfit[] };

const load = () => useCollectionsStore.getState().load();

async function copied(id: string, driver: string, clash: Clash, said: (name: string) => string): Promise<Copied> {
  try {
    const { name } = await api.copyCollection(id, driver, clash);
    showSuccess(said(name));
    await load();
    return { is: "in" };
  } catch (e) {
    if (apiErrorCode(e) === "name_taken") return { is: "taken" };
    return { is: "refused", ...(api.notForDriver(e) ?? { why: parseApiError(e), places: [] }) };
  }
}

/** Put a copy of one in a driver. */
export const addToDriver = (id: string, driver: { id: string; name: string }, clash: Clash = "") =>
  copied(id, driver.id, clash, (name) => `${name} is in ${driver.name}.`);

/** Save a copy of one that is in a driver as one of your own. */
export const saveAsMine = ({ id }: CollectionSummary, clash: Clash = "") =>
  copied(id, "", clash, (name) => `${name} is in your collections.`);

/** Get the collections the library has now for a driver. */
export const getFromLibrary = (driver: { id: string; name: string }, fileUrl: string) =>
  arrivedIn(driver.name, () => api.getDriverCollections(driver.id, fileUrl));

/** Have the collections as they came with the driver again. */
export const haveAsTheyCame = (driver: { id: string; name: string }) =>
  arrivedIn(driver.name, () => api.putBackDriverCollections(driver.id));

async function arrivedIn(driver: string, ask: () => Promise<ArrivedCollections>): Promise<void> {
  try {
    const arrived = await ask();
    tellArrived(driver, arrived);
    if (!arrived.problem && arrived.stayed.length === 0) showSuccess(`The collections of ${driver} are up to date.`);
  } catch (e) {
    showError(parseApiError(e));
  }
  await Promise.all([load(), useDriverBuilderStore.getState().loadInstalledDrivers()]);
}
