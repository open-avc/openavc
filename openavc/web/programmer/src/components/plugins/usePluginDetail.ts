/**
 * A plugin's full detail for its page (`GET /api/plugins/{id}`: its settings
 * schema, its usage text, what it declares), kept in step with its entry in
 * the Installed list.
 */
import { useEffect, useState } from "react";
import * as api from "../../api/restClient";
import type { PluginInfo } from "../../api/types";

/**
 * The detail of `listed`, null until it arrives. Fetched when the page opens
 * and again whenever the plugin's list entry changes: its status, its version
 * after an update, whether the project turns it on, its error. The page reads
 * those from the detail, so one kept from before would go on showing what the
 * list no longer says. An answer a newer request has overtaken is dropped.
 */
export function usePluginDetail(listed: PluginInfo): PluginInfo | null {
  const [detail, setDetail] = useState<PluginInfo | null>(null);
  const entry = JSON.stringify(listed);
  useEffect(() => {
    let overtaken = false;
    api
      .getPlugin(listed.plugin_id)
      .then((fetched) => {
        if (!overtaken) setDetail(fetched);
      })
      .catch(console.error);
    return () => {
      overtaken = true;
    };
    // `entry` is the list entry's content: a reload that changes nothing
    // about the plugin fetches nothing.
  }, [listed.plugin_id, entry]);
  return detail;
}
