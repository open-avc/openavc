import { request } from "./base";

/**
 * The lights a Color Picker can run, each with the actions and readings that
 * connect it.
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
}

export interface ColorLight {
  id: string;
  device_id: string;
  device_name: string;
  label: string;
  /** What it is to its device ("Light", "Room"), blank for a device that is one light. */
  kind: string;
  /** The control's action that sends the picked color. */
  action: Record<string, unknown>;
  command_label: string;
  reading: LightReading | null;
  /** The command's parameters only the author can fill in. */
  needs: { param: string; label: string }[];
  dimmer: LightDimmer | null;
}

export interface ColorLights {
  lights: ColorLight[];
  /** Devices that have color lights and have not listed them yet. */
  waiting: { device_id: string; device_name: string }[];
}

export const getColorLights = () => request<ColorLights>("/ui/color-lights");
