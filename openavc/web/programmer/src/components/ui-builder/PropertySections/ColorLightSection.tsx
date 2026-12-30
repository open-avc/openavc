/**
 * What a Color Picker sets the color of: one list to choose it from, and what
 * the choice connected. Most rows are lights; any command that takes a color is
 * one. What the command needs that only the author knows, such as a channel
 * number, is typed here too, once for its color and its dimmer.
 *
 * Choosing a row writes the same bindings the cards under Bindings hold
 * (`colorLights.ts`), so nothing has to be known about commands or readings to
 * use a picker, and everything it wrote can be changed there. A picker that
 * sets a variable or runs a macro is connected there, and the note says so.
 */
import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { AlertTriangle, Check } from "lucide-react";
import { getColorLights, type ColorLight, type ColorLights, type LightNeed } from "../../../api/colorLights";
import type { UIElement } from "../../../api/types";
import { ParamInput } from "../../shared/ParamInput";
import { SearchableSelect, type SelectGroup } from "../../shared/SearchableSelect";
import {
  answer, answers, connect, connectedLight, holdsDimmer, runsDimmer, sendsAColor, stillNeeded, turnBrightness,
} from "../colorLights";
import { FieldHint, FieldRow, type FieldProps } from "./FieldRow";

const NONE: ColorLights = { lights: [], waiting: [] };

/** How often to look for the lights of a device that has not listed them yet. */
const LOOK_AGAIN_MS = 5000;

/** The project's color lights, or null until the system answers. */
export function useColorLights(): ColorLights | null {
  const [found, setFound] = useState<ColorLights | null>(null);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let gone = false;
    const look = async () => {
      const answer = await getColorLights().catch(() => NONE);
      if (gone) return;
      setFound(answer);
      if (answer.waiting.length) timer = setTimeout(look, LOOK_AGAIN_MS);
    };
    void look();
    return () => { gone = true; clearTimeout(timer); };
  }, []);
  return found;
}

/** The device a row is listed under, blank for one that goes by its device's name. */
const headingOf = (light: ColorLight) => (light.label === light.device_name ? "" : light.device_name);

/** The devices that are one light first, under no heading, then each device's
 *  others under its name, marked as what they are when it has more than one
 *  kind (a room beside a lamp in it). Searching a device's name finds them. */
function lightGroups(lights: readonly ColorLight[]): SelectGroup[] {
  return [...new Set(["", ...lights.map(headingOf)])].map((heading) => {
    const its = lights.filter((light) => headingOf(light) === heading);
    const mixed = !!heading && new Set(its.map((light) => light.kind)).size > 1;
    return {
      label: heading || undefined,
      options: its.map((light) => ({
        value: light.id, label: light.label, badge: mixed ? light.kind : undefined, keywords: light.device_name,
      })),
    };
  }).filter((group) => group.options.length > 0);
}

/** "Pan", "Pan and Tilt", "Pan, Tilt and Zoom". */
const listed = (names: string[]) => [names.slice(0, -1).join(", "), ...names.slice(-1)].filter(Boolean).join(" and ");

/** Why there is no device to choose, or undefined when there is one. */
function whyNone({ lights, waiting }: ColorLights): string | undefined {
  if (lights.length) return undefined;
  if (waiting.length) return `Devices on ${listed(waiting.map((device) => device.device_name))} appear here once connected.`;
  return "No device in this project says it takes a color.";
}

/** What a picker connected to nothing can be connected to. */
function Unconnected({ found }: { found: ColorLights }) {
  const why = whyNone(found);
  return (
    <FieldHint>
      {why && <>{why} </>}
      The color can also go to a variable, a macro, a script or another device. Set that up under Bindings.
    </FieldHint>
  );
}

const LINE: CSSProperties = { display: "flex", alignItems: "flex-start", gap: 4, paddingLeft: 80, fontSize: 11, lineHeight: 1.4 };

function Line({ done, children }: { done: boolean; children: ReactNode }) {
  const [Icon, color] = done ? [Check, "var(--accent)"] : [AlertTriangle, "var(--color-warning)"];
  return (
    <div style={{ ...LINE, color: done ? "var(--text-secondary)" : color }}>
      <Icon size={12} style={{ flexShrink: 0, marginTop: 2, color }} />
      <span>{children}</span>
    </div>
  );
}

/** A box for each thing the light needs that only the author knows. */
function Needs({ element, light, onChange }: FieldProps & { light: ColorLight }) {
  const given = answers(element, light);
  const params = Object.fromEntries(light.needs.map(({ param, def }) => [param, def]));
  const box = ({ param, label, def }: LightNeed) => (
    <FieldRow key={param} label={label}>
      <ParamInput
        def={def}
        value={String(given[param] ?? "")}
        onChange={(value) => onChange(answer(element, light, param, value))}
        savedParamKey={param}
        deviceId={light.device_id}
        values={given}
        params={params}
        allowDynamic
        placeholder={def.help || `Enter ${label}...`}
        style={{ flex: 1, minWidth: 0 }}
      />
    </FieldRow>
  );
  return <>{light.needs.map(box)}</>;
}

/** What the choice connected, or what is left to fill in. A row under its
 *  device's name says whose it is: two displays both have a "Show Text". */
function Outcome({ element, light }: { element: UIElement; light: ColorLight }) {
  const needs = stillNeeded(element, light);
  if (needs.length) return <Line done={false}>Fill in {listed(needs)} to connect this device.</Line>;
  const device = headingOf(light);
  return (
    <>
      <Line done>Color: {light.command_label}{device && ` on ${device}`}</Line>
      {light.dimmer && runsDimmer(element) && <Line done>Brightness: {light.dimmer.command_label}</Line>}
    </>
  );
}

/** The light that was chosen: what it needs, and what came of it. */
function Chosen(props: FieldProps & { light: ColorLight }) {
  return (
    <>
      <Needs {...props} />
      <Outcome element={props.element} light={props.light} />
    </>
  );
}

export function ColorLightSection({ element, found, onChange }: FieldProps & { found: ColorLights }) {
  const light = connectedLight(element, found.lights);
  const byHand = !light && sendsAColor(element);
  const choose = (id: string) => {
    const now = found.lights.find((one) => one.id === id);
    // The empty row of a picker connected by hand says where to change it.
    if (now || light) onChange(connect(element, light, now));
  };
  return (
    <>
      <FieldRow label="Device">
        <SearchableSelect
          value={light?.id ?? ""}
          onChange={choose}
          groups={lightGroups(found.lights)}
          placeholder={byHand ? "Set under Bindings" : "Choose a device..."}
          searchPlaceholder="Search devices..."
          style={{ flex: 1, minWidth: 0 }}
        />
      </FieldRow>
      {light && <Chosen element={element} light={light} onChange={onChange} />}
      {!byHand && !light && <Unconnected found={found} />}
    </>
  );
}

const LINK: CSSProperties = {
  padding: 0, border: "none", background: "none", color: "var(--accent)", font: "inherit", textDecoration: "underline", cursor: "pointer",
};

/** What the brightness bar does, or would do: said beside its tick box, because
 *  running a light's dimmer and darkening the color it is sent look the same
 *  until the light is dimmed somewhere else. */
export function BrightnessNote({ element, light, onChange }: FieldProps & { light: ColorLight | undefined }) {
  const useDimmer = () => onChange(turnBrightness(true, element, light));
  if (element.show_brightness !== true) {
    return light?.dimmer
      ? <>This light has a dimmer. <button type="button" onClick={useDimmer} style={LINK}>Add a brightness bar</button> to control it here.</>
      : <>Without Brightness, the color area picks colors at full brightness.</>;
  }
  if (holdsDimmer(element)) return <>The brightness bar runs the light&rsquo;s dimmer, from Min to Max.</>;
  return light?.dimmer
    ? <>The brightness bar makes the color darker. <button type="button" onClick={useDimmer} style={LINK}>Use the light&rsquo;s dimmer</button> instead.</>
    : <>The brightness bar makes the color itself darker. To run a dimmer, set it under Bindings.</>;
}
