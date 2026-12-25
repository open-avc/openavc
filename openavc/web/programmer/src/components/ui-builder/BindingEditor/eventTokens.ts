/**
 * The values each interaction hands its actions, offered under "This control"
 * in a command parameter's "$" picker.
 *
 * The runtime resolves them from the firing event (core/value_resolver.py):
 * $value is the value the user set, $input and $output a matrix route's, $mute
 * a mute's. Press, release and hold carry no value, so they offer none. A Color
 * Picker's change also carries its color in the other forms a light may take
 * (core/picked_color.py); pickedColorParams.ts chooses the one a command wants.
 */

import type { FIRING_CONTEXTS } from "../../../api/firingContext.gen";
import type { UIElement } from "../../../api/types";

export interface EventToken {
  key: string;
  label: string;
  /** What the value is for one real pick, shown beside it in the list. The Test
   *  button sends it, since a test has no finger on the control. */
  example?: string | number;
  /** What the example is, for the message that says what a test sent. */
  exampleWords?: string;
  /** What the value sets, when a command's driver can say which of its
   *  parameters take it (pickedColorParams.ts). */
  sets?: "color" | "brightness";
}

const VALUE_TOKEN: EventToken[] = [
  { key: "value", label: "value: the value the user just touched (slider position, select choice, etc.)" },
];
const ROUTE_TOKENS: EventToken[] = [
  { key: "input", label: "input: the routed input number" },
  { key: "output", label: "output: the routed output number" },
];
const MUTE_TOKENS: EventToken[] = [
  { key: "output", label: "output: the muted output number" },
  { key: "mute", label: "mute: true when muting, false when unmuting" },
];
const BY_INTERACTION: Record<string, EventToken[]> = {
  change: VALUE_TOKEN,
  submit: VALUE_TOKEN,
  select: VALUE_TOKEN,
  route: ROUTE_TOKENS,
  audio_route: ROUTE_TOKENS,
  mute_route: MUTE_TOKENS,
  audio_mute_route: MUTE_TOKENS,
};

type PressField = (typeof FIRING_CONTEXTS.press.fields)[number]["name"];

/** The forms a picked color comes in beside its code: COLOR_FIELDS in core/picked_color.py. */
export const COLOR_FIELDS: readonly PressField[] = [
  "hex", "red", "green", "blue", "red_fraction", "green_fraction", "blue_fraction", "rgb", "cie_x", "cie_y",
];

/** What a picked color is called in each form, and what it is for orange. */
export const COLOR_TOKENS: readonly EventToken[] = [
  { key: "value", label: "Picked color", example: "#FF8000", exampleWords: "orange as the picked color", sets: "color" },
  { key: "hex", label: "Picked color, no #", example: "FF8000" },
  { key: "red", label: "Picked red, 0 to 255", example: 255 },
  { key: "green", label: "Picked green, 0 to 255", example: 128 },
  { key: "blue", label: "Picked blue, 0 to 255", example: 0 },
  { key: "red_fraction", label: "Picked red, 0 to 1", example: 1 },
  { key: "green_fraction", label: "Picked green, 0 to 1", example: 0.502 },
  { key: "blue_fraction", label: "Picked blue, 0 to 1", example: 0 },
  { key: "rgb", label: "Picked red, green, blue", example: "255,128,0" },
  { key: "cie_x", label: "Picked color, CIE x", example: 0.543 },
  { key: "cie_y", label: "Picked color, CIE y", example: 0.407 },
];

/** Where a Color Picker's brightness bar was moved to, between the ends of its range. */
function brightnessToken({ min, max }: Pick<UIElement, "min" | "max">): EventToken {
  const [low, high] = [min ?? 0, max ?? 100];
  return {
    key: "value", label: `Brightness, ${low} to ${high}`, sets: "brightness",
    example: low + (high - low) / 2, exampleWords: "the brightness at half",
  };
}

/** What `interaction` on this control hands its actions, or undefined for nothing. */
export function eventTokensFor(
  element: Pick<UIElement, "type" | "min" | "max">, interaction: string,
): EventToken[] | undefined {
  if (element.type === "color_picker" && interaction === "change") return [...COLOR_TOKENS];
  if (interaction === "brightness") return [brightnessToken(element)];
  return BY_INTERACTION[interaction];
}

const INTERACTION_HELP: Record<string, string> = {
  press: "Runs when the element is tapped.",
  brightness: "Runs when the brightness bar is moved. Choose the command that dims the light, and the brightness is filled in.",
  change: "Runs when the value changes. Use $value in command parameters for the new value.",
  submit: "Runs when the keypad value is submitted. Use $value for the entered digits.",
  select: "Runs when a list row is tapped. Use $value for the row's value.",
  route: "Runs when a crosspoint is selected. Use $input and $output.",
  audio_route: "Audio-follow-video route. Use $input and $output.",
  mute_route: "Runs when an output's mute is toggled. Use $output and $mute.",
  audio_mute_route: "Audio mute when audio-follow-video is on. Use $output and $mute.",
};

/** The line under an interaction's heading: when it runs, and the values it hands over. */
export function interactionHelp(type: string, interaction: string): string | undefined {
  if (type === "color_picker" && interaction === "change") {
    return "Runs when a color is picked. Choose the command that sets the light's color, and the picked color is filled in.";
  }
  return INTERACTION_HELP[interaction];
}
