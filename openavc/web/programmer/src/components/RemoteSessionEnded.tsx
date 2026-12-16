import { StatusScreen } from "./StatusScreen";

interface RemoteSessionEndedProps {
  /** There were unsaved edits in the tab when the session ended. */
  unsavedWork?: boolean;
}

/** What a tab opened through Remote Access shows once that session is gone. */
export function RemoteSessionEnded({ unsavedWork }: RemoteSessionEndedProps) {
  return (
    <StatusScreen note={unsavedWork ? "Your most recent changes were not saved." : undefined}>
      This remote session has ended. Open it again from the portal.
    </StatusScreen>
  );
}
