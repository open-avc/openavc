/**
 * Exports a driver, from whichever screen: one with collections asks first
 * whether they go with it, since a system older than they are cannot open a
 * driver file that has them.
 */
import { useState, type ReactNode } from "react";
import type { DriverCollections } from "../../api/collectionsClient";
import { parseApiError } from "../../api/errors";
import { useCollectionsStore } from "../../store/collectionsStore";
import { showError } from "../../store/toastStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";

export interface ExportedDriver {
  id: string;
  /** Saves the file, with its collections or without. */
  save: (withCollections: boolean) => Promise<unknown>;
}

type Asked = ExportedDriver & { home: DriverCollections };

const TOO_OLD = "OpenAVC 0.43.0 and older cannot open a driver that has collections. For one of those, export the driver only.";

export function useDriverExport(): { start: (driver: ExportedDriver) => Promise<void>; asking: ReactNode } {
  const [asked, setAsked] = useState<Asked | null>(null);

  const save = async (driver: ExportedDriver, withCollections: boolean) => {
    setAsked(null);
    try {
      await driver.save(withCollections);
    } catch (e) {
      showError(`Export failed: ${parseApiError(e)}`);
    }
  };
  const start = async (driver: ExportedDriver) => {
    await useCollectionsStore.getState().load();
    const home = useCollectionsStore.getState().drivers.find((one) => one.driver === driver.id);
    if (home && home.collections.length > 0) setAsked({ ...driver, home });
    else await save(driver, false);
  };
  return {
    start,
    asking: asked && (
      <ConfirmDialog
        title={`Export ${asked.home.name} with its collections?`}
        message={<><p>Its collections: {asked.home.collections.map(({ name }) => name).join(", ")}.</p><p style={{ marginTop: "var(--space-sm)" }}>{TOO_OLD}</p></>}
        confirmLabel="With its collections" extraActionLabel="Driver only"
        onConfirm={() => void save(asked, true)} onExtraAction={() => void save(asked, false)} onCancel={() => setAsked(null)}
      />
    ),
  };
}
