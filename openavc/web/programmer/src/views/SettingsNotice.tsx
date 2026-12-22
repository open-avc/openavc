/**
 * The Dashboard's notice of a settings file (system.json) that could not be
 * read at startup. One that was put right can be dismissed; one that still
 * cannot be read stays until it is corrected.
 */
import * as api from "../api/restClient";
import { useConnectionStore } from "../store/connectionStore";
import { NoticeCard } from "./NoticeCard";
import { settingsNotice } from "./settingsNoticeCopy";

export function SettingsNotice() {
  const liveState = useConnectionStore((s) => s.liveState);
  const notice = settingsNotice(liveState);
  if (!notice) return null;
  return <NoticeCard notice={notice} dismiss={notice.severe ? undefined : api.dismissSettingsNotice} />;
}
