/** What a driver's page under Installed offers that its collections are part of. */
import type { CSSProperties } from "react";
import { Download } from "lucide-react";
import * as api from "../../api/restClient";
import type { InstalledDriver } from "../../api/types";
import { useCollectionsStore } from "../../store/collectionsStore";
import { useDriverBuilderStore } from "../../store/driverBuilderStore";
import { useDriverExport } from "../collections/useDriverExport";

/** Saves the driver as a file. Nothing for one that came with OpenAVC or a plugin. */
export function ExportDriver({ installed, style }: { installed: InstalledDriver | null; style: CSSProperties }) {
  const exporting = useDriverExport();
  if (!installed) return null;
  const { id, format } = installed;
  const save = (withCollections: boolean) => (format === "python"
    ? api.downloadDriverBundle(id, withCollections)
    : useDriverBuilderStore.getState().exportDriver(id, withCollections));
  return (
    <>
      <button onClick={() => void exporting.start({ id, save })} title="Save this driver as a file, for another system" style={style}>
        <Download size={14} /> Export
      </button>
      {exporting.asking}
    </>
  );
}

export function UninstallQuestion({ driverId }: { driverId: string }) {
  const count = useCollectionsStore((s) => s.drivers.find((one) => one.driver === driverId)?.collections.length ?? 0);
  const collections = count === 1 ? "collection" : `${count} collections`;
  return (
    <span style={{ fontSize: "var(--font-size-sm)", color: "var(--color-error, var(--danger))" }}>
      {count > 0 ? `Uninstall this driver and its ${collections}?` : "Uninstall this driver?"}
    </span>
  );
}
