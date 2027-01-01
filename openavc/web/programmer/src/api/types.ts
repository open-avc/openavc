// TypeScript types mirroring Python Pydantic models from openavc/core/project_loader.py

import type {
  CONFIDENCE_LEVELS,
  DriverParamDef,
  EnumOption,
  ParamOptionsFrom,
  ParamTypeFrom,
} from "./types.gen";
import { compareVersions } from "./versionRule";

export interface ProjectMeta {
  id: string;
  name: string;
  description: string;
  created: string;
  modified: string;
  /** Which project this is, made when it was made; the server keeps it
   *  through every save. An import of a project file is the same project
   *  when it names this stamp. */
  uuid?: string;
}

export interface DeviceConfig {
  id: string;
  driver: string;
  name: string;
  config: Record<string, unknown>;
  enabled?: boolean;
  pending_settings?: Record<string, unknown>;
  // Project-side metadata for child entities owned by this device. Keyed
  // by child_type -> padded local_id -> ChildEntityConfig. Empty for
  // devices whose drivers don't declare child_entity_types.
  child_entities?: Record<string, Record<string, ChildEntityConfig>>;
}

export interface ChildEntityConfig {
  label: string;
  config: Record<string, unknown>;
}

export interface DeviceGroup {
  id: string;
  name: string;
  device_ids: string[];
}

export interface VariableValidation {
  min?: number | null;
  max?: number | null;
  allowed?: string[] | null;
}

export interface VariableConfig {
  id: string;
  type: string;
  default: unknown;
  label: string;
  description?: string;
  persist?: boolean;
  source_key?: string;
  source_map?: Record<string, unknown>;
  validation?: VariableValidation | null;
}

/** One value of a monitored reading: what it is called, and whether it is normal.
 *  `normal` unset is unset, not false — naming a value is vocabulary, and
 *  vocabulary must not silently turn every other value into an alert. */
export interface MonitorStateEntry {
  label?: string;
  normal?: boolean | null;
}

/** One monitored reading: a state key this room says matters.
 *  Written by both authoring doors into the project's one `monitors` list.
 *  See openavc/core/monitors.py — the judgement lives there and is mirrored in
 *  monitorHelpers.ts. */
export interface MonitorConfig {
  key: string;
  label?: string;
  unit?: string;
  type?: string;
  normal_min?: number | null;
  normal_max?: number | null;
  /** Decimal places for a numeric reading. Unset is "as reported", not zero.
   *  Same word and same meaning as the UI element property below. */
  display_decimals?: number | null;
  states?: Record<string, MonitorStateEntry>;
  duration_seconds?: number;
}

export interface StepCondition {
  key: string;
  operator: string; // eq, ne, gt, lt, gte, lte, truthy, falsy
  value?: unknown;
}

export interface MacroStep {
  action: string;
  device?: string;
  group?: string;  // group.command: target device group ID
  command?: string;
  params?: Record<string, unknown>;
  seconds?: number;
  key?: string;
  value?: unknown;
  macro?: string;
  event?: string;
  payload?: Record<string, unknown>;
  page?: string; // ui.navigate: target page id, or "$back" / "$dismiss"; ui.subpage: the sub-page to show
  container?: string; // ui.subpage: the Sub-page Container that shows it
  // ui.navigate / ui.subpage: which panels move ("all" when absent, "pressed",
  // "named"), and the names for "named" (components/shared/panelTargets.ts)
  panels?: string;
  panel_names?: string[];

  // help.request ("Ask for help") — every field optional. `message` resolves
  // $var. / $trigger. references INSIDE the sentence, unlike other step
  // values, because it is prose going to a person. `cooldown` is seconds and
  // guards against a trigger loop, not against people; 0 always sends.
  // help.clear ("Clear Help Request") takes no fields.
  message?: string;
  severity?: string;
  cooldown?: number;
  description?: string;

  // Conditional step fields (action == "conditional")
  condition?: StepCondition;
  then_steps?: MacroStep[];
  else_steps?: MacroStep[];

  // wait_until step fields (action == "wait_until")
  // timeout is seconds; null means "never time out"
  timeout?: number | null;
  on_timeout?: string; // one of STEP_FIELDS.wait_until.on_timeout's words; any other runs as its default

  // Step-level guard
  skip_if?: StepCondition;

  // Device offline guard
  skip_if_offline?: boolean;
}

export interface TriggerCondition {
  key: string;
  operator: string;
  value?: unknown;
}

export interface TriggerConfig {
  id: string;
  type: string; // "schedule" | "state_change" | "event" | "startup"
  enabled: boolean;

  // Schedule
  cron?: string;

  // State change
  state_key?: string;
  state_operator?: string;
  state_value?: unknown;

  // Event
  event_pattern?: string;

  // Execution control
  delay_seconds?: number;
  debounce_seconds?: number;
  cooldown_seconds?: number;
  overlap?: string; // "skip" | "queue" | "allow"

  // Guard conditions
  conditions?: TriggerCondition[];
}

export interface MacroConfig {
  id: string;
  name: string;
  steps: MacroStep[];
  triggers?: TriggerConfig[];
  stop_on_error?: boolean;
  cancel_group?: string;
  // Macro-level throttle, enforced at the engine chokepoint so it applies
  // however the macro is fired (script, REST, AI, UI, trigger, another macro).
  overlap?: 'skip' | 'queue' | 'allow';
  cooldown_seconds?: number;
}

/** Where an element sits, as a percentage of its parent box. */
export interface Placement {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * One arrangement of a page's elements. Elements live on the page and are
 * shared by every layout; a layout only says where they sit, and a secondary
 * layout only has to say what moved.
 */
export interface Layout {
  id: string;
  /** `landscape` or `portrait`. A word a later version saved is kept as
   *  written, and no screen is matched to it. */
  orientation: string;
  primary: boolean;
  inherits?: string | null;
  placements: Record<string, Placement>;
  hidden: string[];
}

/** Authoring-only snap increment, in percent. Changing it moves nothing. */
export interface SnapConfig {
  enabled: boolean;
  x: number;
  y: number;
}

export interface UIElementOption {
  label: string;
  value: string;
  /** The state key of its live name, shown in place of its label. */
  label_key?: string;
}

/** Set by whoever places the element, not by whoever wrote the code inside it.
 *  Devices and variables are named by id, and the one list covers both
 *  directions: a control that may read a device may command it. */
export interface ElementGrant {
  devices: string[];
  variables: string[];
  macros: boolean;
  navigate: boolean;
}

/** How a button shows that a macro its press runs is going. */
export type MacroRunningLook = "pulse" | "wheel" | "progress" | "off";

/** What the panel does on its own for one control, where the control differs
 *  from the project's setting (UISettings.auto_*). Absent follows the project. */
export interface ElementAutomatic {
  device_away?: boolean | null;
  no_value?: boolean | null;
  macro_running?: MacroRunningLook | null;
  command_refused?: boolean | null;
  error_messages?: boolean | null;
  touch_effects?: boolean | null;
  notes?: boolean | null;
}

export interface UIElement {
  id: string;
  type: string;
  automatic?: ElementAutomatic | null;
  label?: string;
  text?: string;
  min?: number;
  max?: number;
  step?: number;
  output_min?: number;
  output_max?: number;
  scale_to_full?: boolean;
  response?: string; // slider/fader taper: "linear" | "logarithmic"
  response_db_range?: number; // logarithmic taper: dB span of the throw
  send_on_release?: boolean; // slider/fader/color_picker: send only when the drag ends
  send_throttle_ms?: number; // slider/fader/color_picker: min ms between live sends
  /** Color Picker: how its color area is drawn, "wheel" or "rectangle". */
  picker_shape?: string | null;
  /** Color Picker: the parts it draws. The color area and the swatches unless
   *  one is false, the brightness bar only when it is true (`pickerParts`). */
  show_color_area?: boolean | null;
  show_swatches?: boolean | null;
  show_brightness?: boolean | null;
  /** Color Picker: the colors one tap picks, each a "#RRGGBB" code. */
  swatches?: string[] | null;
  display_decimals?: number; // slider/fader/gauge/label: decimal places in the value readout
  target_page?: string;
  /** page_nav: lit while its target page or overlay is on this panel's screen. */
  highlight_current?: boolean;
  options?: UIElementOption[];
  placeholder?: string;
  src?: string;
  preset_number?: number;
  icon?: string;
  icon_position?: string;
  icon_size?: number;
  icon_color?: string;
  display_mode?: string;
  button_image?: string;
  image_fit?: string;
  object_fit?: string;
  image_blend_mode?: string;
  image_opacity?: number;
  frameless?: boolean;
  // Gauge
  unit?: string;
  arc_angle?: number;
  zones?: Array<{ from: number; to: number; color: string }>;
  // Slider / Level meter / Fader
  orientation?: string;
  thumb_size?: number;
  // Clock
  clock_mode?: string;
  format?: string;
  timezone?: string;
  target_time?: string;
  start_key?: string;
  duration_minutes?: number;
  // Keypad
  digits?: number;
  auto_send?: boolean;
  auto_send_delay_ms?: number;
  keypad_style?: string;
  show_display?: boolean;
  mask_display?: boolean;
  // Group
  label_position?: string;
  // List
  list_style?: string;
  item_height?: number;
  items?: UIElementOption[];
  // Matrix
  // A matrix is two lists: what can be routed, and what it can be routed to.
  // Each is either the entries written out or a generator standing for them
  // (`{from: {count, route_key, ...}, exclude, overrides}`), which is why both
  // are typed loosely here -- the shape that decides between them lives in
  // openavc/ui/matrix_model.py, and the server expands it before any renderer
  // sees it. Every other key is read straight.
  matrix_config?: {
    sources?: unknown;
    destinations?: unknown;
    audio_follow_video?: boolean;
    show_lock?: boolean;
    show_mute?: boolean;
    presets?: { name: string; macro?: string }[];
  };
  matrix_style?: string;
  // Plugin element
  plugin_type?: string;
  plugin_id?: string;
  plugin_config?: Record<string, unknown>;
  // Custom control: a page in the project's ui/ folder, run in a sandboxed
  // iframe. custom_file is relative to that folder ("room_map/index.html").
  custom_file?: string;
  custom_config?: Record<string, unknown>;
  /** What an iframe element (custom control or plugin panel element) may reach
   *  in the room. Absent means nothing: it draws, and sees and sends nothing. */
  grant?: ElementGrant;
  parent?: string | null;
  aspect_lock?: number | null;
  /** Sub-page Container: the sub-page it opens on (none: an empty box until
   *  it is switched), and how that sub-page takes the box, one of
   *  `PROJECT_VALUES.UIElement.subpage_fit`'s words. */
  default_page?: string | null;
  subpage_fit?: string | null;
  /** Web Page: the http(s) page it shows, in a sandboxed frame that reaches
   *  nothing in the room. */
  url?: string | null;
  /** Web Page: what the page may do beyond running scripts, each one of
   *  `PROJECT_VALUES.UIElement.sandbox_permissions`'s words. */
  sandbox_permissions?: string[] | null;
  /** Web Page: which part of the page shows. The page is drawn
   *  `web_page_width` pixels wide and scaled so that width fills the box,
   *  `web_zoom` percent enlarges it from there, and `web_left` and `web_top`
   *  are how far across and down the page, in its own pixels, the box
   *  starts. All unset: the page at the box's own size. */
  web_page_width?: number | null;
  /** How tall the window the page is drawn in is, in the page's pixels.
   *  Left out, it ends at the bottom of the box. */
  web_page_height?: number | null;
  web_zoom?: number | null;
  web_left?: number | null;
  web_top?: number | null;
  /** Web Page: true keeps the page from being scrolled. */
  web_scroll_lock?: boolean | null;
  css_class?: string | null;
  /** A word this control passes to whatever it runs, read in a macro as
   *  $trigger.tag, so one macro can serve a whole array of controls. */
  tag?: string | null;
  /** Authoring-time protection: no drag, resize, nudge or delete. Absent on a
   *  project saved before the field existed, which reads the same as false. */
  locked?: boolean;
  style: Record<string, unknown>;
  bindings: Record<string, unknown>;
}

export interface OverlayConfig {
  width?: number;
  height?: number;
  position?: string;
  backdrop?: string;
  dismiss_on_backdrop?: boolean;
  animation?: string;
  side?: string;
}

export interface PageBackground {
  color?: string;
  image?: string;
  image_opacity?: number;
  image_size?: string;
  image_position?: string;
  gradient?: {
    type: string;
    angle: number;
    from: string;
    to: string;
  };
}

export interface UIPage {
  id: string;
  name: string;
  page_type?: string;
  /** "custom" hands the whole screen to a page in the project's ui/ tree, in
   *  one sandboxed frame. The elements below are kept and are not drawn. */
  render_mode?: "elements" | "custom";
  /** Only read when render_mode is "custom": a relative path inside ui/, and
   *  the settings handed to that page in its opening message. */
  custom_file?: string | null;
  custom_config?: Record<string, unknown>;
  /** What the author's page may reach. Same shape as an element's grant. */
  grant?: ElementGrant;
  overlay?: OverlayConfig;
  /** A theme of the page's own; blank or absent is the project's. */
  theme_id?: string;
  background?: PageBackground;
  snap: SnapConfig;
  elements: UIElement[];
  layouts: Layout[];
}

export interface UISettings {
  theme: string;
  theme_id: string;
  theme_overrides: Record<string, unknown>;
  accent_color: string;
  font_family: string;
  lock_code: string;
  idle_timeout_seconds: number;
  idle_page: string;
  page_transition: string;
  page_transition_duration: number;
  element_entry: string;
  element_stagger_ms: number;
  element_stagger_style?: string;
  /** Absent means on: a panel says why a press failed unless told not to. */
  show_error_messages?: boolean;
  /** What the panel does on its own, each on when absent
   *  (components/ui-builder/automatic/behaviors.ts says what each one is). */
  auto_device_away?: boolean;
  auto_no_value?: boolean;
  auto_macro_running?: MacroRunningLook;
  auto_command_refused?: boolean;
  auto_offline_cover?: boolean;
  auto_connection_tag?: boolean;
  auto_simulated_tag?: boolean;
  auto_touch_effects?: boolean;
  auto_notes?: boolean;
}

export interface MasterElement extends UIElement {
  pages: string | string[];
  /** Viewport percentages keyed by orientation, so it is valid on every page. */
  placements: Record<string, Placement>;
  hidden: boolean;
}

export interface PageGroup {
  name: string;
  pages: string[];
}

export interface UIConfig {
  settings: UISettings;
  /** Project stylesheet; the other half of UIElement.css_class. No editor yet. */
  custom_css?: string;
  pages: UIPage[];
  master_elements?: MasterElement[];
  page_groups?: PageGroup[];
}

export interface ScriptConfig {
  id: string;
  file: string;
  enabled: boolean;
  description: string;
}

export interface PythonDriverInfo {
  id: string;
  filename: string;
  name: string;
  manufacturer: string;
  category: string;
  loaded: boolean;
  load_error: string | null;
  devices_using: string[];
}

export interface ISCConfig {
  enabled: boolean;
  shared_state: string[];
  auth_key: string;
  peers: string[];
  // Glob allowlist (matched against "<device_id>.<command>") for device
  // commands a remote peer may run on this instance. Empty = deny all.
  allowed_remote_commands: string[];
}

export interface DriverDependency {
  driver_id: string;
  driver_name: string;
  version: string;
  source: string; // "builtin" | "community" | "user" | "unknown"
}

export interface PluginConfig {
  enabled: boolean;
  config: Record<string, unknown>;
}

export interface PluginDependency {
  plugin_id: string;
  plugin_name: string;
  version: string;
  source: string;
  platforms: string[];
}

/** A package a plugin needs that its install could not install as asked,
 *  worded by the server, and whether Retry could install it. */
export interface NeedsAttentionLine {
  text: string;
  retry: boolean;
}

export interface PluginInfo {
  plugin_id: string;
  name: string;
  version: string;
  author: string;
  description: string;
  /**
   * Markdown-formatted "How to Use" content shown on the plugin detail page.
   * Renders below the one-line description. Plugins set this in PLUGIN_INFO
   * to give users in-IDE instructions instead of pointing at the README.
   */
  usage?: string;
  category: string;
  license?: string;
  /** "running" | "stopped" | "error" | "missing" | "incompatible", or
   *  "load_failed": installed, but its code did not load (`error` says why). */
  status: string;
  /** What its install left unmet, beside its status (absent when nothing is). */
  needs_attention?: NeedsAttentionLine[];
  platforms: string[];
  capabilities: string[];
  /** Whether the project turns the plugin on (absent from an older server). */
  enabled?: boolean;
  /**
   * Iframe sandbox tokens granted to the plugin's panel elements (union
   * across elements, server-sanitized). "allow-same-origin" means the
   * plugin's panel UI runs with full page access — shown as a trust grant.
   */
  sandbox_permissions?: string[];
  /** Top-level short route for the plugin's guest router (e.g. "present" -> /present). */
  guest_alias?: string;
  installed: boolean;
  compatible: boolean;
  /** Named by this system's installer as part of the system: it cannot be
   *  uninstalled, and is not updated from the community catalog. */
  part_of_system?: boolean;
  /** Why the server will not uninstall the plugin now, in its own sentence
   *  (the installer's rule); absent when it may be uninstalled. */
  uninstall_refusal?: string;
  error?: string;
  /**
   * The plugin's problem record: what did not work while the plugin itself
   * did, subject -> sentence for its page. Subjects: "guest_alias" (its
   * short guest address was not set up), "guest_routes" and "routes" (a
   * mount that failed). Absent when there is nothing to say.
   */
  problems?: Record<string, string>;
  missing_reason?: string;
  config_schema?: Record<string, SchemaField>;
  has_config_schema?: boolean;
  has_surface_layout?: boolean;
  has_extensions?: boolean;
  dependencies?: string[];
}

export interface SchemaField {
  type: string;
  label: string;
  description?: string;
  default?: unknown;
  required?: boolean;
  placeholder?: string;
  pattern?: string;
  max_length?: number;
  min?: number;
  max?: number;
  step?: number;
  options?: { value: string; label: string }[];
  fields?: Record<string, SchemaField>;
  item_schema?: Record<string, SchemaField>;
  collapsed?: boolean;
  visible_when?: Record<string, unknown>;
  min_items?: number;
  max_items?: number;
  device_field?: string;
}

/** Settings the project carries to every panel it is deployed to.
 *
 *  Only settings that fail SAFE live here: a project file is movable (cloud
 *  template, import, backup restore, the AI), so anything that could make a
 *  panel unreachable -- network, auth, cloud identity, TLS -- stays in
 *  system.json and never travels. See ProjectSettings in project_loader.py. */
export interface DisplaySettings {
  idle_dim_enabled: boolean;
  idle_dim_timeout_seconds: number;
  /** Percent of the panel's configured brightness. 0 means blackout. */
  idle_dim_level_percent: number;
  idle_dim_wake_passes_touch: boolean;
  idle_dim_hold_state_key: string;
  /** The panel's normal brightness, 1-100. null = not managed. */
  brightness_percent: number | null;
}

export interface ProjectDeviceSettings {
  /** null = defer to the instance's own system.json. */
  reconnect_interval_seconds: number | null;
}

export interface ProjectSettings {
  display: DisplaySettings;
  devices: ProjectDeviceSettings;
}

export interface ProjectConfig {
  openavc_version: string;
  project: ProjectMeta;
  settings: ProjectSettings;
  devices: DeviceConfig[];
  device_groups: DeviceGroup[];
  connections: Record<string, Record<string, unknown>>;
  driver_dependencies: DriverDependency[];
  plugin_dependencies: PluginDependency[];
  plugins: Record<string, PluginConfig>;
  variables: VariableConfig[];
  monitors: MonitorConfig[];
  macros: MacroConfig[];
  ui: UIConfig;
  scripts: ScriptConfig[];
  isc: ISCConfig;
  /** Each collection added and not taken out, kept by the server: what it
   *  brought, and what of it is still not connected. Absent before the first. */
  added_collections?: {
    id: string;
    name: string;
    /** The collection it was added from, by id. */
    collection?: string;
    parts: Record<string, Record<string, string>>;
    waiting: Record<string, unknown>;
    /** Set on one that is open to be changed: the collection it is, the page
     *  it is on, and by kind each name it has here, with the one it was saved with. */
    editing?: { id: string; page: string; names?: Record<string, Record<string, string>> } | null;
  }[];
}

// --- Driver Definition types ---
// Generated from the platform's driver-contract registry — see
// types.gen.ts (rendered by: python -m openavc.drivers.contract_gen).

export * from "./types.gen";

// --- API response types ---

export interface DeviceSettingDef {
  type: string;
  label: string;
  help: string;
  state_key?: string;
  default?: unknown;
  setup?: boolean;
  unique?: boolean;
  secret?: boolean;
  // Enum options — bare wire values or {value, label} pairs (see EnumOption).
  values?: EnumOption[];
  min?: number;
  max?: number;
  regex?: string;
}

/** A device setting as the device's settings answer serves it: its
 *  declaration, the state variable a write of it is read back through (the
 *  declaration's, or the setting's own key when it names none; null when the
 *  driver declares no such variable, so nothing reads it back) and the value
 *  there (null with no variable). */
export interface DeviceSettingValue extends Omit<DeviceSettingDef, "state_key"> {
  state_key: string | null;
  current_value: unknown;
}

/** A typed port a bridge device advertises (from a driver's
 *  DRIVER_INFO["bridge"]["ports"]). Other devices connect *through* these.
 *  Serial ports carry a `passthrough_port` (the TCP port on the bridge host
 *  that transparently pipes that serial line, e.g. 4999); an IR port sends
 *  each code through the bridge at send time and omits it; no device connects
 *  through a relay port yet. */
export interface BridgePort {
  id: string;
  kind: string; // "serial" | "ir" | "relay"
  passthrough_port?: number;
  label?: string;
}

export interface DriverInfo {
  id: string;
  name: string;
  manufacturer: string;
  category: string;
  manufacturer_installed?: boolean;
  /** The plugin the driver came with, when it is one's own: it is updated
   *  and uninstalled with that plugin, never on its own. */
  plugin?: { id: string; name: string } | null;
  /** The models the driver lists, per manufacturer. */
  compatible_models?: CommunityDriver["compatible_models"];
  description?: string;
  version?: string;
  author?: string;
  /** Primary wire transport ("tcp" | "serial" | "udp" | "http" | "osc"). */
  transport?: string;
  /** Multi-transport drivers (e.g. ["tcp", "serial"]) — the connection picker
   *  offers "Direct serial" / "Through a bridge" for serial-capable drivers. */
  transports?: string[];
  /** Present + non-empty `ports` => this driver is a bridge other devices can
   *  connect through. */
  bridge?: { ports?: BridgePort[] };
  commands: Record<string, unknown>;
  config_schema: Record<string, unknown>;
  default_config?: Record<string, unknown>;
  state_variables?: Record<string, unknown>;
  device_settings?: Record<string, DeviceSettingDef>;
  /** The per-child rosters this driver declares (channels, outputs, zones).
   *  For half the catalog this is where the real control surface lives, so the
   *  driver list ships it and the driver detail panel shows it — a switcher's
   *  per-output state exists before any device does. Same shape the runtime
   *  children endpoint returns; the counts are only known once a device
   *  connects. */
  child_entity_types?: Record<string, ChildEntityTypeSchema>;
  help?: { overview?: string; setup?: string };
}

// --- Device Actions (Quick Action strip) ---

/** One leaf condition in an action's visible_when. Same shape the panel and
 *  Stream Deck use. `key` may contain `$id`, replaced with the device id. */
export interface ActionCondition {
  key: string;
  operator?: string; // eq, ne, gt, lt, gte, lte, truthy, falsy
  value?: unknown;
}

/** A single condition, or an any/all group of them. */
export type ActionVisibleWhen =
  | ActionCondition
  | { all: ActionCondition[] }
  | { any: ActionCondition[] };

/** A param field for an action's input dialog (subset of the command/config
 *  schema field shape the Send Command form already renders). */
export interface ActionParam {
  type?: string; // string, integer, number, boolean, enum, password, child_id, file
  accept?: string[];
  max_bytes?: number;
  label?: string;
  help?: string;
  required?: boolean;
  // Enum options — bare wire values or {value, label} pairs (see EnumOption).
  values?: EnumOption[];
  min?: number;
  max?: number;
  pattern?: string;
  // False keeps the value's edge spaces; see DriverParamDef.
  trim?: boolean;
  default?: unknown;
  secret?: boolean;
  // How the device takes a color; see DriverParamDef.
  color_form?: DriverParamDef["color_form"];
  child_type?: string;
  // Option providers — see DriverParamDef for the full contract.
  options_state?: string;
  options_from?: ParamOptionsFrom;
  type_from?: ParamTypeFrom;
}

/** A driver-declared action, resolved by the backend (quick_actions sugar
 *  folded into the unified list). */
export interface DeviceAction {
  id: string;
  kind: "command" | "setup" | "link";
  label: string;
  icon?: string | null; // lucide icon name
  /** What to ask before running it, worded by the server (a command's
   *  `confirm: true` asks "Send <label>?"); null to run at once. A setup
   *  wizard shows only the driver's own sentence here, else its own words. */
  confirm?: string | null;
  visible_when?: ActionVisibleWhen | null;
  availability: "online" | "offline" | "always";
  params: Record<string, ActionParam>;
  command?: string; // kind === "command": the command id invoked
  url?: string; // kind === "link": URL to open (host-substituted by the backend)
}

// Where a device connects after every layer: the driver's default port,
// the device's config, the connections table, and a bridge's rewrite.
// `port` is a path for serial; `bridge` is the bridge device's id when the
// device is set to go through one, "" otherwise. A device whose bridge
// connection cannot be completed has no host and no port: it connects nowhere.
export interface DeviceAddress {
  transport: string;
  host: string;
  port: number | string | null;
  bridge: string;
}

// POST /devices/{id}/test. `connection` is the address that was tried;
// `note` says what a success did not prove (a UDP device has no connection
// to open), or that a simulated device's test reached the simulator
// (`simulated`).
export interface DeviceConnectionTest {
  success: boolean;
  error: string | null;
  latency_ms: number | null;
  connection?: DeviceAddress;
  note?: string;
  simulated?: boolean;
  /** The connected device whose driver holds this address: the test opened no connection. */
  in_use_by?: string;
}

export interface DeviceInfo {
  ownership?: "manufacturer";
  /** Product hardware only: Wait for completion's default and limit, in seconds. */
  completion_wait?: { default: number; max: number };
  physical_identity?: string;
  permitted_actions?: string[];
  id: string;
  name: string;
  driver: string;
  /** The device's state as the server records it: a driver runs it, the
   *  project disables it, its driver is not installed, its driver could not
   *  set it up, or its settings could not be worked out. */
  status?: "running" | "disabled" | "orphaned" | "driver_failed" | "settings_failed";
  connected: boolean;
  /** Null when the device's settings could not be worked out. */
  connection?: DeviceAddress | null;
  orphaned?: boolean;
  /** Why the device waits for its driver, in the server's words. */
  orphan_reason?: string;
  /** Present only when its driver's file is installed but did not load: why. */
  driver_load_error?: string;
  enabled?: boolean;
  state: Record<string, unknown>;
  commands: Record<string, unknown>;
  /** What each command asks before a person sends it from Send Command, by
   *  name, worded by the server; a command that asks nothing is left out. */
  command_confirms?: Record<string, string>;
  actions?: DeviceAction[];
  driver_info: Record<string, unknown>;
  config?: Record<string, unknown>;
  /** The settings whose login the project marks saved on this system and
   *  this system does not have: the device waits for them ("Needs login").
   *  Names only, never a value. */
  needs_login?: string[];
  /** Present, and true, while the device is offline for something its driver's
   *  own file holds, which no setting of the device changes. */
  driver_at_fault?: boolean;
  /** A product describing itself (equipment): what of its description
   *  OpenAVC reads past or works around, one sentence a kind. Absent when
   *  there is nothing to say. */
  model_notices?: string[];
  /** Commands, replies, state values or IR codes the device's config holds
   *  that its driver does not take: what they replace of the driver's and
   *  what they add, in the server's sentences. They run over the driver's;
   *  absent when the driver takes all the device authors. */
  own_protocol_notes?: string[];
  /** The config keys those notes are about (commands, responses,
   *  state_variables, ir_codes): what the note's Remove takes out of the
   *  device's settings. Present with the notes. */
  own_protocol_sections?: string[];
  /** Each row of the device's own protocol (a command, a reply rule, a
   *  state variable) the device cannot use, in the server's sentence naming
   *  the row. Absent when there are none. */
  own_protocol_problems?: string[];
}

/** One row of a device's own protocol as the server reads it
 *  (`POST /api/devices/{id}/own-protocol`, drivers/own_protocol_rows.py).
 *  The device page's editor edits these and writes them back. */
export interface OwnProtocolRow {
  /** A command's, state variable's or IR code's name; a reply's place in its
   *  list, from 0. */
  key: string | number;
  /** The row as the device's settings hold it. */
  written: unknown;
  /** "command", a reply's mode ("contains", "prefix_number", "prefix_text",
   *  "regex", "json"), "variable" or "ir_code"; null for a row the editor
   *  keeps whole: a reply written in the driver format, or a row the server
   *  cannot read. */
  form: string | null;
  /** The fields the editor's form edits. */
  fields: Record<string, unknown>;
  /** Every other key of the row, written back as it is. */
  kept: Record<string, unknown>;
  /** Each reason the device cannot use the row, as a sentence naming it. */
  problems: string[];
}

export interface OwnProtocolRows {
  commands: OwnProtocolRow[];
  responses: OwnProtocolRow[];
  state_variables: OwnProtocolRow[];
  /** The device's own IR codes (not those only its driver ships). */
  ir_codes: OwnProtocolRow[];
  /** Every reason the device cannot use one of the rows, in order. */
  problems: string[];
}

/** A device that waits for its login to be entered, as the doors that bring a
 *  project in (a backup restored, a library copy opened, an import) name it. */
export interface DeviceNeedingLogin {
  id: string;
  name: string;
}

/** A plugin that waits for a login to be entered in its settings, as the same
 *  doors name it beside the devices (`plugins_need_login`). */
export interface PluginNeedingLogin {
  id: string;
  name: string;
}

/** A macro or a control whose step holds a saved command value (a stream
 *  key, a pairing PIN) this system does not have. A control names its page;
 *  "" is a control shown on every page. */
export interface SavedValueNeeded {
  kind: "macro" | "control";
  id: string;
  name: string;
  page?: string;
}

/** What a restore, an open from the library or an import names as waiting
 *  for somebody to enter a login or a saved value on this system. */
export interface LoginsWaiting {
  needs_login?: DeviceNeedingLogin[];
  plugins_need_login?: PluginNeedingLogin[];
  isc_key_needed?: boolean;
  saved_values_needed?: SavedValueNeeded[];
}

// --- Child Entities ---
//
// Mirrors the runtime shape returned by /api/devices/{id}/children. The
// per-type schema is the effective schema (platform `online` + `label`
// injected) so the IDE can render columns + the expanded state view
// without hardcoding which keys exist.

export interface ChildEntityStateVarDef {
  type: string;
  label?: string;
  values?: EnumOption[];
  min?: number;
  max?: number;
  step?: number;
  // Unit for numeric values (e.g. "dB") — fills a bound control's Unit in
  // the UI Builder's range-match prompt.
  unit?: string;
  // The value is a color, and how it is written; see DriverStateVariable.
  color_form?: DriverParamDef["color_form"];
  cloud_priority?: string;
  // Marks this child state var as a settable control (not a read-only
  // mirror or metadata). A command param that cascades off this child type
  // (`options_from: { source: "child_schema" }`) offers only `control: true`
  // vars when any are flagged, so the picker shows real controls rather than
  // every state key. A child with vars marked `false` and none `true` offers
  // nothing. Optional — when no var on a child carries the flag at all, the
  // cascade offers all non-platform keys.
  control?: boolean;
}

export interface ChildEntityIdFormat {
  // "integer" (numbered children, zero-padded) or "string" (children keyed
  // by a device-native name, e.g. a Q-SYS Code Name).
  type: string;
  min?: number;
  max?: number;
  pad_width?: number;
  max_length?: number;
}

// How a YAML driver declares its roster. One driver covers a family of frames,
// so the count is often a field on the DEVICE rather than a fact about the
// driver — and a type with no children and a `count_from` naming an empty
// field is fixed by setting that field, not by checking the cable.
export interface ChildEntityInstances {
  /** Fixed ids 1..N. */
  count?: number;
  /** An integer config field on this device holding the count. */
  count_from?: string;
  /** A comma-separated config field holding sparse ids. */
  ids_from?: string;
  /** A literal id list. */
  ids?: (string | number)[];
  /** A device-reported state variable the roster follows once it answers,
      beside `count_from` only; that field is the offline fallback. */
  count_from_state?: string;
}

/** The state variable a roster follows once the device reports a count:
 *  `count_from_state` beside `count_from` only, as the platform reads it (by
 *  the key, so a `count_from` whose field is not picked yet still follows). */
export function followedState(
  inst: Pick<ChildEntityInstances, "count_from" | "count_from_state"> | undefined,
): string | undefined {
  return inst?.count_from !== undefined ? inst.count_from_state : undefined;
}

export interface ChildEntityTypeSchema {
  label?: string;
  label_plural?: string;
  id_format: ChildEntityIdFormat;
  instances?: ChildEntityInstances;
  state_variables: Record<string, ChildEntityStateVarDef>;
  summary_fields?: string[];
  label_field?: string;
  // When true, each child of this type carries its own discovered control
  // set (see ChildEntityEntry.schema); the type-level state_variables above
  // hold only the platform-managed online/label.
  dynamic?: boolean;
}

export interface ChildEntityEntry {
  // Integer for numbered children, string for name-keyed children.
  local_id: number | string;
  local_id_padded: string;
  label: string;
  // What to call this child: the project label, else the name the device
  // reports under the type's label_field. Resolved on the server so every
  // picker agrees; "" means neither source has a name and the caller supplies
  // its own wording.
  display_name: string;
  config: Record<string, unknown>;
  registered: boolean;
  state: Record<string, unknown>;
  // Present only for dynamic child types: this child's own state-variable
  // schema (its discovered controls + platform online/label).
  schema?: Record<string, ChildEntityStateVarDef>;
}

export interface ChildEntitiesListResponse {
  device_id: string;
  child_entity_types: Record<string, ChildEntityTypeSchema>;
  children: Record<string, ChildEntityEntry[]>;
}

export interface ChildEntitiesByTypeResponse {
  device_id: string;
  child_type: string;
  schema: ChildEntityTypeSchema;
  children: ChildEntityEntry[];
}

export interface ChildEntityDetailResponse extends ChildEntityEntry {
  device_id: string;
  child_type: string;
}

export interface ChildEntityRefreshResponse {
  status: string;
  device_id: string;
  result: unknown;
}

export interface StateHistoryEntry {
  key: string;
  old_value: unknown;
  new_value: unknown;
  source: string;
  timestamp: number;
}

export interface ScriptReference {
  script_id: string;
  script_name: string;
  key: string;
  usage_type: string; // "read" | "write" | "subscribe"
  line: number;
}

export interface LogEntryResponse {
  timestamp: number;
  level: string;
  source: string;
  category: string;
  message: string;
  device?: string;
}

// --- Project Library types ---

export interface LibraryProject {
  id: string;
  name: string;
  description: string;
  device_count: number;
  page_count: number;
  macro_count: number;
  script_count: number;
  required_drivers: string[];
  created: string;
  modified: string;
  /** Whether a device login saved on this system could go with an export of
   *  this copy (sealed with a passphrase). */
  has_saved_logins?: boolean;
}

export interface LibraryProjectDetail {
  project_id: string;
  project: ProjectConfig;
  scripts: Record<string, string>;
}

// --- Community Driver types ---

/** A catalog confidence level: the driver contract's list, strongest first. */
export type ConfidenceLevel = (typeof CONFIDENCE_LEVELS)[number];

export interface CommunityDriver {
  id: string;
  name: string;
  file: string;
  format: 'avcdriver' | 'python';
  category: string;
  manufacturer: string;
  version: string;
  author: string;
  transport: string;
  verified: boolean;
  simulated?: boolean;
  description: string;
  protocols?: string[];
  ports?: number[];
  min_platform_version?: string;
  /** The hash of each file an install fetches, by its path. */
  files?: Record<string, string>;
  /** The names of the collections that come with it. */
  collections?: string[];
  // Schema v1 fields produced by openavc-drivers/scripts/build_index.py
  source_url?: string;
  tags?: string[];
  help?: { overview: string; setup: string };
  deprecated?: boolean;
  replacement_id?: string;
  compatible_models?: Array<{
    manufacturer: string;
    models: string[];
    confidence: ConfidenceLevel;
    notes?: string;
  }>;
}

export interface InstalledDriver {
  id: string;
  name: string;
  format: string;
  filename: string;
  version: string;
  /** Why this file did not load; null when it loaded or the server has no reason. */
  load_error?: string | null;
  /** What is wrong in a file that loaded anyway (a value of the wrong kind,
   *  a key the driver format does not have): the Driver Builder and the
   *  community catalog would refuse these. Empty when there is nothing. */
  load_notices?: string[];
  /** The hash of the collections file it last had from the driver library;
   *  empty when it has had none. */
  collections_hash?: string;
}

/** -1 / 0 / 1 as `a` is older than, the same as, or newer than `b`, by the
 *  version rule (`versionRule.ts`): a pre-release is older than its release,
 *  and `0.40.0-rc2` and `0.40.0rc2` are one version. A string that is not a
 *  version compares equal (0), so a garbled one never fabricates an update. */
export function compareSemver(a: string, b: string): number {
  return compareVersions(a, b) ?? 0;
}

/** Whether `available` is newer than `installed`, by the version rule.
 *
 *  An installed driver/plugin with no recorded version (an older install or a
 *  hand-placed file) is treated as older than any catalogued release, so the
 *  community version is offered as an update — otherwise it silently sticks on
 *  stale device logic with no way to refresh short of uninstall/reinstall. */
export function hasUpdate(installed: string, available: string): boolean {
  if (!available) return false;
  if (!installed) return true;
  return compareSemver(available, installed) > 0;
}
