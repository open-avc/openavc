import type * as audit from "../../../../api/auditClient";
import { hintStyle, labelStyle, panelStyle } from "../auditStyles";

/** What came up while the listen step listened: what the driver could not
 *  handle (a reply none of its rules matched, a status value it does not
 *  list), and, apart, what the device reported beyond this device's setup (a
 *  channel or zone it named that is not set up here), which is not counted
 *  against the driver. The server names which kinds are the device's. */
export function ContractSummary({ listen }: { listen: audit.AuditListen }) {
  const counts = Object.entries(listen.contract.counts).filter(([, n]) => n > 0);
  const devices = new Set(listen.contract.beyond_setup ?? []);
  const driver = counts.filter(([kind]) => !devices.has(kind));
  const device = counts.filter(([kind]) => devices.has(kind));
  if (counts.length === 0) return null;
  return (
    <>
      {driver.length > 0 && (
        <ContractList title="What the driver could not handle" counts={driver} labels={listen.contract.labels} />
      )}
      {device.length > 0 && (
        <ContractList
          title="What the device reported beyond this setup"
          note="Not counted against the driver."
          counts={device}
          labels={listen.contract.labels}
        />
      )}
    </>
  );
}

function ContractList({
  title,
  note,
  counts,
  labels,
}: {
  title: string;
  note?: string;
  counts: [string, number][];
  labels?: Record<string, string>;
}) {
  return (
    <div style={{ ...panelStyle, marginTop: "var(--space-md)", fontSize: "var(--font-size-sm)" }}>
      <div style={labelStyle}>{title}</div>
      <ul style={{ margin: 0, paddingLeft: "var(--space-lg)" }}>
        {counts.map(([kind, n]) => (
          <li key={kind}>
            {labels?.[kind] ?? kind}: {n}
          </li>
        ))}
      </ul>
      {note && <div style={hintStyle}>{note}</div>}
    </div>
  );
}
