/**
 * What a panel being tried out is given to draw (PanelPreviewFrame's `showAs`):
 * the sample page in Panel Settings > Automatic behavior, in the project's own
 * theme and stylesheet, and the state either it or a page of the project shows
 * a case with. The panel does the rest (web/panel/modules/tryout.js); it is
 * connected to nothing, so the devices named here do not exist and nothing is
 * sent to one that does.
 */
import type { ProjectConfig, UIElement, UIPage, UISettings } from "../../../api/types";
import { actionsInPlace, stepAndBranches } from "../bindingActions";
import type { ShowAs } from "./behaviors";

export const SAMPLE_PAGE_ID = "automatic_behavior_sample";
export const SAMPLE_WIDTH = 640;
export const SAMPLE_HEIGHT = 480;
/** The type scale of a 1280 by 800 panel, so the small words read on a page this size. */
export const SAMPLE_VMIN = 8;

const PROJECTOR = "sample_projector";
const MIXER = "sample_mixer";

/** An element as the server hands it to a panel: with the devices its press commands. */
type ServedElement = UIElement & { action_devices?: string[] };

const command = (device: string, name: string) => ({ action: "device.command", device, command: name });

const ELEMENTS: readonly ServedElement[] = [
  {
    id: "sample_start", type: "button", label: "System On", style: {},
    bindings: { do: { press: [{ action: "macro", macro: "sample_system_on" }] } },
  },
  {
    id: "sample_power", type: "button", label: "Projector", style: {}, action_devices: [PROJECTOR],
    bindings: { do: { press: [command(PROJECTOR, "power_on")] } },
  },
  {
    id: "sample_input", type: "label", text: "", style: {},
    bindings: { show: { value: { key: `device.${PROJECTOR}.input`, format: "Input: {value}" } } },
  },
  {
    id: "sample_level", type: "gauge", label: "Lamp", min: 0, max: 100, unit: "%", style: {},
    bindings: { show: { value: { key: `device.${PROJECTOR}.lamp` } } },
  },
  {
    id: "sample_volume", type: "slider", label: "Volume", min: 0, max: 100, step: 1, style: {}, action_devices: [MIXER],
    bindings: {
      show: { value: { key: `device.${MIXER}.level` } },
      do: { change: [command(MIXER, "set_level")] },
    },
  },
];

/** A picture that is not there, for the case that is about one. */
const MISSING: ServedElement = {
  id: "sample_picture", type: "image", src: "assets://not_in_this_project.png", style: {}, bindings: {},
};

const PLACES = {
  sample_start: { x: 5, y: 5, w: 43, h: 26 },
  sample_power: { x: 52, y: 5, w: 43, h: 26 },
  sample_input: { x: 5, y: 36, w: 43, h: 14 },
  sample_level: { x: 52, y: 35, w: 43, h: 36 },
  sample_picture: { x: 5, y: 36, w: 43, h: 34 },
  sample_volume: { x: 5, y: 74, w: 90, h: 22 },
};

function samplePage(showAs: ShowAs): UIPage {
  const elements = showAs === "notes"
    ? ELEMENTS.map((element) => (element.id === "sample_input" ? MISSING : element))
    : ELEMENTS;
  return {
    id: SAMPLE_PAGE_ID,
    name: "Sample",
    page_type: "page",
    snap: { enabled: false, x: 5, y: 5 },
    elements: [...elements],
    layouts: [{ id: "landscape", orientation: "landscape", primary: true, placements: PLACES, hidden: [] }],
  } as UIPage;
}

/** The project with only the sample page in it, drawn with these settings and this stylesheet. */
export function sampleProject(project: ProjectConfig, settings: UISettings, css: string, showAs: ShowAs): ProjectConfig {
  return {
    ...project,
    ui: { ...project.ui, settings, custom_css: css, pages: [samplePage(showAs)], master_elements: [], page_groups: [] },
  };
}

const AWAY_DETAIL = "Not answering. Check its power and network connection.";
const PLATFORM_KEYS = new Set(["presence", "connected", "enabled", "name", "offline_reason", "offline_detail", "restart_seconds"]);

/** What the devices themselves say in a case: away, or here. */
function deviceWords(ids: readonly string[], away: boolean): Record<string, unknown> {
  return Object.fromEntries(ids.flatMap((id) => [
    [`device.${id}.presence`, away ? "offline" : "online"],
    [`device.${id}.connected`, !away],
    [`device.${id}.offline_detail`, away ? AWAY_DETAIL : ""],
  ]));
}

/** A device's own reading (`device.<id>.<property>`), not one of the platform's words about it. */
function isReading(key: string): boolean {
  const [first, , property] = key.split(".");
  return first === "device" && !PLATFORM_KEYS.has(property);
}

/** `state` as it is in a case, over the devices named. */
export function stateIn(showAs: ShowAs, state: Record<string, unknown>, devices: readonly string[]): Record<string, unknown> {
  const kept = showAs === "no_value"
    ? Object.fromEntries(Object.entries(state).filter(([key]) => !isReading(key)))
    : state;
  return {
    ...kept,
    ...deviceWords(devices, showAs === "device_away"),
    "system.simulation_active": showAs === "simulated_tag",
  };
}

export function sampleState(showAs: ShowAs): Record<string, unknown> {
  const readings = {
    [`device.${PROJECTOR}.input`]: "HDMI 1",
    [`device.${PROJECTOR}.lamp`]: 72,
    [`device.${MIXER}.level`]: 40,
  };
  return stateIn(showAs, readings, [PROJECTOR, MIXER]);
}

type Action = Record<string, unknown>;

/** Every step of a macro, the ones in its conditions too. */
function stepsOf(project: ProjectConfig, macroId: unknown): Action[] {
  const macro = project.macros?.find((m) => m.id === macroId);
  return (macro?.steps ?? []).flatMap(stepAndBranches) as unknown as Action[];
}

/** The devices an element's actions command, through the macros they run too. */
function commandedDevices(element: UIElement, project: ProjectConfig): string[] {
  const actions: Action[] = actionsInPlace(element).map(([, , action]) => action);
  const followed = new Set<unknown>();
  // The list grows as each macro found adds its steps.
  for (const { action, macro } of actions) {
    if (action !== "macro" || followed.has(macro)) continue;
    followed.add(macro);
    actions.push(...stepsOf(project, macro));
  }
  const commands = actions.filter(({ action, device }) => action === "device.command" && device);
  return [...new Set(commands.map(({ device }) => String(device)))];
}

/** The project with each control told which devices its actions command, as the
 *  server tells a panel, so a page of it can be shown with them away. */
export function withActionDevices(project: ProjectConfig): ProjectConfig {
  const served = <T extends UIElement>(element: T): T => ({ ...element, action_devices: commandedDevices(element, project) });
  return {
    ...project,
    ui: {
      ...project.ui,
      pages: project.ui.pages.map((page) => ({ ...page, elements: page.elements.map(served) })),
      master_elements: project.ui.master_elements?.map(served),
    },
  };
}
