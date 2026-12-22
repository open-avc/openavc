import { useEffect } from "react";
import { useConnectionStore } from "../../store/connectionStore";
import { useHostAddressStore } from "../../store/hostAddressStore";
import { WentBackBanner } from "./WentBackBanner";

/** Keeps a change of this device's address by being connected to it, and says
 *  once that it was kept, or that it went back (store/hostAddressStore.ts). */
export function AddressNotice() {
  const connected = useConnectionStore((s) => s.connected);
  const notice = useHostAddressStore((s) => s.notice);

  useEffect(() => {
    if (connected) useHostAddressStore.getState().connected();
  }, [connected]);

  if (!notice) return null;
  return (
    <WentBackBanner
      message={notice.message}
      wentBack={notice.wentBack}
      testId="address-notice"
      onDismiss={() => useHostAddressStore.getState().dismiss()}
    />
  );
}
