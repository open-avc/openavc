<!-- GENERATED FILE - DO NOT EDIT.
     Rendered from openavc/ui/control_minimums.py and openavc/ui/page_review.py.
     Regenerate with:  python -m openavc.ui.guide_gen
     A test compares this file against a fresh render, so hand edits fail CI. -->

# Panel control minimums

An element's box is a percentage of its parent. A percentage can be arbitrarily
small; several controls cannot. A status LED's dot is 20px and does not shrink
with the box: give one 2% of a 1280px page and it has 25.6px, which holds the dot
and not the 29px a captioned LED needs, so the caption is drawn with negative
room. None of that is visible in the percentages, which is what this file is for.

Below is the smallest box each control still draws in. Every pixel number is at
the **1280 x 800 reference screen**, the same frame the write-time review and
the UI Builder both measure against.

## Percent and pixels

    px      = percent / 100 * parent_px
    percent = px / parent_px * 100

The parent is the page -- 1280 x 800 -- unless the element names a `parent`
container, in which case it is **that container's box**, and this is where the
arithmetic usually goes wrong. A container 40% x 30% of the page is 512 x 240 px, so a
status LED inside it needs 3.91% of the container to hold the same 20px dot --
not the 1.56% it would need of the page.

## The element types

`button`, `camera_preset`, `clock`, `color_picker`, `custom`, `fader`, `gauge`, `group`, `image`, `keypad`, `label`, `level_meter`, `list`, `matrix`, `page_nav`, `plugin`, `select`, `slider`, `status_led`, `subpage_container`, `text_input` and `web`

That is the whole set. `type` is a free-form string in the file, so anything else
is accepted by the loader, saved, given a placement -- and then dropped by the
renderer, which has no case for it and draws nothing. There is no error and no
gap on screen where it would have been, so this is worth checking before
inventing a name: there is no `knob`, no `toggle`, no `meter`.

`plugin` is the one that gets missed. It draws an element an installed plugin
defines, and needs `plugin_id` naming the plugin plus `plugin_type` naming the
element that plugin declares -- both of them, or it draws its unconfigured
placeholder. Do not guess either value.

## Controls with a fixed floor

`Of a full page` is the floor as a percentage of a 1280 x 800 parent. Divide by
the container instead when the element sits in one.

| Type | Smallest box | Of a full page | What does not shrink |
|---|---|---|---|
| fader (vertical) | 88 x 175 px | 6.88% x 21.88% | fader-handle 44 x 44, fader-scale 42 wide (font-driven) |
| fader (horizontal) | 96 x 166 px | 7.5% x 20.75% | fader-handle 44 x 44, fader-scale 35 tall (font-driven) |
| level_meter (vertical) | 13 x 97 px | 1.02% x 12.12% | meter-segment 2 tall |
| level_meter (horizontal) | 59 x 13 px | 4.61% x 1.62% | meter-segment 2 wide; a `label` adds 20 of width |
| keypad | 101 x 268 px | 7.89% x 33.5% | keypad-key 36 tall (font-driven) |
| color_picker | 224 x 322 px | 17.5% x 40.25% | color area 160 x 160, swatch 44 x 44 |
| select | 44 x 86 px | 3.44% x 10.75% | native control 47.6 tall (font-driven) |
| text_input | 44 x 86 px | 3.44% x 10.75% | native control 47.6 tall (font-driven) |

## A status LED's floor changes when it draws a caption

The dot is the same either way. A caption adds the gap plus a sliver of text, so
the box has to widen before any of the caption is legible -- how much more than
that is content, not a floor. Only `label` draws it, or a live name in
`show.label`: a status LED reads no `show.value`, so binding one neither puts
text on screen nor widens this floor.

| status_led | Smallest box | Of a full page |
|---|---|---|
| no caption | 20 x 20 px | 1.56% x 2.5% |
| caption | 29 x 20 px | 2.27% x 2.5% |

## Controls whose floor depends on a size you set

These have no single floor, because the part that does not shrink is one you can
set. The floor is a formula; the numbers in the last column are what the default
produces. Work the formula out with your own value if you set one.

**The size you write is in `rem`, not pixels** -- px / 14, like every other
measurement on an element. The Default column gives both forms: copy the **rem**
number. Writing the pixel number instead means that many rem, which is 14
times too big and produces a floor larger than the page. The formulas are in
pixels because that is what the control is measured in, so multiply your
authored value by 14 before working one out.

| Type | Floor | Authored by | Default | Of a full page at the default |
|---|---|---|---|---|
| slider (horizontal) | 24 + thumb_size wide, 54 + thumb_size tall | `thumb_size` on the element or the theme | thumb_size `3.14` rem (renders 44px), so 68 x 98 px | 5.31% x 12.25% |
| slider (vertical) | thumb_size wide, 54 + thumb_size tall | `thumb_size` on the element or the theme | thumb_size `3.14` rem (renders 44px), so 44 x 98 px | 3.44% x 12.25% |
| list | 28 wide, 50 + item_height tall | `item_height` on the element | item_height `3.14` rem (renders 44px), so 28 x 94 px | 2.19% x 11.75% |

## The matrix, whose floor is a function of the grid you asked for

A matrix has no single floor. A crosspoint grid is one column per `sources` entry
by one row per `destinations` entry, of a cell that does not shrink below the
finger rule, so its floor is a line rather than a point -- and the three
`matrix_style` values are not the same line. A list matrix is one dropdown per
destination, so its width does not move with the source count at all. A tiles
matrix is one card per destination and no sources on the wall at all, laid out to
match the shape of the screen: `root = floor(sqrt(destinations))`, then
`ceil(destinations / root)` across by `root` down on a **landscape** arrangement,
and the transpose of that -- `root` across by `ceil(destinations / root)` down --
on a **portrait** one. Eight destinations are four across and two down landscape,
two across and four down portrait.

| Type and `matrix_style` | Floor |
|---|---|
| matrix (crosspoint) | 95 + sources x (cell + 1) wide, 84 + destinations x (cell + 1) tall |
| matrix (list) | 148 wide, 9 + destinations x 50.25 tall |
| matrix (tiles) | 10 + columns x 126 wide, 10 + rows x 97 tall |

`cell` is 44px unless `style.cell_size` authors another size, in which case the
slope moves with it. **That value is in rem** -- px / 14, like every other style
measurement -- and the formulas are in pixels, so multiply before using one.

Then add, for each of these the matrix actually has:

| Part | Adds |
|---|---|
| a `label` | 40px, on the height |
| `presets` | 50px, on the height |
| the lock column (`show_lock`, off unless asked for) | 45px in `crosspoint`, 49px in `list`, on the width |
| the mute column (`show_mute` plus a `do.mute_route` binding) | 45px in `crosspoint`, 37px in `list`, on the width |

Worked, for a matrix with a label:

| Grid | crosspoint | list | tiles |
|---|---|---|---|
| 4x4 | 275 x 304 px | 148 x 250 px | 262 x 244 px |
| 8x8 | 455 x 484 px | 148 x 451 px | 514 x 244 px |
| 16x16 | 815 x 844 px | 148 x 853 px | 514 x 438 px |

The tiles column ignores the source count in those rows, because a tile wall has
no source axis: `4x4`, `8x8` and `16x16` are four, eight and sixteen destinations.

Those are the floors on a **landscape** arrangement. `tiles` is the one style
whose floor turns with the screen, because its grid does; `crosspoint` and `list`
put one list on each axis and are the same rectangle either way round. On a
**portrait** arrangement a tile wall wants:

| Grid | tiles, portrait |
|---|---|
| 4x4 | 262 x 244 px |
| 8x8 | 262 x 438 px |
| 16x16 | 514 x 438 px |

Which is the same area stood on its end, and it is a different rectangle from the
landscape one -- a box that clears the floor above can be under this one. The
arrangement you are placing into decides which applies. Everything else on this
page is measured against a 1280 x 800 screen; a portrait arrangement is
that screen turned, 800 x 1280, so a percentage of the width buys
fewer pixels and a percentage of the height buys more.

What this holds is every crosspoint (or every tile), drawn at the finger rule and
visible without scrolling, plus enough room to read the destination names and the
column numbers.

What it does **not** hold is the *whole* of a name. The destination column keeps a
declared 80px and grows to the longest name when there is room; past that the name
ellipsises. The source legend is the same bargain turned sideways: one row tall
whatever the sources are called, scrolling if there are more than fit. A tile's two
names ellipsise inside it. A floor that held any name anyone typed would be a floor
whose value is whatever they typed, and nothing in this file sizes text.

**matrix (crosspoint)** -- A function of the counts, which is the whole point of it: 95 + sources x (cell + 1) wide, 84 + destinations x (cell + 1) tall, plus the lock and mute columns and the element's own label row. The cell is 44 -- the touch floor it will not go below, whatever room it is given -- unless style.cell_size authors another size, in which case the slope moves with it and stays exact. Everything that is TEXT is declared rather than measured from the text: the name column keeps 80px and ellipsises past it, the source legend is one strip that scrolls sideways rather than a block that wraps, and so is the preset bar. Otherwise every one of them would put somebody's typing in this number.

**matrix (list)** -- A list matrix is one dropdown per destination, so its width does not move with the input count at all -- sixteen sources are sixteen options, not sixteen columns. Recording the crosspoint floor for both styles is what the old constant did, and it told a 16-input list it needed 792px when it needs 180. The lock and mute buttons differ in width here because they are glyphs rather than grid tracks, and an unlock glyph is wider than an M.

**matrix (tiles)** -- ONE list across both axes: a tile per destination, and the sources are not on the wall at all -- they are the chooser a tile opens, which is drawn over the panel and so has no floor here. The shape is a function of the count (tile_grid_shape), not of the box, because a floor is a rectangle and a wall that reflowed to any width would have no smallest one. What the tile holds is its destination's name, the name of what is routed to it in large type, and room for a finger; what it does not hold is the WHOLE of either name, for the same reason nothing else here sizes text.


## Per-type notes

Where a floor is not what the shape of the control suggests.

- **list** -- Row height does not change how wide a list has to be.
- **keypad** -- 101 wide, which is what Windows needs; macOS and the ubuntu CI runner need 100. The columns are the C key's glyph, a digit's, and the enter key's arrow, an icon of fixed em size. The arrow used to be a font's return symbol, which few fonts carry, so each machine drew a different stand-in at a different width and this floor ran from 98 to 110. 268 tall on every machine measured: the label and the display are a line each, and a line is the panel's 1.2 whatever the font.
- **color_picker** -- A wide box draws its swatches beside the color area, so it needs less height and more width.

## Types with no floor at all

`button`, `camera_preset`, `clock`, `custom`, `gauge`, `group`, `image`, `label`, `page_nav`, `plugin`, `subpage_container` and `web`

These have **no fixed internals**: nothing inside them keeps a size when the box
shrinks. What limits them is their content -- a caption, an icon, an image,
whatever a plugin draws -- which depends on the string and on the theme's font,
is unbounded, and is therefore not a minimum box. There is no number to check
for these types, and inventing one would reject layouts that draw correctly.

That is not permission to make them tiny. It means the check is your judgement,
plus the finger rule below where the type is one you touch.

## Some numbers above are the theme's, not a declared size

- **fader-scale 42 wide** -- fader (vertical)
- **fader-scale 35 tall** -- fader (horizontal)
- **matrix-list-row 44.25 tall** -- matrix (list)
- **matrix-tile 120 x 91** -- matrix (tiles)
- **keypad-key 36 tall** -- keypad
- **native control 47.6 tall** -- select, text_input

None of these has a declared floor anywhere. They fall out of the panel's text
default plus padding, so the value recorded above is what that default produces
in the default theme's font, and an element's own `font_size` moves it: every
text inside a control is a proportion of the control's text size, so a keypad
given bigger type gets taller keys. They are in the tables anyway: a keypad
crushed under its own keys is a worse outcome than a floor that can move.

## The finger rule

A control a finger has to hit needs 9 mm of it. At the reference screen's
149 ppi that is **53px**, or 4.12% of the page's width and 6.6% of its height.

Applies to: `button`, `camera_preset`, `color_picker`, `fader`, `keypad`, `list`, `page_nav`, `select`, `slider` and `text_input`

A fader and a slider are on that list because dragging is touch -- you grab the
handle with the same thumb. In practice neither reaches this check without
already having failed its own floor above.

## What each type's `show` bindings actually render

`show` accepts the same slots for every element type, and each type's renderer
reads only some of them. A slot the renderer never looks at is **silently
inert**: the element draws, the state key resolves, nothing errors, and the thing
you asked for never happens. Check this table before binding.

| Type | Renders |
|---|---|
| button | `show.look`, `show.label` |
| camera_preset | `show.look`, `show.label` |
| clock | `show.value` |
| color_picker | `show.value`, `show.brightness`, `show.label` |
| custom | nothing |
| fader | `show.value`, `show.label` |
| gauge | `show.value`, `show.label` |
| group | `show.look`, `show.label` |
| image | `show.look` |
| keypad | `show.label` |
| label | `show.value`, `show.look`, `show.label` |
| level_meter | `show.value`, `show.label` |
| list | `show.value`, `show.items`, `show.label` |
| matrix | `show.label` |
| page_nav | `show.look`, `show.label` |
| plugin | nothing |
| select | `show.value`, `show.look`, `show.label` |
| slider | `show.value`, `show.label` |
| status_led | `show.look`, `show.label` |
| subpage_container | `show.look` |
| text_input | `show.value`, `show.label` |
| web | `show.value` |

`show.visible_when` is absent from the table because it is honored for every
element type, from the page tree rather than from the renderer.

`show.look` carries per-state **colour** wherever it is read. Per-state **text**
(`states[].label`, or in the binary form `label_active` and `label_inactive`,
which win over a `label` inside `style_active` and `style_inactive`) is drawn by
`button`, `camera_preset`, `label` and `page_nav` and by nothing else: on any other type, words written in
either form never appear on screen. A label that should read ONLINE / OFFLINE
needs its text in `show.value`.

Per-state **icon** (`states[].icon`, or `style_active.icon` in the binary form)
is narrower still: `button`, `camera_preset` and `page_nav` and nothing else. A state's appearance is
applied as style, and an icon is content -- it appears only where the evaluator
goes on to rebuild the icon+text layout. A `label` draws its own top-level
`icon`; it just cannot change it per state.

Per-state **picture** (`states[].button_image`, or `style_active.button_image`
in the binary form) is drawn by `button`, `camera_preset`, `group`, `image` and `subpage_container`. On an `image` it replaces
the element's own `src` while that state matches; a state that names no
picture, and a device that cannot be reached, show `src`. On a `group` it is
the frame's background picture, sized and faded by the group's own
`style.background_size`, `background_position` and `background_opacity`. A
picture is always
an asset ref written into the look itself (`"assets://holiday.png"`), never read
out of a variable, so to change an image with the season, have the script set a
variable to `christmas` and give the image a `christmas` state with its picture.

A `page_nav` with `highlight_current: true` lights up while its page is on that
panel's screen: its `target_page`, or the overlay or sidebar it opens while that
is open. Lit is the accent fill a lit toggle button wears, drawn over its
`show.look` colours; its words and icon still come from the look. Each panel
works it out from the page it is showing, never from state, so a tab bar needs
no variable and no macro: a row of `page_nav` master elements, each with
`highlight_current: true`. A `$back` or `$dismiss` nav never lights.

### `show.label`: the device's own name for something

`show.label` is a **live name**: `{"source": "state", "key":
"device.switch1.input.3.name"}` makes a control say what the device calls input
3, and follow it when somebody renames it there. Use it on a source button, a
zone's fader, a heading: anywhere the words are the name of something the
device names. Any state key works, a `var.` one included.

Write the control's own `label` too (`text` on a `label` element). It shows
while there is no name: before the device first connects, and while the device
holds only its factory name, the type and the number ("Input 003"). When the
device goes offline the last name stays. A name typed for the child entity in
the project comes before the device's own.

A state's own words still win: an `on_label`, or a `label` in `show.look`. So
does a `ui.<id>.label` a script or macro sets. A `label` element with a
`show.value` draws the value, so a live name there never appears.

One choice of a `select`, or one typed row of a `list`, has its own in
`label_key`, beside its label: `{"label": "Input 3", "value": "3", "label_key":
"device.switch1.input.3.name"}`.

## What a `do` action can be called

`do.<interaction>` holds an action list, and the runtime dispatches exactly
these. Anything else reaches no branch at all: the panel sends the interaction,
the runtime walks the list, and **nothing happens** -- which from the room is
indistinguishable from a dead device.

- `device.command`
- `event.emit`
- `macro`
- `script.call`
- `state.set`
- `ui.navigate`
- `ui.subpage`
- `value_map`

`device.command`, `event.emit`, `macro`, `state.set`, `ui.navigate` and `ui.subpage` name a macro step as well, so the two vocabularies read like one.
These steps are **not** binding actions, and are silent when written here:
`conditional`, `delay`, `group.command`, `help.clear`, `help.request` and `wait_until`.
To reach one of those, put it in a macro and call that macro with
`{"action": "macro", "macro": "<id>"}`.

The same list applies wherever an action can be nested: a toggle's `off_action`,
a `tap_hold`'s `hold_action`, each entry of a `value_map`'s `map`, and a matrix
destination's own `route` override. A `value_map` entry is one action, never a
list: an entry written as a list runs nothing, so to run several, put them in a
macro and map the option to that macro.

Two of them carry values the control chooses, and both resolve `$` references
the same way a `device.command`'s `params` do:

- `script.call` calls a Python function a script defines and passes `params` as
  its keyword arguments -- `{"action": "script.call", "function": "select_source",
  "params": {"source": "laptop", "level": "$value"}}`. The names must match the
  function's own parameters. A decorated `@on_event` handler is not callable
  this way: it is called by the bus with an `Event`, and naming one here fails.
  Add `"script": "<script id>"` when two scripts define the same name.
- `event.emit` fires a named event with an optional `payload` --
  `{"action": "event.emit", "event": "custom.select_source", "payload":
  {"source": "laptop"}}`. Use it to reach a trigger, a plugin, or an
  `@on_event` handler.

## What each type reads off the element

Every property below is settable on every element type -- the file format
declares them flat and optional, and the loader keeps whatever it is given. Each
renderer then reads a handful. A property this table does not list for a type is
stored, round-trips through a read perfectly, and **does nothing**: no error, no
log, nothing on screen.

Two of these are worth knowing before you author anything.

**`label` is drawn by nearly every type, and not by `label`.** A `label` element
draws its `text`. Setting `label` on one is the commonest way to get a blank
element, and it looks correct in every read-back.

**`show.value` overrides `text`** when both are set, so a label that reflects
state does not need a static string as well. A live name (`show.label`) does
need one: it is what shows until there is a name.

Icons are shared: `icon`, `icon_position`, `icon_size` and `icon_color` are read
for the types listed below, and each one is taken from `style` first and the
element second.

| Type | Reads |
|---|---|
| button | `button_image`, `display_mode`, `frameless`, `image_blend_mode`, `image_fit`, `image_opacity`, `label` (+ the shared icon set) |
| camera_preset | `button_image`, `display_mode`, `frameless`, `image_blend_mode`, `image_fit`, `image_opacity`, `label`, `preset_number` (+ the shared icon set) |
| clock | `clock_mode`, `duration_minutes`, `format`, `start_key`, `target_time`, `timezone` |
| color_picker | `label`, `max`, `min`, `picker_shape`, `send_on_release`, `send_throttle_ms`, `show_brightness`, `show_color_area`, `show_swatches`, `swatches` |
| custom | `custom_config`, `custom_file`, `grant` |
| fader | `display_decimals`, `label`, `max`, `min`, `orientation`, `output_max`, `output_min`, `response`, `response_db_range`, `scale_to_full`, `send_on_release`, `send_throttle_ms`, `step`, `unit` |
| gauge | `arc_angle`, `display_decimals`, `label`, `max`, `min`, `unit`, `zones` |
| group | `label`, `label_position` |
| image | `label`, `object_fit`, `src` |
| keypad | `auto_send`, `auto_send_delay_ms`, `digits`, `keypad_style`, `label`, `mask_display`, `show_display` |
| label | `display_decimals`, `text` (+ the shared icon set) |
| level_meter | `label`, `max`, `min`, `orientation` |
| list | `item_height`, `items`, `label`, `list_style`, `options` |
| matrix | `label`, `matrix_config`, `matrix_style` |
| page_nav | `highlight_current`, `label`, `target_page` (+ the shared icon set) |
| plugin | `grant`, `plugin_config`, `plugin_id`, `plugin_type` |
| select | `label`, `options` |
| slider | `display_decimals`, `label`, `max`, `min`, `orientation`, `output_max`, `output_min`, `response`, `response_db_range`, `scale_to_full`, `send_on_release`, `send_throttle_ms`, `step`, `thumb_size`, `unit` |
| status_led | `label` |
| subpage_container | `default_page`, `subpage_fit` |
| text_input | `label`, `placeholder` |
| web | `sandbox_permissions`, `url`, `web_left`, `web_page_height`, `web_page_width`, `web_scroll_lock`, `web_top`, `web_zoom` |

Fields common to every element are not in the table because no renderer owns
them: `aspect_lock`, `automatic`, `bindings`, `css_class`, `hidden`, `id`, `locked`, `pages`, `parent`, `placement`, `placements`, `style` and `type`.

`hidden` is the one to read twice. On a page element it is **per-layout**
(`layouts[].hidden`), and setting it on the element does nothing. A master
element belongs to no layout, so there it is an element property and works.

These types draw an empty box when one particular thing is missing, and a write
warns about each: a `custom` needs `custom_file`; an `image` needs `src` or a picture (`button_image`) in its `show.look`; a `label` needs `text`, a `show.value` binding, a `show.label` binding, or words in its `show.look`; a `page_nav` needs `target_page`; a `select` needs `options`; a `web` needs `url` or a `show.value` binding.

## When a keypad sends

A keypad collects key presses and sends them as one `submit`, with the entry in
`$value`. `digits` (default 4) is the most it takes.

- The Enter key sends what has been typed.
- With `auto_send` on (the UI Builder's **Send without Enter**), it also sends
  as soon as `digits` keys are pressed, **and** `auto_send_delay_ms` (default
  1500; **Send Delay**) after the last key press when fewer are.

So a fixed-length PIN wants `digits` set to its length and the delay left at the
default. A shorter delay can send a code before it is finished. The review
answers: *pin (keypad) sends what has been typed 200 ms after the last key press, shorter than the 1500 ms default, so a code can be sent before it is finished. Set Send Delay to 1500 ms or more; an entry of 4 digits is sent as soon as the last one is pressed.*

`keypad_style: "phone"` (the **Phone** style; `"numeric"` is **Numeric**) swaps
Clear and Enter for `*` and `#`, so a phone pad
has no Enter key: `auto_send` is the only way it sends, and the pause is the
only way it sends a code shorter than `digits`. The review answers:
*dial (keypad) uses the Phone style, which has no Enter key, and Send without Enter is off, so nothing typed on it is ever sent. Turn on Send without Enter, or choose the Numeric style.*

For a PIN, `mask_display: true` shows a dot for each digit typed; `$value` is
still the digits. It needs the display, which `show_display` leaves on.

To lock the whole panel rather than one page, offer the panel lock instead of a
keypad: a PIN a person sets in the UI Builder's Panel Settings (Lock Code (PIN),
stored as `ui.settings.lock_code`, which no tool writes) puts a lock screen over
the panel when it opens, and again after its idle timeout when one is set.

## The matrix, which is configured entirely inside `matrix_config`

A matrix is the one control whose settings do not live on the element. They live
in `matrix_config`, which is a free-form object at every layer -- no schema, no
defaults published anywhere else -- so an invented key is stored and ignored in
exactly the same way a correct one is stored and used.

**A matrix is two lists**: the `sources` you can pick from, and the
`destinations` you can send them to. Everything else is a way of drawing them.

| Key | What it does |
|---|---|
| `sources` | What can be routed. A list of entries, or a generator standing for one. **No default** -- a matrix that omits it draws nothing to route from. |
| `destinations` | What can be routed to. Same two forms, same absence of a default. |
| `audio_follow_video` | Send the audio route alongside the video one. Needs a `do.audio_route` binding. |
| `show_lock` | Per-destination lock buttons. **Defaults off.** Give each destination a `lock_key` under `var.` and the lock is a variable every panel reads; without one it is this panel's own memory and is forgotten when the page redraws. |
| `show_mute` | Per-destination mute buttons. Drawn only when there is also a `do.mute_route` binding. |
| `presets` | `[{name, macro}]`. A preset bar above the grid; each button runs its macro. |

An entry on either axis carries a `value` -- whatever the device reports and
accepts, which need not be a number -- and a `label`. A **destination** also
carries its own `route_key`, and this is the field worth a paragraph, because
getting it wrong produces a control that looks finished:

    "destinations": [
      {"value": 1, "label": "Main LCD", "route_key": "device.mx.output.1.input"},
      {"value": 2, "label": "Confidence", "route_key": "device.mx.output.2.input"}
    ]

The panel reads each destination's own key to decide which crosspoint in that row
is lit. A destination without one still routes -- the command carries
`$input`/`$output` from the touch, not from config -- and **never changes colour**
for the life of the panel.

Because the key is per destination rather than one pattern for all of them, one
matrix can span several devices, skip the ports nobody patched, use string ids,
and cover one **routing plane** of a device that has several (the plane is part
of the key, so a decoder routing video and USB independently is two elements).
Optional per entry: `label_key` for a live name from state, `audio_route_key` on
a destination for the audio route (whose source is then named beside the video
one wherever the two differ), `lock_key` on a destination for the variable
backing its lock, and `route` on a destination for an action list that overrides
`do.route` for that row alone.

**An entry that names a `label_key` should carry no `label`.** The panel reads
`label` first -- it is the name a person chose for this row, and it outranks
whatever the rack calls the port -- then the live key, then the row's position
("Out 3"). So a `label` written alongside a `label_key` is the last name that row
will ever have: rename the endpoint on the device and no panel follows. Set
`label` only where the caption is a decision ("Lobby TV" over a decoder the device
calls `DEC-04`); leave it out and the device keeps the name current.

A **source** may also carry a `report_value`. `value` is what gets SENT and
`report_value` is what gets MATCHED, and they are the same thing on almost every
device, which is why one value is normally enough. Where they differ they must be
said separately or the source can never light: a mixer input selected by sending
`"0"` may report back `"Mic"`, and `"0"` on its own is what every renderer reads
as "nothing is routed".

A destination whose reported source matches no entry does not draw as an unrouted
one. It says what the device reported, because "routed to something not on this
list" and "routed to nothing" are different facts about the room -- the first
usually means a port was left out of the list or patched at the rack since.

Writing every entry out is tedious for a frame whose ports run 1..N, so an axis
may instead be a **generator**: `from` holds a `count` (or explicit `values`),
plus `labels`, `label_key`, `route_key`, `audio_route_key` and `lock_key` as
patterns where `*` becomes the entry's value. `exclude` drops entries and `overrides` edits them
by value.

    "destinations": {
      "from": {"count": 8, "route_key": "device.mx.output.*.input"},
      "exclude": [7, 8],
      "overrides": {"1": {"label": "Main LCD"}}
    }

In `crosspoint` style the columns are **numbered** and the source names are read
out in a legend under the grid, so a long source name costs nothing; a
destination name is a row caption and ellipsises to fit its column. In `tiles`
style there is one card per destination naming what is routed to it in large
type, and the sources are not on the wall at all -- a tap opens them as a chooser
over the panel, so a tile wall's floor does not move with the source count.

Routing itself is a `do` binding, not config: `do.route` with `$input` and
`$output` (which carry the source's and destination's own `value`), plus
`do.audio_route`, `do.mute_route` and `do.audio_mute_route` (`$output`, `$mute`)
if the device supports them.

## How a bound value is compared

One rule, the one macro and trigger conditions use, for everything on the panel:

- **Words compare apart from case**: `"On"` matches a device reporting `"ON"`.
- **A boolean compares with the words and numbers that mean it**: `true` matches
  `"true"`, `"on"`, `"yes"`, `"enabled"` and any number but 0; `false` matches
  `"false"`, `"off"`, `"no"`, `"disabled"` and 0, in any case.
- **A number compares by value with a number written as text**: `5` matches
  `"5"`, `"5.0"` and `" 5 "`. Two values both written as text compare as words,
  so `"5"` is not `"5.0"`.
- **A value that has not arrived matches nothing**. In a `visible_when` it is
  unequal to every value, so `ne` holds and `eq` does not: a control shown while
  `power` is `ne` `"on"` shows before the projector reports. A condition whose
  `value` is null never holds; use `falsy` for an unset value.

| Where | Rule |
|---|---|
| A button's `toggle_value` against `toggle_key` | the rule |
| `show.value` with a `condition.equals` | the rule |
| `show.look` with `condition.equals` (two-state) | the rule |
| `show.look` `states` keys, `show.look.map` keys (a status LED's colours), a `select` option's `value`, a `list` row's `value` | the key the value picks: the exact one, then one apart from case, then one it equals as a boolean or number |
| `show.visible_when` | the rule; every operator spelling a macro condition takes |

So a look with states `on` and `off` follows a device reporting `ON` or `true`,
and an LED mapped `{"on": "#4CAF50"}` takes the green for `"ON"` or `true` too.
Write every map key and condition value in the device's own casing
and spelling anyway, and prefer lowercase `"true"` / `"false"` for booleans:
that matches on every OpenAVC version, including ones older than this rule.

## A status LED lights on its value, not on the colour it matched

Matching a map key is what picks the colour. Whether the dot is drawn LIT is a
separate question, answered by the value itself, and these count as off however
they were coloured:

    null   undefined   false   0   ""   "off"   "false"   "0"   "no"

(the strings case-insensitively). So an LED whose healthy state is boolean
`false` -- a `fault` flag, a `muted` flag, a `thermal` flag -- takes the green
you mapped and is still drawn unlit, for the life of the panel. On screen that
is a dark indicator beside a caption saying everything is fine, which reads as a
dead panel rather than a healthy one.

Bind the sense that is TRUE when the thing is working. Where only the negative
exists as a variable, keep both and set them together, rather than mapping a
colour onto a value that can never light.

## A toggle button already shows whether it is on

`mode: "toggle"` is a display rule as well as a dispatch one. While `toggle_key`
matches `toggle_value` the panel lights the button in the accent colour, picks a
text colour that reads on it, and honours `on_label` / `off_label` where they are
set. So a mute or power toggle needs no second binding to indicate.

A `show.look` on the same button **replaces** all of that -- its states own the
colour and the words, and the toggle's own look stands aside. Add one only when
the specific colours matter (a red MUTED, an amber warming-up); adding one that
just repeats the toggle's own key is work the panel was already doing.

## A page that draws its own markup

A page can carry `render_mode: "custom"` and a `custom_file` naming a page in the
project's `ui/` folder. The panel hands that page the whole screen in one
sandboxed frame and **draws none of the page's own elements**, so a page that
looks empty in the file may be the busiest screen in the project. Master
elements still draw over the frame, so a nav bar that appears on every page is
on this one too.

Two things follow for a write:

- **Adding controls to such a page does nothing visible.** They are saved, they
  are positioned, and they are not drawn. The review answers: *lobby shows room_map/index.html, so the 2 controls on it are not drawn. Move them to another page, or set the page back to controls to show them again.*
- **A page set to custom that names no file still draws its controls**, which is
  the one case where adding one is not wasted. The review answers: *lobby is set to show a page you wrote but names no file, so it still draws its controls. Choose a file in the project's ui/ folder, or set the page back to controls.*

`render_mode`, `custom_file`, `custom_config` and `grant` are yours to set, on a
page you add and on one that already exists. What you cannot do is put the file
there: the `ui/` folder is written by the person building the panel, so point a
page only at a file that is already in it. Naming one that is not there draws an
empty screen, and the review says so.

Leave `render_mode` alone unless you are asked to change it. A page switched to
custom stops drawing every control on it, which is rarely what somebody asking
for a change to one control meant.

## A page shown inside another page

A page with `page_type: "subpage"` is a sub-page. A panel is never *on* one: it
is drawn inside a `subpage_container` element on another page, in that
element's box, and an action switches which sub-page the box shows. That is how
one part of a page changes (a source's own controls, a row of tabs) while the
rest of the page stays as it is.

- **The container** is an element: `{"type": "subpage_container",
  "default_page": "<sub-page id>"}`. `default_page` is what a panel opens it
  on; without one the box is empty until it is switched. `subpage_fit` is
  `fill` or `contain`: `fill` gives the sub-page the container's whole box, `contain`
  keeps the sub-page the shape of the screen inside it.
- **The switch** is `{"action": "ui.subpage", "container": "<container id>",
  "page": "<sub-page id>"}`, on a control or as a macro step. Every panel
  showing that container switches, and keeps what it was switched to when the
  page is drawn again.
- **A sub-page's elements are placed as any page's are**, in its own layouts.
  Their percentages are of the box the sub-page is drawn in, not of the screen.
- **Master elements are not drawn in a container.** They belong to the page the
  container is on.
- **A sub-page is not shown inside itself.** A container on a sub-page that
  names that sub-page, or one it is shown under, stays empty.

No page move lands on a sub-page: not `ui.navigate`, not a `page_nav`'s
`target_page`, not the home or idle page. The review answers: *tab_camera (button) do.press[0] navigates to page 'camera_controls', which is a sub-page. A sub-page is shown in a Sub-page Container, by a Show Sub-page action.* And a
switch names a Sub-page Container and a sub-page, nothing else. The review
answers: *tab_camera (button) do.press[0] shows page 'main', which is not a sub-page. The sub-pages are: camera_controls.*

## A color a person picks

A `color_picker` picks a color. Most set a light, and how bright it is: an LED
strip, a pixel controller, an RGB fixture. It needs two bindings, as a slider
does. `do.change` sends the color to the device, and `show.value` reads the color
the device reports, so the picker shows the light's real color.

- **Anything else that takes a color** is connected the same way: the text a
  display shows, the light on a microphone, a macro, a script. For a color the
  project keeps, `show.value` on a variable with `write_back` true is all it
  needs, and every panel shows the same one. To color a control on the panel,
  write `$value` to `ui.<element id>.bg_color` or `text_color` with `state.set`.
- **The light's dimmer** is the picker's brightness bar, never a slider beside
  it. When the device has a command that sets its brightness, set
  `show_brightness` to true, put that command in `do.brightness` with the level
  as `$value`, read the level in `show.brightness`, and give the picker the
  command's `min` and `max` (0 and 100 left out). With neither binding, the bar
  makes the color itself darker, for a light with no dimmer.
- **The action** reads the color as `$value`, a code like `#FF8000`. For a
  command that takes it another way, the same color is also `$hex`
  (`FF8000`), `$red`, `$green` and `$blue` (0 to 255), `$red_fraction`,
  `$green_fraction` and `$blue_fraction` (0 to 1), `$rgb` (`255,128,0`), and
  `$cie_x` and `$cie_y` (its place on the CIE chart). Read the command's
  parameters and choose the form they take. A device with a separate level for
  each color takes three actions, one for each. In a macro the picker runs, they
  are `$trigger.value`, `$trigger.red` and so on.
- **What it draws** is `show_color_area` and `show_swatches`, on unless false,
  and `show_brightness`, off unless true. `picker_shape` is `wheel` or `rectangle`.
- **`swatches`** is a list of up to 16 color codes, each one tap. Left out,
  it draws 8 usual ones. For a brand or an event, write its colors.
- **Its size follows its parts and its shape.** At least 224 x 322 px, or 387 x 258 px in a
  box 1.5 times wider than it is tall, where the swatches sit beside the color
  area; 231 x 154 px with swatches alone.

## A page from another address, shown in a box

A `web` element shows a web page from another address in its box: a device's
own page, a dashboard, a camera's viewer. The page is boxed off from the panel.
It reads nothing in the room and nothing it does reaches a device.

- **`url`** is the page: an `http://` or `https://` address. A `show.value`
  binding shows the address a state key holds while it holds one, and
  `ui.<element id>.url`, set by a macro or a script, shows another over both
  until it is cleared.
- **This system's own address is never shown** (the Programmer, the panel,
  anything else it serves), and neither is an address that is not `http` or
  `https`. The element says why in its box instead of drawing the page.
- **`sandbox_permissions`** lists what the page may do beyond running scripts,
  which it always may:
  `allow-forms`, `allow-modals`, `allow-popups` and `allow-same-origin`.
  Leave it out unless you are asked. A page that has to stay signed in needs
  `allow-same-origin`.
- **Which part of the page shows** is five numbers, each optional. The page is
  drawn `web_page_width` pixels wide (200 to 8000) and scaled so that width fills
  the box; `web_zoom` (100 to 1000, in percent) enlarges it from there; `web_left`
  and `web_top` (0 to 20000, in the page's own pixels) are how far across
  and down the page the box starts. `web_left` goes no further than the page's
  width less the width shown, which is `web_page_width` divided by the zoom
  as a factor. `web_page_height` (200 to 20000) is how tall the window the page
  is drawn in is; left out, the window ends at the bottom of the box, where a
  page that fits itself to its window puts its footer. `web_scroll_lock: true`
  stops the page being scrolled. This is a fixed rectangle of the page, not a
  named part of it, and you cannot see the page: set these only to numbers you
  are given.
- **Whether a page can be shown at all is its own site's decision.** Many sites
  refuse to be drawn inside another page, and the box then stays blank or shows
  the browser's refusal. Nothing in the project changes that.

## The elements that are on every page and are not in the page

Master elements live in `ui.master_elements`, not in `page.elements`, and each
one draws on every regular page its `pages` field names (`"*"` means all of
them). None draws inside an overlay, a sidebar or a sub-page, which draw their
own controls alone: the page an overlay opens over keeps its masters. A
page's own controls are drawn **after** them and therefore **on top of them**, so
a control laid over a master hides it and takes the finger that was meant for it.

That is worth more care than an ordinary collision. A master is usually the
navigation -- on a page that draws its own markup it is the only way off the page
-- and nothing on the page itself says it is there, so the page looks fine in
isolation.

Reading a page before writing to it will not show you them. Read the master
elements too, and keep controls out of their boxes. A master's box is a
percentage of the **viewport**, keyed by orientation, not of anything on the
page. The review answers: *video (image) is drawn over the master element nav_bar (button), which draws on every page and sits behind a page's own controls. Move video off it, or stop nav_bar drawing on lobby. video covers 152x63px of nav_bar, 75% of it.*

## After a write

A UI write returns any of the above it finds, in pixels and in the percentage of
that element's own container to write instead. Those are warnings, not failures:
the write landed, and resolving them is part of the same job.
