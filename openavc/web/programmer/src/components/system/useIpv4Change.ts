import { useState } from "react";
import * as api from "../../api/restClient";
import type { HostIpv4Result } from "../../api/restClient";
import { parseApiError } from "../../api/errors";
import { useHostAddressStore } from "../../store/hostAddressStore";
import { showError, showSuccess } from "../../store/toastStore";

/** One connection's IPv4 settings as the form holds them. */
export interface Ipv4Settings {
  connection: string;
  method: "auto" | "manual";
  address: string | null;
  gateway: string | null;
  dns: string[];
}

/** A change waiting for the person's yes. */
export interface Ipv4Question {
  settings: Ipv4Settings;
  warnings: string[];
  /** How long the Programmer has to be opened afterwards for the change to
   *  stay, where the device can undo it; null where it cannot. */
  minutes: number | null;
}

export const ipOf = (address: string): string => address.split("/")[0];

/** The Programmer at the device's new address, on this page's scheme and port. */
export function newProgrammerUrl(address: string): string {
  const port = window.location.port ? `:${window.location.port}` : "";
  return `${window.location.protocol}//${ipOf(address)}${port}/programmer`;
}

/** Say how an answered change went. */
function sayHowItWent(device: string, result: HostIpv4Result): void {
  if (result.success) {
    // With `reboot`, saved to the device's boot configuration.
    showSuccess(result.reboot
      ? `${device}: settings saved. The device is restarting to apply them.`
      : `${device}: network change applied`);
  } else if (result.rolled_back) {
    showError(
      `${device}: the change failed to activate and the previous settings were restored. ${result.error ?? ""}`
    );
  } else {
    showError(`${device}: ${result.error ?? "failed to apply"}`);
  }
}

/** The answer never arrived: expected when the change moved the address this
 *  page is connected through. A followed change says where to go in the card. */
function sayNothingCameBack(settings: Ipv4Settings): void {
  if (useHostAddressStore.getState().moving) return;
  showError(
    settings.method === "manual" && settings.address
      ? `No response from the server. If the address changed, reconnect at ${newProgrammerUrl(settings.address)}`
      : "No response from the server. The address may have changed. Find the device at its new address (or openavc.local)."
  );
}

/** Checks, asks about and makes a change of one interface's IPv4 settings. */
export function useIpv4Change(device: string, live: boolean, onApplied: () => void) {
  const [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState<Ipv4Question | null>(null);

  const ask = async (settings: Ipv4Settings) => {
    setBusy(true);
    try {
      const checked = await api.setHostIpv4({ ...settings, confirmed: false });
      setQuestion({
        settings,
        warnings: checked.warnings ?? [],
        minutes: checked.goes_back_after_minutes ?? null,
      });
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };

  const make = async ({ settings, minutes }: Ipv4Question, keepAnyway: boolean) => {
    const { follow, stop } = useHostAddressStore.getState();
    const goesBackAfter = keepAnyway ? null : minutes;
    setQuestion(null);
    setBusy(true);
    if (live && settings.method === "manual" && settings.address) {
      follow({ device, ip: ipOf(settings.address), minutes: goesBackAfter });
    } else {
      stop();
    }
    try {
      const result = await api.setHostIpv4({
        ...settings, confirmed: true, go_back_unless_opened: goesBackAfter !== null,
      });
      // Still being followed when it can go back: the next ask keeps it.
      if (!result.success || goesBackAfter === null) stop();
      sayHowItWent(device, result);
      // Restarting, the server is on its way down with the status.
      if (!result.reboot) onApplied();
    } catch {
      sayNothingCameBack(settings);
    } finally {
      setBusy(false);
    }
  };

  return { busy, question, ask, make, cancel: () => setQuestion(null) };
}
