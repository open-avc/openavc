/**
 * On a device's page: its driver has collections, and where they are. It can
 * be put away for good, driver by driver, in this browser.
 */
import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { showBuilderTab } from "../../store/builderSidebarStore";
import { useCollectionsStore } from "../../store/collectionsStore";
import styles from "./collections.module.css";

const keyOf = (driver: string) => `openavc-collections-note-${driver}`;

const isPutAway = (driver: string) => localStorage.getItem(keyOf(driver)) === "1";

export function DriverCollectionsNote({ driverId, deviceId }: { driverId: string; deviceId: string }) {
  const count = useCollectionsStore((s) => s.drivers.find((one) => one.driver === driverId)?.collections.length ?? 0);
  const [putAway, setPutAway] = useState(() => (isPutAway(driverId) ? driverId : ""));
  useEffect(() => { void useCollectionsStore.getState().load(); }, []);
  if (count === 0 || putAway === driverId || isPutAway(driverId)) return null;
  const show = () => {
    useCollectionsStore.setState({ cameFrom: deviceId });
    showBuilderTab("collections");
  };
  return (
    <div className={styles.row} style={{ marginLeft: 22, marginTop: "var(--space-xs)", fontSize: "var(--font-size-sm)" }}>
      <span>This driver has {count === 1 ? "a collection" : `${count} collections`} of ready-made controls.</span>
      <button className={styles.link} onClick={show}>Show in the UI Builder</button>
      <button
        className={styles.icon} aria-label="Do not show this again" title="Do not show this again"
        onClick={() => { localStorage.setItem(keyOf(driverId), "1"); setPutAway(driverId); }}
      >
        <X size={14} />
      </button>
    </div>
  );
}
