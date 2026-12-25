/**
 * The values each interaction hands its actions, offered under "This control"
 * in a command parameter's "$" picker.
 *
 * The runtime resolves them from the firing event (core/value_resolver.py):
 * $value is the value the user set, $input and $output a matrix route's, $mute
 * a mute's. Press, release and hold carry no value, so they offer none. A Color
 * Picker's change also carries its color in the other forms a light may take
 * (core/picked_color.py), described in the firing context's own words.
 */

import { FIRING_CONTEXTS } from "../../../api/firingContext.gen";

export interface EventToken {
  key: string;
  label: string;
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
  "red", "green", "blue", "red_fraction", "green_fraction", "blue_fraction", "rgb",
];

const COLOR_TOKENS: EventToken[] = [
  { key: "value", label: "value: the picked color as a code, like #FF8000" },
  ...FIRING_CONTEXTS.press.fields
    .filter((field) => COLOR_FIELDS.includes(field.name))
    .map((field) => ({ key: field.name, label: `${field.name}: ${field.description}` })),
];

/** What `interaction` on a control of this type hands its actions, or undefined for nothing. */
export function eventTokensFor(type: string, interaction: string): EventToken[] | undefined {
  if (type === "color_picker" && interaction === "change") return COLOR_TOKENS;
  return BY_INTERACTION[interaction];
}

const INTERACTION_HELP: Record<string, string> = {
  press: "Runs when the element is tapped.",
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
    return "Runs when a color is picked. Use $value for the color as a code like #FF8000, or $red, $green and $blue for its parts.";
  }
  return INTERACTION_HELP[interaction];
}
