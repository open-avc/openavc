/** What is asked in the Driver Builder before a driver file goes in. */
import { useCallback, useMemo, useState, type ReactNode } from "react";
import type { DriverDefinition } from "../../api/types";
import { useDriverBuilderStore } from "../../store/driverBuilderStore";
import { useProjectStore } from "../../store/projectStore";
import { ConfirmDialog } from "../shared/ConfirmDialog";
import { devicesOnDriver } from "../shared/driverInUse";

/** Asked before a file replaces the driver that is here with its id, which one
 *  that came with OpenAVC never is: that one is copied. */
export function OverExisting({ definition, existing, onImport, onCancel }: {
  definition: DriverDefinition;
  existing: DriverDefinition | undefined;
  onImport: (asCopy: boolean) => void;
  onCancel: () => void;
}) {
  const devices = useProjectStore((state) => state.project?.devices);
  if (existing?.source === "builtin") {
    return (
      <ConfirmDialog
        title="Import a Driver Copy"
        message={<p>“{existing.name}” is a built-in driver. Import this file as a separate editable copy?</p>}
        confirmLabel="Import a Copy"
        onConfirm={() => onImport(true)}
        onCancel={onCancel}
      />
    );
  }
  const affected = devicesOnDriver(devices, definition.id).map((device) => device.name);
  return (
    <ConfirmDialog
      title="Update Existing Driver"
      message={
        <>
          <p>Replace the saved definition of “{existing?.name ?? definition.name}” ({definition.id}) with this file?</p>
          <p style={{ marginTop: "var(--space-md)" }}>
            {affected.length > 0
              ? `The ${affected.length === 1 ? "device" : "devices"} using it in this project will reconnect: ${affected.join(", ")}. Their IDs and connection settings stay the same.`
              : "No devices in this project use this driver."}
          </p>
        </>
      }
      confirmLabel="Update Driver"
      extraActionLabel="Import a Copy"
      onExtraAction={() => onImport(true)}
      onConfirm={() => onImport(false)}
      onCancel={onCancel}
    />
  );
}

/** A driver ZIP that was chosen to import, asked about before it goes in. */
export function useZipImport(): { offer: (file: File) => boolean; asking: ReactNode } {
  const [file, setFile] = useState<File | null>(null);
  const offer = useCallback((chosen: File) => {
    const isZip = chosen.name.toLowerCase().endsWith(".zip");
    if (isZip) setFile(chosen);
    return isZip;
  }, []);
  const asking = file && (
    <ConfirmDialog
      title={`Import ${file.name}?`}
      message="The driver in it is installed with everything in the file. If you have that driver already, it is replaced and the devices using it reconnect. Collections you changed in it stay as they are."
      confirmLabel="Import"
      onConfirm={() => { setFile(null); void useDriverBuilderStore.getState().importZip(file); }}
      onCancel={() => setFile(null)}
    />
  );
  return useMemo(() => ({ offer, asking }), [offer, asking]);
}
