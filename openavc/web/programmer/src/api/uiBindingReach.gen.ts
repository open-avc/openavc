// GENERATED FILE - DO NOT EDIT.
// Rendered from the binding-reach tables (openavc/ui/page_review.py).
// Regenerate with:  python -m openavc.ui.review_gen
// A test compares this file against a fresh render, so hand edits fail CI.
//
// `show` accepts the same four slots for every element type, and each render
// function in openavc/web/panel/panel.js reads only some of them. A slot the renderer
// never looks at is silently inert: the element draws, the state key resolves,
// and the thing the author asked for simply never happens. That is how a label
// ended up carrying ONLINE / OFFLINE state text the panel has no code to draw.
//
// `visible_when` is absent on purpose -- it is registered for every element
// from the page tree, so it is honored everywhere and is never worth a warning.

/** Which `show` slots each element type's renderer actually reads. */
export const HONORED_SHOW_SLOTS: Record<string, string[]> =
{
  "button": [
    "label",
    "look"
  ],
  "camera_preset": [
    "label",
    "look"
  ],
  "clock": [
    "value"
  ],
  "color_picker": [
    "brightness",
    "label",
    "value"
  ],
  "custom": [],
  "fader": [
    "label",
    "value"
  ],
  "gauge": [
    "label",
    "value"
  ],
  "group": [
    "label",
    "look"
  ],
  "image": [
    "look"
  ],
  "keypad": [
    "label"
  ],
  "label": [
    "label",
    "look",
    "value"
  ],
  "level_meter": [
    "label",
    "value"
  ],
  "list": [
    "items",
    "label",
    "value"
  ],
  "matrix": [
    "label"
  ],
  "page_nav": [
    "label",
    "look"
  ],
  "plugin": [],
  "select": [
    "label",
    "look",
    "value"
  ],
  "slider": [
    "label",
    "value"
  ],
  "status_led": [
    "label",
    "look"
  ],
  "subpage_container": [
    "look"
  ],
  "text_input": [
    "label",
    "value"
  ],
  "web": [
    "value"
  ]
};

/**
 * Types whose `look` binding renders per-state TEXT.
 *
 * Everything else that reads `look` takes colour from it and no words -- a
 * status LED tints its dot, a select styles its options, an image swaps its
 * picture -- so a `states[].label` on those never appears anywhere.
 */
export const STATE_LABEL_TYPES: string[] = ["button", "camera_preset", "label", "page_nav"];

/**
 * Types whose `look` binding renders a per-state ICON -- a smaller set again.
 *
 * A state's appearance is applied as style, and an icon is content: something
 * has to rebuild the icon+text layout for it to appear, and only the button's
 * evaluator does. A label draws its own `icon` and ignores one named by a state.
 */
export const STATE_ICON_TYPES: string[] = ["button", "camera_preset", "page_nav"];

/**
 * Types whose `look` binding renders a per-state PICTURE (a state's
 * `button_image`): artwork on a button or camera preset, the picture itself on
 * an image. Anywhere else one is stored and never seen.
 */
export const STATE_IMAGE_TYPES: string[] = ["button", "camera_preset", "group", "image", "subpage_container"];

/**
 * Where a look keeps what it draws for each state, in either of its two forms.
 *
 * A `states` map holds one entry per state, under its name. Without one, the
 * look is in its on/off form: two halves, each an entry (`style_active`) with
 * its words beside it (`label_active`), drawn over the entry's own. `carries`
 * is what an entry holds, and the field it is written in. The panel's
 * modules/looks.js reads a look this way; reviewLooks.ts reads this table.
 */
export const LOOK_FORMS = {
  "states": "states",
  "halves": [
    {
      "name": "active",
      "entry": "style_active",
      "words": "label_active"
    },
    {
      "name": "inactive",
      "entry": "style_inactive",
      "words": "label_inactive"
    }
  ],
  "carries": {
    "words": "label",
    "icon": "icon",
    "picture": "button_image"
  }
} as const;

/**
 * Controls that are inert without one particular thing, and what else gives it.
 *
 * Each row is the property holding what the control draws (`prop`), the `show`
 * slots whose reading the panel draws in its place (`slots`), what a look
 * carries that the panel draws in its place (`look`, a key of
 * `LOOK_FORMS.carries`), and what to set the property to (`remedy`). Anything
 * else draws an empty box: no image source, no page to go to, no text, no
 * options.
 */
export const INERT_WITHOUT: Record<
  string,
  { prop: string; slots: string[]; look: keyof typeof LOOK_FORMS.carries | null; remedy: string }
> = {
  "image": {
    "prop": "src",
    "slots": [],
    "look": "picture",
    "remedy": "an asset ref ('assets://logo.png') or a URL"
  },
  "page_nav": {
    "prop": "target_page",
    "slots": [],
    "look": null,
    "remedy": "the page id it should open, or '$back'"
  },
  "label": {
    "prop": "text",
    "slots": [
      "value",
      "label"
    ],
    "look": "words",
    "remedy": "the string to draw, or a show.value binding"
  },
  "select": {
    "prop": "options",
    "slots": [],
    "look": null,
    "remedy": "[{label, value}, ...] for the list of choices"
  },
  "custom": {
    "prop": "custom_file",
    "slots": [],
    "look": null,
    "remedy": "a page in the project's ui/ folder, e.g. 'room_map/index.html'"
  },
  "web": {
    "prop": "url",
    "slots": [
      "value"
    ],
    "look": null,
    "remedy": "the http:// or https:// address of the page to show"
  }
};

/** The slots worth naming in a message, in the order a reader expects them. */
export const REVIEWED_SHOW_SLOTS = ["value", "brightness", "look", "items", "label"] as const;

/**
 * Which element PROPERTIES each type's renderer actually reads.
 *
 * The same problem as the slot table, one level out. Every optional field on
 * UIElement is settable on every type and the loader keeps all of them; each
 * renderer reads a handful. `label` is the sharp case -- nearly every renderer
 * draws it, and the `label` element is the one that does not (it draws `text`).
 */
export const HONORED_PROPERTIES: Record<string, string[]> =
{
  "button": [
    "button_image",
    "display_mode",
    "frameless",
    "icon",
    "icon_color",
    "icon_position",
    "icon_size",
    "image_blend_mode",
    "image_fit",
    "image_opacity",
    "label"
  ],
  "camera_preset": [
    "button_image",
    "display_mode",
    "frameless",
    "icon",
    "icon_color",
    "icon_position",
    "icon_size",
    "image_blend_mode",
    "image_fit",
    "image_opacity",
    "label",
    "preset_number"
  ],
  "clock": [
    "clock_mode",
    "duration_minutes",
    "format",
    "start_key",
    "target_time",
    "timezone"
  ],
  "color_picker": [
    "label",
    "max",
    "min",
    "picker_shape",
    "send_on_release",
    "send_throttle_ms",
    "show_brightness",
    "show_color_area",
    "show_swatches",
    "swatches"
  ],
  "custom": [
    "custom_config",
    "custom_file",
    "grant"
  ],
  "fader": [
    "display_decimals",
    "label",
    "max",
    "min",
    "orientation",
    "output_max",
    "output_min",
    "response",
    "response_db_range",
    "scale_to_full",
    "send_on_release",
    "send_throttle_ms",
    "step",
    "unit"
  ],
  "gauge": [
    "arc_angle",
    "display_decimals",
    "label",
    "max",
    "min",
    "unit",
    "zones"
  ],
  "group": [
    "label",
    "label_position"
  ],
  "image": [
    "label",
    "object_fit",
    "src"
  ],
  "keypad": [
    "auto_send",
    "auto_send_delay_ms",
    "digits",
    "keypad_style",
    "label",
    "mask_display",
    "show_display"
  ],
  "label": [
    "display_decimals",
    "icon",
    "icon_color",
    "icon_position",
    "icon_size",
    "text"
  ],
  "level_meter": [
    "label",
    "max",
    "min",
    "orientation"
  ],
  "list": [
    "item_height",
    "items",
    "label",
    "list_style",
    "options"
  ],
  "matrix": [
    "label",
    "matrix_config",
    "matrix_style"
  ],
  "page_nav": [
    "highlight_current",
    "icon",
    "icon_color",
    "icon_position",
    "icon_size",
    "label",
    "target_page"
  ],
  "plugin": [
    "grant",
    "plugin_config",
    "plugin_id",
    "plugin_type"
  ],
  "select": [
    "label",
    "options"
  ],
  "slider": [
    "display_decimals",
    "label",
    "max",
    "min",
    "orientation",
    "output_max",
    "output_min",
    "response",
    "response_db_range",
    "scale_to_full",
    "send_on_release",
    "send_throttle_ms",
    "step",
    "thumb_size",
    "unit"
  ],
  "status_led": [
    "label"
  ],
  "subpage_container": [
    "default_page",
    "subpage_fit"
  ],
  "text_input": [
    "label",
    "placeholder"
  ],
  "web": [
    "sandbox_permissions",
    "url",
    "web_left",
    "web_page_height",
    "web_page_width",
    "web_scroll_lock",
    "web_top",
    "web_zoom"
  ]
};

/**
 * Fields that belong to every element and are read by something other than a
 * renderer, so no per-type table can vouch for them.
 *
 * `hidden` is here for the master-element case: on a page element it is
 * per-layout, but a master belongs to no layout and the panel reads it off the
 * element, so warning about it would fire on the correct spelling.
 */
export const STRUCTURAL_PROPERTIES: string[] = ["aspect_lock", "automatic", "bindings", "css_class", "hidden", "id", "locked", "pages", "parent", "placement", "placements", "style", "type"];

/**
 * Every key the matrix renderer reads out of `matrix_config`.
 *
 * That property is a bare dict at every layer -- no schema, no validation -- so
 * this table is the only thing that knows the shape. `route_key_pattern` is the
 * one with no default: without it no crosspoint ever lights.
 */
export const MATRIX_CONFIG_KEYS: string[] = ["audio_follow_video", "destinations", "presets", "show_lock", "show_mute", "sources"];

/**
 * The state-key prefixes an unauthenticated panel may write.
 *
 * Which is what a destination's `lock_key` has to be under, because a lock a
 * panel cannot write is a lock nothing can engage. Mirrors
 * PANEL_WRITABLE_PREFIXES in openavc/core/state_store.py.
 */
export const MATRIX_PANEL_WRITABLE_PREFIXES: string[] = ["var.", "plugin."];

/**
 * Navigation targets that are not page ids and never will be.
 *
 * The panel resolves both itself: `$back` dismisses an open overlay or pops the
 * page history, `$dismiss` closes an overlay and nothing else. A validator that
 * does not know them reports the documented spelling as a dangling page, and
 * believing it means hardcoding a page id into a confirm dialog's Cancel
 * button -- which makes the dialog single-use.
 */
export const NAVIGATION_SENTINELS = new Set(["$back", "$dismiss"]);

/**
 * Every action name a `do.<interaction>` binding can carry.
 *
 * The chain in openavc/core/ui_events.py dispatches exactly these; a name outside
 * the set reaches no branch, so the panel sends the interaction and nothing
 * runs at all. Which is why it is generated rather than typed here: a fifth
 * copy of a closed set is how `navigate` outlived `ui.navigate`.
 */
export const DISPATCHED_ACTIONS: string[] = ["device.command", "event.emit", "macro", "script.call", "state.set", "ui.navigate", "ui.subpage", "value_map"];

/**
 * Macro steps that are NOT binding actions.
 *
 * Four names are both, so the two vocabularies read like one and these are the
 * natural wrong guess. Worth naming separately because "that is a macro step,
 * put it in a macro" is a fix and "no such action" is not.
 */
export const MACRO_ONLY_ACTIONS: string[] = ["conditional", "delay", "group.command", "help.clear", "help.request", "wait_until"];

/**
 * Where a control holds actions (openavc/core/ui_events.py `action_slots`).
 *
 * The interactions the server runs a `do` list for, in the order the walk
 * hands their lists out; the fields a press action holds an action in, each
 * with the interaction that runs it; the field a matrix destination's own
 * route is written in; and the field a value_map's entries are.
 */
export const DISPATCHED_INTERACTIONS: string[] = ["press", "release", "hold", "toggle_off", "change", "brightness", "select", "submit", "route", "audio_route", "mute_route", "audio_mute_route"];
export const PRESS_HELD_ACTIONS: Record<string, string> = {"off_action": "toggle_off", "hold_action": "hold"};
export const DESTINATION_ROUTE = "route";
export const VALUE_MAP_ENTRIES = "map";
