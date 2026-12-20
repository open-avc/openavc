import { BackupFilesCard } from "./BackupFilesCard";
import { BackupLoginsCard } from "./BackupLoginsCard";

/** What OpenAVC Cloud's backups of this system include: its project files, then its logins. */
export function BackupCards({ paired }: { paired: boolean }) {
  return (
    <>
      <BackupFilesCard paired={paired} />
      <BackupLoginsCard paired={paired} />
    </>
  );
}
