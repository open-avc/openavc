/** Asks before collections that were changed or removed here are put back as their driver came with them. */
import type { DriverCollections } from "../../api/collectionsClient";
import { haveAsTheyCame } from "../../store/driverCollections";
import { ConfirmDialog } from "../shared/ConfirmDialog";

export interface PutBackDialogProps {
  home: DriverCollections;
  /** The one to put back; unset for every one there is. */
  one?: { id: string; name: string };
  onClose: () => void;
}

export function PutBackDialog({ home, one, onClose }: PutBackDialogProps) {
  const names = one ? [one.name] : home.changed_here;
  const [are, them, ones] = names.length === 1 ? ["is", "it", "one"] : ["are", "them", "ones"];
  return (
    <ConfirmDialog
      title={`Use the ${ones} ${home.name} came with?`}
      message={`${names.join(", ")} ${are} put back as ${home.name} came with ${them}, and your changes to ${them} are lost. Your other collections stay, and projects keep what they already have.`}
      confirmLabel={`Use the ${ones} it came with`} destructive
      onConfirm={() => { onClose(); void haveAsTheyCame({ id: home.driver, name: home.name }, one?.id); }} onCancel={onClose}
    />
  );
}
