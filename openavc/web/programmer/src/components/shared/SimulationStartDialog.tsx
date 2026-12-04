import { useEffect, useState } from "react";
import { getSimulationStatus } from "../../api/systemClient";
import type { DeviceConfig } from "../../api/types";
import { useProjectStore } from "../../store/projectStore";
import { Modal } from "./Modal";
import { chosenWith, partnerLine, toggled, type Partners } from "./simulationPartners";
import styles from "../../styles/simulationStart.module.css";

const NO_DEVICES: DeviceConfig[] = [];

interface Props {
  onClose: () => void;
  onStart: (deviceIds: string[] | null) => void;
  opensSimulatorTab?: boolean;
}

/** The pairs the server names, each IR device with its bridge: empty until
 *  it answers. Without them each device is ticked on its own, and the start
 *  still simulates an IR device with its bridge. */
function useSimulationPartners(): Partners {
  const [partners, setPartners] = useState<Partners>({});
  useEffect(() => {
    let open = true;
    getSimulationStatus()
      .then((status) => { if (open) setPartners(status.simulated_with ?? {}); })
      .catch(() => {});
    return () => { open = false; };
  }, []);
  return partners;
}

interface RowProps {
  device: DeviceConfig;
  checked: boolean;
  line: string;
  onToggle: (checked: boolean) => void;
}

function DeviceRow({ device, checked, line, onToggle }: RowProps) {
  return (
    <label className={styles.device}>
      <input type="checkbox" checked={checked} onChange={(e) => onToggle(e.target.checked)} />
      <span>
        <strong>{device.name || device.id}</strong>
        <small>{device.id}{device.enabled === false ? " · Disabled" : ""}</small>
        {line && <small>{line}</small>}
      </span>
    </label>
  );
}

/** Both starting doors ask which devices may leave their real connections.
 * null retains the server's all-devices mode, including later additions. An
 * IR device and the bridge it sends through are ticked and unticked together
 * (`simulationPartners.ts`). */
export function SimulationStartDialog({ onClose, onStart, opensSimulatorTab = false }: Props) {
  const devices = useProjectStore((s) => s.project?.devices) ?? NO_DEVICES;
  // Keep the default "all" while the project is still loading. Once a person
  // changes a checkbox, retain that explicit choice as the device list updates.
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [search, setSearch] = useState("");
  const partners = useSimulationPartners();
  const toggle = (id: string, checked: boolean) => {
    const together = chosenWith(id, partners);
    setSelected((previous) => toggled(previous, devices.map((d) => d.id), together, checked));
  };
  const selectedIds = devices.filter((d) => selected === null || selected.has(d.id)).map((d) => d.id);
  const allSelected = devices.length > 0 && selectedIds.length === devices.length;
  const query = search.trim().toLowerCase();
  const visible = devices.filter((d) => `${d.name} ${d.id}`.toLowerCase().includes(query));

  return (
    <Modal onClose={onClose} label="Start Device Simulation" panelClassName={styles.dialog}>
      <h3>Start Device Simulation</h3>
      <p>Choose which devices to simulate. Unselected devices keep their real connections.</p>
      {devices.length > 0 ? (
        <>
          <input
            type="search"
            aria-label="Find devices"
            placeholder="Find devices"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className={styles.search}
          />
          <div className={styles.selectionActions}>
            <span>{selectedIds.length} of {devices.length} selected</span>
            <button type="button" onClick={() => setSelected(null)}>Select all</button>
            <button type="button" onClick={() => setSelected(new Set())}>Clear selection</button>
          </div>
          <div className={styles.devices}>
            {visible.map((device) => (
              <DeviceRow
                key={device.id}
                device={device}
                checked={selected === null || selected.has(device.id)}
                line={partnerLine(device.id, partners, devices)}
                onToggle={(checked) => toggle(device.id, checked)}
              />
            ))}
            {visible.length === 0 && <p>No matching devices.</p>}
          </div>
          <p className={styles.additions}>
            {allSelected
              ? "New devices added while simulation is on will also be simulated."
              : "New devices added while simulation is on will use their real connections, except an IR device on a simulated bridge, which is simulated with it."}
          </p>
        </>
      ) : <p>Add a device to your project before starting simulation.</p>}
      <details className={styles.details}>
        <summary>About simulation</summary>
        <ul>
          <li>Selected devices disconnect from real equipment</li>
          <li>Only drivers with simulation support will respond</li>
          <li>An IR device is simulated with the bridge it sends through</li>
          {opensSimulatorTab && <li>The Simulator UI opens in a new browser tab</li>}
          <li>Simulation stays on after a restart until you stop it</li>
          <li>Stop simulation to reconnect to real devices</li>
        </ul>
      </details>
      <div className={styles.actions}>
        <button type="button" onClick={onClose}>Cancel</button>
        <button
          type="button"
          className={styles.start}
          disabled={selectedIds.length === 0}
          onClick={() => { if (selectedIds.length) onStart(allSelected ? null : selectedIds); }}
        >Start Simulation</button>
      </div>
    </Modal>
  );
}
