import { useEffect, useState } from "react";
import { listPanelDevices, type PanelAccessMode } from "../../api/panelDevicesClient";
import {
  OWN_SCREEN,
  PANEL_TARGET_CHOICES,
  approvedNames,
  choosing,
  nameLabel,
  namesOf,
  sameName,
  targetOf,
  unknownNames,
  type PanelChoice,
  type PanelTarget,
} from "./panelTargets";

/** What the approved panel list says, once it has been read. */
interface Known {
  names: string[];
  access: PanelAccessMode;
}

function useApprovedPanels(): Known | null {
  const [known, setKnown] = useState<Known | null>(null);
  useEffect(() => {
    let live = true;
    listPanelDevices()
      .then((list) => live && setKnown({ names: approvedNames(list.approved), access: list.access }))
      .catch(() => live && setKnown({ names: [], access: "approved" }));
    return () => {
      live = false;
    };
  }, []);
  return known;
}

const noteStyle: React.CSSProperties = { fontSize: 11, color: "var(--text-muted)" };
const warningStyle: React.CSSProperties = { fontSize: 11, color: "var(--color-warning)" };

const PRESSED_NOTE = {
  control: "Only the panel this control is pressed on moves.",
  macro:
    "Only the panel whose control started this macro moves. When a schedule, a trigger or anything other than a control starts it, no panel moves.",
};

/**
 * Which panels a Go to Page or a Show Sub-page moves: every panel, the panel
 * that was pressed, or panels by the name they were approved under
 * (`panelTargets.ts`). `startedBy` words "the panel that was pressed" for a
 * control's action or a macro step.
 */
export function PanelsPicker({
  value,
  onChange,
  startedBy,
  labelStyle,
}: {
  value: PanelChoice | null | undefined;
  onChange: (patch: PanelChoice) => void;
  startedBy: "control" | "macro";
  labelStyle?: React.CSSProperties;
}) {
  const target = targetOf(value);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <label style={labelStyle}>
        Panels
        <select
          aria-label="Panels"
          value={target}
          onChange={(e) => onChange(choosing(value, e.target.value as PanelTarget))}
          style={{ width: "100%", padding: "4px 6px", fontSize: "var(--font-size-sm)", marginTop: 2 }}
        >
          {PANEL_TARGET_CHOICES.map((choice) => (
            <option key={choice.value} value={choice.value}>{choice.label}</option>
          ))}
        </select>
      </label>
      {target === "pressed" && <div style={noteStyle}>{PRESSED_NOTE[startedBy]}</div>}
      {target === "named" && <NamedPanels names={namesOf(value)} onChange={onChange} />}
    </div>
  );
}

/** The approved panels and the system's own screen, each ticked when the
 *  step or action names it, and each name it holds that no approved panel has. */
function NamedPanels({ names, onChange }: { names: string[]; onChange: (patch: PanelChoice) => void }) {
  const known = useApprovedPanels();
  const offered = [...(known?.names ?? []), OWN_SCREEN];
  const missing = known ? unknownNames(names, known.names) : [];
  const toggle = (name: string, on: boolean) => {
    const rest = names.filter((held) => !sameName(held, name));
    onChange({ panels: "named", panel_names: on ? [...rest, name] : rest });
  };
  return (
    <div role="group" aria-label="Panel names" style={{ display: "flex", flexDirection: "column", gap: 2 }}>
      {known?.access === "open" && (
        <div style={warningStyle}>
          Panel Access lets in any panel on the network, so panels have no names. On the Dashboard, set Panel Access to approved panels only and name each panel as you approve it.
        </div>
      )}
      {offered.map((name) => (
        <label key={name} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "var(--font-size-sm)" }}>
          <input
            type="checkbox"
            checked={names.some((held) => sameName(held, name))}
            onChange={(e) => toggle(name, e.target.checked)}
          />
          {nameLabel(name)}
        </label>
      ))}
      {missing.map((name) => (
        <label key={`missing:${name}`} style={{ display: "flex", alignItems: "center", gap: 6, ...warningStyle }}>
          <input type="checkbox" checked onChange={() => toggle(name, false)} />
          No approved panel is named "{name}". Approve a panel under that name on the Dashboard, or clear it here.
        </label>
      ))}
      {names.length === 0 && <div style={warningStyle}>Choose at least one panel. With none, no panel moves.</div>}
    </div>
  );
}
