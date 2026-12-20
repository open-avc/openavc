/**
 * Importing a project through Remote Access. The cloud carries an upload to
 * the system in one message, which holds a file of a little over 12 MB, so a
 * larger Export is imported from a computer on the system's own network. The
 * Program view says so before a file is picked, and a file over the limit is
 * refused here, before it is sent, in the same words the cloud uses.
 */
import { getTunnelPrefix } from "../api/base";
import { describeSize } from "../components/shared/commandFiles";

/** The most an upload through Remote Access holds: 12 MiB, so a file the
 *  cloud would carry is never refused here. */
export const REMOTE_ACCESS_UPLOAD_BYTES = 12 * 1024 * 1024;

/** Shown on the Program view in a Remote Access session. */
export const REMOTE_IMPORT_NOTE =
  "Through Remote Access, files over 12 MB can't be imported. " +
  "To import a larger file, use a computer on the system's own network.";

/** Whether this page was opened through Remote Access. */
export function throughRemoteAccess(): boolean {
  return getTunnelPrefix() !== "";
}

/** Why this file can't be imported from here, or null when it can. */
export function remoteImportRefusal(
  file: { name: string; size: number },
  remote: boolean = throughRemoteAccess(),
): string | null {
  if (!remote || file.size <= REMOTE_ACCESS_UPLOAD_BYTES) return null;
  return (
    `${file.name} is ${describeSize(file.size)}. Files over 12 MB can't be imported ` +
    "through Remote Access. Import it from a computer on the system's own network."
  );
}

/** Open a file picker for `accept`; the file picked goes to `use`, unless it
 *  is one Remote Access cannot carry, which goes to `refuse` in words. */
export function pickImportFile(
  accept: string,
  remote: boolean,
  refuse: (message: string) => void,
  use: (file: File) => Promise<void>,
): void {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = accept;
  input.onchange = async () => {
    const file = input.files?.[0];
    if (!file) return;
    const refusal = remoteImportRefusal(file, remote);
    if (refusal) refuse(refusal);
    else await use(file);
  };
  input.click();
}
