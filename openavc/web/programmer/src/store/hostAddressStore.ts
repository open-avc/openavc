import { create } from "zustand";
import * as api from "../api/restClient";

/** A change of this device's own address, and what became of it.
 *
 *  A static address set from another computer goes back to the settings before
 *  it unless the Programmer is opened within some minutes. Being heard is what
 *  keeps it (`POST /system/network/confirm`), so the Programmer asks whenever
 *  it connects, and every few seconds after making a change itself: a page
 *  opened by name, or through Remote Access, reaches the device at its new
 *  address on its next request, while its old connection can sit there for
 *  minutes without a sign that the other end has moved. */

export const ASK_EVERY_MS = 5_000;
/** How long past the window the asking goes on, to hear that it went back. */
const LONGER_MS = 2 * 60_000;

/** A change made from this page whose outcome it has not heard. */
export interface AddressMove {
  device: string;
  ip: string;
  /** How long the Programmer has to be opened, or null when it stays anyway. */
  minutes: number | null;
}

export interface AddressNotice {
  message: string;
  wentBack: boolean;
}

interface HostAddressStore {
  moving: AddressMove | null;
  notice: AddressNotice | null;
  /** The Programmer has connected. */
  connected: () => void;
  /** A change is being made from this page. */
  follow: (move: AddressMove) => void;
  /** The change was answered: it is not one to follow. */
  stop: () => void;
  dismiss: () => void;
}

let timer: ReturnType<typeof setTimeout> | null = null;

function askLater(until: number): void {
  if (timer) clearTimeout(timer);
  timer = Date.now() < until ? setTimeout(() => void ask(until), ASK_EVERY_MS) : null;
}

/** What the answer has to say, or null when there is nothing yet. */
function newsIn(answer: { kept: string | null; went_back: string | null } | null): AddressNotice | null {
  if (answer?.went_back) return { message: answer.went_back, wentBack: true };
  return answer?.kept ? { message: answer.kept, wentBack: false } : null;
}

/** Ask once, and again until `until` when there is nothing to say yet. */
async function ask(until: number): Promise<void> {
  const moving = useHostAddressStore.getState().moving;
  const answer = await api.confirmHostNetwork().catch(() => null);
  const notice = newsIn(answer);
  if (notice) {
    useHostAddressStore.setState({ moving: null, notice });
    return;
  }
  // Stopped, or followed again, while the answer was on its way.
  if (useHostAddressStore.getState().moving !== moving) return;
  if (moving || answer?.changing) askLater(until);
}

export const useHostAddressStore = create<HostAddressStore>((set) => ({
  moving: null,
  notice: null,
  connected: () => {
    if (!useHostAddressStore.getState().moving) void ask(Date.now() + LONGER_MS);
  },
  follow: (moving) => {
    set({ moving, notice: null });
    if (moving.minutes !== null) askLater(Date.now() + moving.minutes * 60_000 + LONGER_MS);
  },
  stop: () => {
    if (timer) clearTimeout(timer);
    timer = null;
    set({ moving: null });
  },
  dismiss: () => set({ notice: null }),
}));
