import { request } from "./base";
import type { DriverParamDef } from "./types";

/**
 * What a Color Picker can set the color of, each with the actions and readings
 * that connect it. Most are lights; a microphone's ring or a display's text is
 * one here too, with no dimmer.
 *
 * Worked out on the server (openavc/ui/color_lights.py) from what each driver
 * declares, because only the running system knows the lights a bridge has
 * listed. Nothing here is a guess from a name: a device whose driver says
 * nothing about color is not in the list, and is connected by hand.
 */

/** A reading a control can show, and what its driver calls it. */
export interface LightReading {
  key: string;
  label: string;
}

/** The light's own dimmer: what sets it, the range it takes and what it reads. */
export interface LightDimmer {
  action: Record<string, unknown>;
  command_label: string;
  reading: LightReading | null;
  min: number;
  max: number;
  /** Which of the light's `needs` its command takes too: one answer fills both. */
  needs: string[];
}

/** A parameter of the light's command that only the author can fill in. */
export interface LightNeed {
  param: string;
  label: string;
  def: Partial<DriverParamDef>;
}

export interface ColorLight {
  id: string;
  device_id: string;
  device_name: string;
  label: string;
  /** What it is to its device ("Light", "Room"), blank for the device itself. */
  kind: string;
  /** The control's action that sends the picked color. */
  action: Record<string, unknown>;
  command_label: string;
  reading: LightReading | null;
  needs: LightNeed[];
  dimmer: LightDimmer | null;
}

export interface ColorLights {
  lights: ColorLight[];
  /** Devices that take a color in what they list, and have not listed it yet. */
  waiting: { device_id: string; device_name: string }[];
}

export const getColorLights = () => request<ColorLights>("/ui/color-lights");
