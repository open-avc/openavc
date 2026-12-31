/** Asked when a collection has the name of one that is already where it is to go. */
import type { CollectionSave } from "../../api/collectionsClient";
import { ConfirmDialog } from "../shared/ConfirmDialog";

export interface NameTakenProps {
  /** What would take its place: "the one in room.json". */
  what: string;
  onAnswer: (clash: CollectionSave["clash"]) => void;
  onCancel: () => void;
}

export function NameTaken({ what, onAnswer, onCancel }: NameTakenProps) {
  return (
    <ConfirmDialog
      title="You already have a collection with this name"
      message={`Replace it with ${what}, or keep both?`}
      confirmLabel="Replace it"
      extraActionLabel="Keep both"
      onExtraAction={() => onAnswer("keep_both")}
      onConfirm={() => onAnswer("replace")}
      onCancel={onCancel}
    />
  );
}
