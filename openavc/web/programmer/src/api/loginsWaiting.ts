// What a door a project comes in by (a restore, an open from the library, an
// import, a restored cloud backup's logins) answers about what waits for a
// login or a saved value on this system. No runtime imports, so the import
// helper (views/projectImport.ts) stays testable on its own.
import type {
  DeviceNeedingLogin,
  LoginsWaiting,
  PluginNeedingLogin,
  SavedValueNeeded,
} from "./types";

/** The four lists a door a project comes in by answers, each kept only in
 *  the shape the server sends it. */
export function loginsWaitingIn(result: unknown): LoginsWaiting {
  const r = (result ?? {}) as Record<string, unknown>;
  return {
    needs_login: Array.isArray(r.needs_login) ? (r.needs_login as DeviceNeedingLogin[]) : [],
    plugins_need_login: Array.isArray(r.plugins_need_login) ? (r.plugins_need_login as PluginNeedingLogin[]) : [],
    isc_key_needed: r.isc_key_needed === true,
    saved_values_needed: Array.isArray(r.saved_values_needed) ? (r.saved_values_needed as SavedValueNeeded[]) : [],
  };
}
