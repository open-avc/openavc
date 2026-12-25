/** An action that sends a device a command: the device, the command, and a box
 *  for each of its parameters. On a Color Picker the commands that take a color
 *  come first and the picked color is filled in (`pickedColorParams.ts`). */

import { useEffect, useState, type CSSProperties } from "react";
import { Info } from "lucide-react";
import * as api from "../../../api/restClient";
import type { DeviceInfo, DriverParamDef, ProjectConfig } from "../../../api/types";
import { connectedDot } from "../../shared/ConnectedDot";
import { DeviceStatusDot } from "../../shared/DeviceStatusDot";
import { ParamInput } from "../../shared/ParamInput";
import { SearchableSelect } from "../../shared/SearchableSelect";
import { PRESENCE_LABEL, presenceWord } from "../../shared/devicePresence";
import { driverLabel } from "../../shared/driverLabel";
import { paramLabel } from "../../shared/paramLabel";
import { commandOptions, deviceOptions } from "../../shared/pickerOptions";
import { labelStyle } from "./actionStyles";
import type { EventToken } from "./eventTokens";
import { ParamCaption } from "./ParamCaption";
import { commandFilling, type CommandFilling } from "./pickedColorParams";

type Action = Record<string, unknown>;
type ParamDefs = Record<string, Partial<DriverParamDef>>;

interface Command {
  help?: string;
  params?: ParamDefs;
}

interface DeviceCommandConfigProps {
  value: Action | null;
  project: ProjectConfig;
  onChange: (v: Action) => void;
  eventTokens?: EventToken[];
}

/** The chosen device's driver and state, or null until they arrive. A late
 *  answer for a device chosen before is dropped, so it cannot put another
 *  device's commands under this one's name. */
function useDeviceInfo(deviceId: string): DeviceInfo | null {
  const [info, setInfo] = useState<DeviceInfo | null>(null);
  useEffect(() => {
    if (!deviceId) {
      setInfo(null);
      return;
    }
    let cancelled = false;
    api.getDevice(deviceId)
      .then((found) => { if (!cancelled) setInfo(found); })
      .catch(() => { if (!cancelled) setInfo(null); });
    return () => { cancelled = true; };
  }, [deviceId]);
  return info;
}

const DEVICE_LINE: CSSProperties = {
  display: "flex", alignItems: "center", gap: 6,
  fontSize: 11, color: "var(--text-muted)", marginTop: 3, paddingLeft: 2,
};
const CLIPPED: CSSProperties = { minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };

const Divider = () => <span style={{ color: "var(--border-color)" }}>|</span>;

/** What the device's state adds up to, its driver and its address. */
function DeviceLine({ info }: { info: DeviceInfo }) {
  const presence = presenceWord(info.state?.presence);
  const host = String(info.state?.host || "");
  return (
    <div style={DEVICE_LINE}>
      <DeviceStatusDot presence={presence} pausedFor={info.state?.paused_for} size={7} />
      <span>{PRESENCE_LABEL[presence]}</span>
      <Divider />
      <span style={CLIPPED}>{driverLabel(info.driver)}</span>
      {host && <><Divider /><span>{host}</span></>}
    </div>
  );
}

const NOTE: CSSProperties = {
  display: "flex", alignItems: "flex-start", gap: 6,
  marginTop: 4, padding: "6px 8px", borderRadius: 4,
  background: "rgba(138,180,147,0.08)", border: "1px solid rgba(138,180,147,0.15)",
  fontSize: 12, color: "var(--text-secondary)", lineHeight: 1.4,
};

function Note({ text }: { text: string | undefined }) {
  if (!text) return null;
  return (
    <div style={NOTE}>
      <Info size={13} style={{ flexShrink: 0, marginTop: 1, color: "var(--accent)" }} />
      {text}
    </div>
  );
}

interface CommandParamsProps {
  device: string;
  command: string;
  defs: ParamDefs;
  params: Record<string, unknown>;
  filling: CommandFilling;
  onParams: (params: Record<string, unknown>) => void;
}

/** One box for each parameter the command declares. */
function CommandParams({ device, command, defs, params, filling, onParams }: CommandParamsProps) {
  const names = Object.keys(defs);
  if (names.length === 0) return null;
  return (
    <div>
      <label style={labelStyle}>Parameters</label>
      {names.map((name) => {
        const def = defs[name] ?? {};
        const shown = paramLabel(name, def);
        return (
          <div key={name} style={{ marginBottom: 6 }}>
            <ParamCaption shown={shown} param={def} />
            <ParamInput
              def={def}
              value={String(params[name] ?? "")}
              onChange={(value) => onParams({ ...params, [name]: value })}
              savedParamKey={name}
              deviceId={device}
              values={params}
              params={defs}
              allowDynamic
              eventContext={filling.tokens(command, name)}
              placeholder={def.help || `Enter ${shown}...`}
              style={{ flex: 1 }}
            />
          </div>
        );
      })}
      <Note text={filling.hint(command, params)} />
    </div>
  );
}

/** The action's device, its command and the values it sends, as held. */
function sent(value: Action | null): { device: string; command: string; params: Record<string, unknown> } {
  const { device, command, params } = value ?? {};
  return { device: String(device || ""), command: String(command || ""), params: (params as Record<string, unknown>) ?? {} };
}

export function DeviceCommandConfig({ value, project, onChange, eventTokens }: DeviceCommandConfigProps) {
  const { device, command, params } = sent(value);
  const info = useDeviceInfo(device);
  const commands = info?.commands ?? {};
  const chosen = commands[command] as Command | undefined;
  const filling = commandFilling(commands, eventTokens);
  const write = (next: Action) => onChange({ action: "device.command", device, command, params, ...next });

  return (
    <>
      <div>
        <label style={labelStyle}>Device</label>
        <SearchableSelect
          value={device}
          onChange={(next) => write({ device: next, command: "", params: {} })}
          options={deviceOptions(project.devices, { prefix: connectedDot })}
          placeholder="Select device..."
          searchPlaceholder="Search devices..."
          emptyHint="No devices yet: add one in the Devices view"
        />
        {device && info && <DeviceLine info={info} />}
      </div>
      {device && (
        <div>
          <label style={labelStyle}>Command</label>
          <SearchableSelect
            value={command}
            onChange={(next) => write({ command: next, params: filling.start(next) })}
            options={commandOptions(commands)}
            groups={filling.groups}
            placeholder="Select command..."
            searchPlaceholder="Search commands..."
            emptyHint="This device's driver declares no commands."
          />
          <Note text={chosen?.help} />
        </div>
      )}
      <CommandParams
        device={device}
        command={command}
        defs={chosen?.params ?? {}}
        params={params}
        filling={filling}
        onParams={(next) => write({ params: next })}
      />
    </>
  );
}
