"""Render the per-control facts into the guide a remote authoring client fetches.

Produces ``openavc/ui/panel_authoring_guide.md`` from ``RULES`` in
``control_minimums.py`` plus the finger rule and the binding-reach table in
``page_review.py``. Third renderer over the same measured numbers, after
``minimums_gen`` (the Builder's types) and ``review_gen`` (the binding table) --
so a floor exists once, in Python, measured against a real browser and pinned by
``tests/e2e/test_control_minimums.py``.

Why a committed markdown file rather than a copy where it is read
----------------------------------------------------------------
The consumer is the cloud's authoring assistant, which lives in another
repository and cannot import this one. It already fetches the driver and plugin
guides over ``raw.githubusercontent.com``; this artifact is fetched the same way,
so the numbers cross the repository boundary without anyone keeping a second copy
of a measured fact in sync by hand.

**That makes the path part of the contract.** The fetch is by URL, so moving or
renaming this artifact breaks it silently -- the caller gets a 404 and simply
authors without the numbers, which is the failure this file exists to prevent.
Change ``ARTIFACT`` only together with the URL that reads it.

What the guide deliberately does NOT say
---------------------------------------
A floor for a type that has none. Two thirds of the element types have no fixed
internals at all, and their limit is their content -- a caption, an image,
whatever a plugin draws -- which depends on the string and the theme and is
unbounded. Publishing a number for those would invent a limit the renderer does
not have, and every layout under it would be rejected for nothing. The guide
lists them by name as having no floor, which is a fact, and says why.

Run:  python -m openavc.ui.guide_gen
A test compares the committed file against a fresh render, so editing the rules
without regenerating (or hand-editing the artifact) fails CI.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from openavc.ui.color_picker import DEFAULT_SWATCHES, MOST_SWATCHES, WIDE_FROM, picker_floor, picker_parts
from openavc.ui.control_minimums import (
    PORTRAIT_HEIGHT_PX,
    PORTRAIT_WIDTH_PX,
    REFERENCE_HEIGHT_PX,
    REFERENCE_WIDTH_PX,
    REM_BASE_PX,
    RULES,
    minimum_box,
    minimum_percent,
)
from openavc.core.macro_validation import BUILTIN_STEP_ACTIONS
from openavc.core.project_loader import UIElement, UIPage, choice_rule
from openavc.core.ui_events import DISPATCHED_ACTIONS
from openavc.ui.page_references import reference_findings
from openavc.ui.page_review import (
    article,
    HONORED_PROPERTIES,
    MACRO_ONLY_ACTIONS,
    buried_master_findings,
    custom_page_findings,
    DrawnPage,
    HONORED_SHOW_SLOTS,
    INERT_WITHOUT,
    KEYPAD_DIGITS_DEFAULT,
    KEYPAD_SEND_DELAY_DEFAULT_MS,
    keypad_findings,
    MATRIX_CONFIG_KEYS,
    RENDERED_TYPES,
    SHOW_SLOTS,
    STATE_ICON_TYPES,
    STATE_IMAGE_TYPES,
    STATE_LABEL_TYPES,
    STRUCTURAL_PROPERTIES,
    TOUCH_MIN_MM,
    TOUCH_MIN_PX,
    TOUCH_PX_PER_INCH,
    TOUCHABLE_TYPES,
)

ARTIFACT = "openavc/ui/panel_authoring_guide.md"

def _px(value: float) -> str:
    """A pixel number without a trailing .0 on whole numbers."""
    return f"{value:.0f}" if float(value).is_integer() else f"{value:g}"


def _rem(px: float) -> str:
    """A pixel size as the rem the author actually writes.

    The trap this exists for: the guide used to quote these defaults in pixels
    only, so copying `44` produced 44 rem -- a 616px floor and a list row told to
    take 81% of the page.
    """
    return f"{px / REM_BASE_PX:.2f}"


def _pct(value: float) -> str:
    """A percentage the way the write-time review prints it, so the two agree."""
    return f"{value:.2f}".rstrip("0").rstrip(".") or "0"


def _pct_pair(element: dict) -> str:
    pair = minimum_percent(element)
    assert pair is not None  # only called for types that have a rule
    return f"{_pct(pair[0])}% x {_pct(pair[1])}%"


def _box(element: dict, orientation: str = "landscape") -> str:
    box = minimum_box(element, None, orientation)
    assert box is not None
    return f"{_px(box.width_px)} x {_px(box.height_px)}"


def _internal(i, mark_origin: bool = True) -> str:
    """One fixed part, named with whichever dimensions it actually holds."""
    if i.width_px and i.height_px:
        size = f"{_px(i.width_px)} x {_px(i.height_px)}"
    elif i.width_px:
        size = f"{_px(i.width_px)} wide"
    else:
        size = f"{_px(i.height_px)} tall"
    tail = " (font-driven)" if mark_origin and i.origin == "font-driven" else ""
    return f"{i.part} {size}{tail}"


def _internals(element: dict) -> str:
    box = minimum_box(element)
    assert box is not None
    return ", ".join(_internal(i) for i in box.internals)


HEADER = """\
<!-- GENERATED FILE - DO NOT EDIT.
     Rendered from openavc/ui/control_minimums.py and openavc/ui/page_review.py.
     Regenerate with:  python -m openavc.ui.guide_gen
     A test compares this file against a fresh render, so hand edits fail CI. -->

# Panel control minimums

An element's box is a percentage of its parent. A percentage can be arbitrarily
small; several controls cannot. A status LED's dot is %(dot)spx and does not shrink
with the box: give one 2%% of a %(ref_w)dpx page and it has %(two_pct)spx, which holds the dot
and not the %(captioned)spx a captioned LED needs, so the caption is drawn with negative
room. None of that is visible in the percentages, which is what this file is for.

Below is the smallest box each control still draws in. Every pixel number is at
the **%(ref_w)d x %(ref_h)d reference screen**, the same frame the write-time review and
the UI Builder both measure against.

## Percent and pixels

    px      = percent / 100 * parent_px
    percent = px / parent_px * 100

The parent is the page -- %(ref_w)d x %(ref_h)d -- unless the element names a `parent`
container, in which case it is **that container's box**, and this is where the
arithmetic usually goes wrong. A container %(cw)d%% x %(ch)d%% of the page is %(cw_px)d x %(ch_px)d px, so a
status LED inside it needs %(dot_in_container)s of the container to hold the same %(dot)spx dot --
not the %(dot_of_page)s it would need of the page.
"""

TYPES_INTRO = """\

## The element types

%(names)s

That is the whole set. `type` is a free-form string in the file, so anything else
is accepted by the loader, saved, given a placement -- and then dropped by the
renderer, which has no case for it and draws nothing. There is no error and no
gap on screen where it would have been, so this is worth checking before
inventing a name: there is no `knob`, no `toggle`, no `meter`.

`plugin` is the one that gets missed. It draws an element an installed plugin
defines, and needs `plugin_id` naming the plugin plus `plugin_type` naming the
element that plugin declares -- both of them, or it draws its unconfigured
placeholder. Do not guess either value.
"""

FIXED_INTRO = """\

## Controls with a fixed floor

`Of a full page` is the floor as a percentage of a %(ref_w)d x %(ref_h)d parent. Divide by
the container instead when the element sits in one.

| Type | Smallest box | Of a full page | What does not shrink |
|---|---|---|---|
"""

CAPTION_INTRO = """\

## A status LED's floor changes when it draws a caption

The dot is the same either way. A caption adds the gap plus a sliver of text, so
the box has to widen before any of the caption is legible -- how much more than
that is content, not a floor. Only `label` draws it, or a live name in
`show.label`: a status LED reads no `show.value`, so binding one neither puts
text on screen nor widens this floor.

| status_led | Smallest box | Of a full page |
|---|---|---|
"""

SCALED_INTRO = """\

## Controls whose floor depends on a size you set

These have no single floor, because the part that does not shrink is one you can
set. The floor is a formula; the numbers in the last column are what the default
produces. Work the formula out with your own value if you set one.

**The size you write is in `rem`, not pixels** -- px / %(rem)s, like every other
measurement on an element. The Default column gives both forms: copy the **rem**
number. Writing the pixel number instead means that many rem, which is %(rem)s
times too big and produces a floor larger than the page. The formulas are in
pixels because that is what the control is measured in, so multiply your
authored value by %(rem)s before working one out.

| Type | Floor | Authored by | Default | Of a full page at the default |
|---|---|---|---|---|
"""

COUNTED_INTRO = """\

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
%(formulas)s

`cell` is %(cell)spx unless `style.cell_size` authors another size, in which case the
slope moves with it. **That value is in rem** -- px / %(rem)s, like every other style
measurement -- and the formulas are in pixels, so multiply before using one.

Then add, for each of these the matrix actually has:

| Part | Adds |
|---|---|
%(conditionals)s

Worked, for a matrix with a label:

| Grid | %(style_names)s |
%(example_rule)s
%(examples)s

The tiles column ignores the source count in those rows, because a tile wall has
no source axis: `4x4`, `8x8` and `16x16` are four, eight and sixteen destinations.

Those are the floors on a **landscape** arrangement. `tiles` is the one style
whose floor turns with the screen, because its grid does; `crosspoint` and `list`
put one list on each axis and are the same rectangle either way round. On a
**portrait** arrangement a tile wall wants:

| Grid | tiles, portrait |
|---|---|
%(tiles_portrait)s

Which is the same area stood on its end, and it is a different rectangle from the
landscape one -- a box that clears the floor above can be under this one. The
arrangement you are placing into decides which applies. Everything else on this
page is measured against a %(ref_w)s x %(ref_h)s screen; a portrait arrangement is
that screen turned, %(port_w)s x %(port_h)s, so a percentage of the width buys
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

%(notes)s
"""

NO_FLOOR_INTRO = """\

## Types with no floor at all

%(names)s

These have **no fixed internals**: nothing inside them keeps a size when the box
shrinks. What limits them is their content -- a caption, an icon, an image,
whatever a plugin draws -- which depends on the string and on the theme's font,
is unbounded, and is therefore not a minimum box. There is no number to check
for these types, and inventing one would reject layouts that draw correctly.

That is not permission to make them tiny. It means the check is your judgement,
plus the finger rule below where the type is one you touch.
"""

FONT_DRIVEN_INTRO = """\

## Some numbers above are the theme's, not a declared size

%(rows)s

None of these has a declared floor anywhere. They fall out of the panel's text
default plus padding, so the value recorded above is what that default produces
in the default theme's font, and an element's own `font_size` moves it: every
text inside a control is a proportion of the control's text size, so a keypad
given bigger type gets taller keys. They are in the tables anyway: a keypad
crushed under its own keys is a worse outcome than a floor that can move.
"""

NOTES_INTRO = """\

## Per-type notes

Where a floor is not what the shape of the control suggests.

"""

TOUCH_INTRO = """\

## The finger rule

A control a finger has to hit needs %(mm)s mm of it. At the reference screen's
%(ppi)d ppi that is **%(px)dpx**, or %(w_pct)s of the page's width and %(h_pct)s of its height.

Applies to: %(types)s

A fader and a slider are on that list because dragging is touch -- you grab the
handle with the same thumb. In practice neither reaches this check without
already having failed its own floor above.
"""

BINDINGS_INTRO = """\

## What each type's `show` bindings actually render

`show` accepts the same slots for every element type, and each type's renderer
reads only some of them. A slot the renderer never looks at is **silently
inert**: the element draws, the state key resolves, nothing errors, and the thing
you asked for never happens. Check this table before binding.

| Type | Renders |
|---|---|
"""

BINDINGS_TAIL = """\

`show.visible_when` is absent from the table because it is honored for every
element type, from the page tree rather than from the renderer.

`show.look` carries per-state **colour** wherever it is read. Per-state **text**
(`states[].label`, or in the binary form `label_active` and `label_inactive`,
which win over a `label` inside `style_active` and `style_inactive`) is drawn by
%(state_label_types)s and by nothing else: on any other type, words written in
either form never appear on screen. A label that should read ONLINE / OFFLINE
needs its text in `show.value`.

Per-state **icon** (`states[].icon`, or `style_active.icon` in the binary form)
is narrower still: %(state_icon_types)s and nothing else. A state's appearance is
applied as style, and an icon is content -- it appears only where the evaluator
goes on to rebuild the icon+text layout. A `label` draws its own top-level
`icon`; it just cannot change it per state.

Per-state **picture** (`states[].button_image`, or `style_active.button_image`
in the binary form) is drawn by %(state_image_types)s. On an `image` it replaces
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
"""

DO_ACTIONS = """\

## What a `do` action can be called

`do.<interaction>` holds an action list, and the runtime dispatches exactly
these. Anything else reaches no branch at all: the panel sends the interaction,
the runtime walks the list, and **nothing happens** -- which from the room is
indistinguishable from a dead device.

%(actions)s

%(shared)s name a macro step as well, so the two vocabularies read like one.
These steps are **not** binding actions, and are silent when written here:
%(macro_only)s.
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
"""

PROPERTIES_INTRO = """\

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
"""

PROPERTIES_TAIL = """\

Fields common to every element are not in the table because no renderer owns
them: %(structural)s.

`hidden` is the one to read twice. On a page element it is **per-layout**
(`layouts[].hidden`), and setting it on the element does nothing. A master
element belongs to no layout, so there it is an element property and works.

These types draw an empty box when one particular thing is missing, and a write
warns about each: %(inert)s.
"""

KEYPAD_INTRO = """\

## When a keypad sends

A keypad collects key presses and sends them as one `submit`, with the entry in
`$value`. `digits` (default %(digits)s) is the most it takes.

- The Enter key sends what has been typed.
- With `auto_send` on (the UI Builder's **Send without Enter**), it also sends
  as soon as `digits` keys are pressed, **and** `auto_send_delay_ms` (default
  %(delay)s; **Send Delay**) after the last key press when fewer are.

So a fixed-length PIN wants `digits` set to its length and the delay left at the
default. A shorter delay can send a code before it is finished. The review
answers: *%(early)s*

`keypad_style: "phone"` (the **Phone** style; `"numeric"` is **Numeric**) swaps
Clear and Enter for `*` and `#`, so a phone pad
has no Enter key: `auto_send` is the only way it sends, and the pause is the
only way it sends a code shorter than `digits`. The review answers:
*%(never)s*

For a PIN, `mask_display: true` shows a dot for each digit typed; `$value` is
still the digits. It needs the display, which `show_display` leaves on.

To lock the whole panel rather than one page, offer the panel lock instead of a
keypad: a PIN a person sets in the UI Builder's Panel Settings (Lock Code (PIN),
stored as `ui.settings.lock_code`, which no tool writes) puts a lock screen over
the panel when it opens, and again after its idle timeout when one is set.
"""

MATRIX_INTRO = """\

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
"""

COMPARISON_INTRO = """\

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
"""

CUSTOM_PAGE_INTRO = """\

## A page that draws its own markup

A page can carry `render_mode: "custom"` and a `custom_file` naming a page in the
project's `ui/` folder. The panel hands that page the whole screen in one
sandboxed frame and **draws none of the page's own elements**, so a page that
looks empty in the file may be the busiest screen in the project. Master
elements still draw over the frame, so a nav bar that appears on every page is
on this one too.

Two things follow for a write:

- **Adding controls to such a page does nothing visible.** They are saved, they
  are positioned, and they are not drawn. The review answers: *%(kept)s*
- **A page set to custom that names no file still draws its controls**, which is
  the one case where adding one is not wasted. The review answers: *%(fileless)s*

`render_mode`, `custom_file`, `custom_config` and `grant` are yours to set, on a
page you add and on one that already exists. What you cannot do is put the file
there: the `ui/` folder is written by the person building the panel, so point a
page only at a file that is already in it. Naming one that is not there draws an
empty screen, and the review says so.

Leave `render_mode` alone unless you are asked to change it. A page switched to
custom stops drawing every control on it, which is rarely what somebody asking
for a change to one control meant.
"""

SUBPAGE_INTRO = """\

## A page shown inside another page

A page with `page_type: "subpage"` is a sub-page. A panel is never *on* one: it
is drawn inside a `subpage_container` element on another page, in that
element's box, and an action switches which sub-page the box shows. That is how
one part of a page changes (a source's own controls, a row of tabs) while the
rest of the page stays as it is.

- **The container** is an element: `{"type": "subpage_container",
  "default_page": "<sub-page id>"}`. `default_page` is what a panel opens it
  on; without one the box is empty until it is switched. `subpage_fit` is
  %(fits)s: `fill` gives the sub-page the container's whole box, `contain`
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
`target_page`, not the home or idle page. The review answers: *%(moved)s* And a
switch names a Sub-page Container and a sub-page, nothing else. The review
answers: *%(switched)s*
"""

COLOR_PICKER_INTRO = """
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
  and `show_brightness`, off unless true. `picker_shape` is %(shapes)s.
- **`swatches`** is a list of up to %(most)d color codes, each one tap. Left out,
  it draws %(count)d usual ones. For a brand or an event, write its colors.
- **Its size follows its parts and its shape.** At least %(tall)s px, or %(wide)s px in a
  box %(ratio)s times wider than it is tall, where the swatches sit beside the color
  area; %(alone)s px with swatches alone.
"""

WEB_INTRO = """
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
  %(permissions)s.
  Leave it out unless you are asked. A page that has to stay signed in needs
  `allow-same-origin`.
- **Which part of the page shows** is five numbers, each optional. The page is
  drawn `web_page_width` pixels wide (%(width)s) and scaled so that width fills
  the box; `web_zoom` (%(zoom)s, in percent) enlarges it from there; `web_left`
  and `web_top` (0 to %(offset)s, in the page's own pixels) are how far across
  and down the page the box starts. `web_left` goes no further than the page's
  width less the width shown, which is `web_page_width` divided by the zoom
  as a factor. `web_page_height` (%(height)s) is how tall the window the page
  is drawn in is; left out, the window ends at the bottom of the box, where a
  page that fits itself to its window puts its footer. `web_scroll_lock: true`
  stops the page being scrolled. This is a fixed rectangle of the page, not a
  named part of it, and you cannot see the page: set these only to numbers you
  are given.
- **Whether a page can be shown at all is its own site's decision.** Many sites
  refuse to be drawn inside another page, and the box then stays blank or shows
  the browser's refusal. Nothing in the project changes that.
"""

MASTER_INTRO = """\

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
page. The review answers: *%(buried)s*
"""

WRITE_TAIL = """\

## After a write

A UI write returns any of the above it finds, in pixels and in the percentage of
that element's own container to write instead. Those are warnings, not failures:
the write landed, and resolving them is part of the same job.
"""


def _custom_page_section() -> str:
    """The custom-page rules, quoting the review's own sentences.

    Rendered rather than written out, for the same reason every other table
    here is: a hand copy of what the review says drifts from what it says, and
    this reader acts on the sentence.
    """
    kept = custom_page_findings(SimpleNamespace(
        id="lobby", render_mode="custom", custom_file="room_map/index.html",
        elements=[object(), object()],
    ))
    fileless = custom_page_findings(SimpleNamespace(
        id="lobby", render_mode="custom", custom_file=None, elements=[object()],
    ))
    return CUSTOM_PAGE_INTRO % {
        "kept": kept[0].message,
        "fileless": fileless[0].message,
    }


def _keypad_section() -> str:
    """When a keypad sends, quoting the review's own sentences.

    The runtime sends at ``digits`` keys and after a pause. Described as the
    first half alone, a PIN pad was given a 200 ms pause and sent after one
    digit. The defaults come from the review's constants, which mirror
    panel.js.
    """
    early = keypad_findings({
        "id": "pin", "type": "keypad", "digits": 4,
        "auto_send": True, "auto_send_delay_ms": 200,
    })
    never = keypad_findings({"id": "dial", "type": "keypad", "keypad_style": "phone"})
    return KEYPAD_INTRO % {
        "digits": KEYPAD_DIGITS_DEFAULT,
        "delay": KEYPAD_SEND_DELAY_DEFAULT_MS,
        "early": early[0].message,
        "never": never[0].message,
    }


def _master_section() -> str:
    """The master-element rule, quoting the review's own sentence.

    Same reason as the custom-page section above: the reader acts on the
    sentence, so a hand copy of it here would be a second version to drift.
    """
    lobby = DrawnPage(
        page_id="lobby",
        orientation="landscape",
        boxes={"video": {"x": 3.984375, "y": 0, "w": 48.75, "h": 20}},
        elements={"video": {"id": "video", "type": "image"}},
        parents={"video": None},
    )
    buried = buried_master_findings(
        lobby,
        [{"id": "nav_bar", "type": "button", "pages": "*",
          "placements": {"landscape": {"x": 0, "y": 0, "w": 15.859375, "h": 7.875}}}],
        lambda _el_id: True,
    )
    return MASTER_INTRO % {"buried": buried[0].message}


def _variants(name: str, rule) -> list[tuple[str, dict, object]]:
    """Every rule a type can resolve to, with an element that selects it.

    One entry for a normal type; for the matrix, one per ``matrix_style``, and
    for a control that can be turned (a fader, a slider, a level meter) one per
    ``orientation``, with the rule in the table being the default style rather
    than a separate row.
    """
    if not rule.style_property:
        return [(name, {"type": name}, rule)]
    out = [(f"{name} ({rule.style_default})", {"type": name}, rule)]
    out += [
        (f"{name} ({style})", {"type": name, rule.style_property: style}, sub)
        for style, sub in rule.styles.items()
    ]
    return out


#: What a repeated part's count is CALLED in a formula, per layout. A linear
#: part counts its own list; a tile wall's two axes both count `destinations`,
#: so saying so twice would read as a square wall of them.
_COUNT_NAME = {"grid_columns": "columns", "grid_rows": "rows"}


def _axis_formula(rule, axis: str) -> str:
    """One axis of a counted rule, as the sum an author can work out."""
    base = "width" if axis == "width" else "height"
    terms = [_px(getattr(rule, f"base_{base}_px"))]
    for repeated in rule.repeated:
        if repeated.axis != axis:
            continue
        count = _COUNT_NAME.get(repeated.layout, repeated.count_key)
        if repeated.size_property:
            terms.append(f"{count} x (cell + {_px(repeated.gap_px)})")
        else:
            terms.append(f"{count} x {_px(repeated.size_px + repeated.gap_px)}")
    return " + ".join(terms)


def _counted_formula_rows(counted) -> str:
    return "\n".join(
        f"| {label} | "
        f"{_axis_formula(rule, 'width')} wide, "
        f"{_axis_formula(rule, 'height')} tall |"
        for label, _element, rule in counted
    )


def _counted_conditional_rows(counted) -> str:
    """Every conditional part, once, with what it costs in each style."""
    styles = [label.split("(")[1].rstrip(")") for label, _e, _r in counted]
    order: list[tuple[str, str]] = []
    costs: dict[tuple[str, str], dict[str, float]] = {}
    for style, (_label, _element, rule) in zip(styles, counted, strict=True):
        for part in rule.conditionals:
            key = (part.when, part.axis)
            if key not in costs:
                costs[key] = {}
                order.append(key)
            costs[key][style] = part.size_px
    described = {
        "label": "a `label`",
        "presets": "`presets`",
        "lock_column": "the lock column (`show_lock`, off unless asked for)",
        "mute_column": "the mute column (`show_mute` plus a `do.mute_route` binding)",
    }
    rows = []
    for when, axis in order:
        per_style = costs[(when, axis)]
        sizes = set(per_style.values())
        cost = (
            f"{_px(sizes.pop())}px"
            if len(sizes) == 1
            else ", ".join(
                f"{_px(per_style[s])}px in `{s}`" for s in styles if s in per_style
            )
        )
        rows.append(f"| {described[when]} | {cost}, on the {axis} |")
    return "\n".join(rows)


def _counted_example_rows(counted) -> str:
    """The worked examples, from a matrix in the form the renderer is handed.

    Two resolved LISTS, never the counts. These were still being written as
    ``{input_count, output_count}`` after project format 0.10.0 deleted that
    shape, so every row resolved to an empty axis and the table published one
    floor for 4x4, 8x8 and 16x16 alike -- 140x86 for all three, in the artifact
    the cloud AI fetches to decide whether a layout fits.
    """
    rows = []
    for n in (4, 8, 16):
        boxes = []
        for _label, element, _rule in counted:
            grid = dict(element)
            grid["label"] = "Routing"
            grid["matrix_config"] = {
                "sources": [{"value": i} for i in range(1, n + 1)],
                "destinations": [{"value": i} for i in range(1, n + 1)],
            }
            boxes.append(f"{_box(grid)} px")
        rows.append(f"| {n}x{n} | {' | '.join(boxes)} |")
    return "\n".join(rows)


def _tiles_portrait_rows(counted) -> str:
    """The tiles floors again, on a screen turned.

    Only this style: `tile_grid_shape` is what turns, and the other two put one
    list on each axis, so publishing three columns twice would be six numbers of
    which four never move. An unnecessary number in this artifact is not free --
    the cloud AI reads it to decide whether a layout fits.
    """
    tiles = [v for v in counted if v[0].endswith("(tiles)")]
    rows = []
    for n in (4, 8, 16):
        boxes = []
        for _label, element, _rule in tiles:
            grid = dict(element)
            grid["label"] = "Routing"
            grid["matrix_config"] = {
                "sources": [{"value": i} for i in range(1, n + 1)],
                "destinations": [{"value": i} for i in range(1, n + 1)],
            }
            boxes.append(f"{_box(grid, 'portrait')} px")
        rows.append(f"| {n}x{n} | {' | '.join(boxes)} |")
    return "\n".join(rows)


def _counted_section() -> str:
    counted = [
        variant
        for name, rule in RULES.items()
        if rule.repeated
        for variant in _variants(name, rule)
    ]
    cell = next(
        r.size_px for _l, _e, rule in counted for r in rule.repeated if r.size_property
    )
    notes = "\n".join(
        f"**{label}** -- {rule.note}\n" for label, _e, rule in counted if rule.note
    )
    return COUNTED_INTRO % {
        "formulas": _counted_formula_rows(counted),
        "conditionals": _counted_conditional_rows(counted),
        "examples": _counted_example_rows(counted),
        "style_names": " | ".join(
            label.split("(")[1].rstrip(")") for label, _e, _r in counted
        ),
        "example_rule": "|" + "---|" * (len(counted) + 1),
        "cell": _px(cell),
        "rem": _px(REM_BASE_PX),
        "notes": notes,
        "tiles_portrait": _tiles_portrait_rows(counted),
        "ref_w": REFERENCE_WIDTH_PX,
        "ref_h": REFERENCE_HEIGHT_PX,
        "port_w": PORTRAIT_WIDTH_PX,
        "port_h": PORTRAIT_HEIGHT_PX,
    }


def _fixed_rows() -> str:
    rows = []
    for name, rule in RULES.items():
        if rule.scales_with or rule.caption_width_bonus_px or rule.repeated:
            continue
        for label, element, variant in _variants(name, rule):
            caption = variant.caption_width_bonus_px
            whole = _internals(element) + (f"; a `label` adds {_px(caption)} of width" if caption else "")
            rows.append(f"| {label} | {_box(element)} px | {_pct_pair(element)} | {whole} |")
    return "\n".join(rows) + "\n"


def _caption_rows() -> str:
    rows = []
    for name, rule in RULES.items():
        if not rule.caption_width_bonus_px:
            continue
        bare = {"type": name}
        labelled = {"type": name, "label": "Zone 1"}
        rows.append(f"| no caption | {_box(bare)} px | {_pct_pair(bare)} |")
        # "or bound text" until the caption rule was corrected: a bound
        # show.value neither draws nor widens, which is what the prose above
        # now says, and this row was still contradicting it.
        rows.append(f"| caption | {_box(labelled)} px | {_pct_pair(labelled)} |")
    return "\n".join(rows) + "\n"


def _scaled_axis(base_px: float, coefficient: float, authored: str) -> str:
    """One axis of a scaling rule: its base, the authored size, or the two added."""
    if not coefficient:
        return _px(base_px)
    return f"{_px(base_px)} + {authored}" if base_px else authored


def _scaled_row(label: str, element: dict, rule) -> str:
    scale = rule.scales_with
    width = _scaled_axis(rule.base_width_px, scale.width_coefficient, scale.property)
    height = _scaled_axis(rule.base_height_px, scale.height_coefficient, scale.property)
    authored = f"`{scale.property}` on the element" + (" or the theme" if scale.from_theme else "")
    return (
        f"| {label} | {width} wide, {height} tall | {authored} | "
        f"{scale.property} `{_rem(scale.default_px)}` rem "
        f"(renders {_px(scale.default_px)}px), so {_box(element)} px | "
        f"{_pct_pair(element)} |"
    )


def _scaled_rows() -> str:
    return "\n".join(
        _scaled_row(label, element, sub)
        for name, rule in RULES.items() if rule.scales_with
        for label, element, sub in _variants(name, rule)
    ) + "\n"


def _font_driven_rows() -> str:
    seen: dict[str, list[str]] = {}
    for name, rule in RULES.items():
        for label, element, _sub in _variants(name, rule):
            box = minimum_box(element)
            assert box is not None
            for i in box.internals:
                if i.origin == "font-driven":
                    seen.setdefault(_internal(i, mark_origin=False), []).append(label)
    return "\n".join(
        f"- **{part}** -- {', '.join(types)}" for part, types in seen.items()
    )


def _note_rows() -> str:
    """The notes on the rules, which say things no table column can.

    ``status_led`` is skipped because its note IS the caption section's prose --
    printing it there and here would read as the same paragraph twice. The
    matrix's is skipped for the same reason: it belongs to the section that
    publishes its formula.
    """
    return "\n".join(
        f"- **{name}** -- {rule.note}"
        for name, rule in RULES.items()
        if rule.note and not rule.caption_width_bonus_px and not rule.repeated
    ) + "\n"


#: How the guide names what a look carries, when it stands in for a property.
_LOOK_SOURCE = {"words": "words", "picture": "a picture (`button_image`)"}


def _inert_list() -> str:
    """The "or it draws nothing" rules (``INERT_WITHOUT``), one clause each, naming every source."""
    clauses = []
    for name, rule in sorted(INERT_WITHOUT.items()):
        sources = [f"`{rule.prop}`"]
        sources += [f"a `show.{slot}` binding" for slot in rule.slots]
        if rule.look:
            sources.append(f"{_LOOK_SOURCE[rule.look]} in its `show.look`")
        either = " or ".join(sources) if len(sources) < 3 else ", ".join(sources[:-1]) + ", or " + sources[-1]
        clauses.append(f"{article(name)} `{name}` needs {either}")
    return "; ".join(clauses)


def _matrix_section() -> str:
    """The matrix keys, whose prose is written rather than rendered.

    Every other table here is generated from the tables it describes, because a
    hand copy drifts. This one cannot be: what a key DOES is a sentence, and
    ``MATRIX_CONFIG_KEYS`` holds only names. So the completeness of the copy is
    checked instead -- a key added to the renderer that nobody documented stops
    the generator rather than shipping a guide that is quietly missing it.
    """
    section = MATRIX_INTRO
    missing = sorted(k for k in MATRIX_CONFIG_KEYS if f"`{k}`" not in section)
    if missing:
        raise AssertionError(
            f"matrix_config keys documented nowhere in the guide: {', '.join(missing)}. "
            f"Add a row for each to MATRIX_INTRO in guide_gen.py."
        )
    return section


def _property_rows() -> str:
    """Per-type properties, with the shared icon set collapsed out of the way.

    Naming `icon`, `icon_position`, `icon_size` and `icon_color` on all twelve
    types that draw one turns a scannable table into a wall, and the fact worth
    carrying is per-type: which properties are this control's own.
    """
    icons = {"icon", "icon_position", "icon_size", "icon_color"}
    rows = []
    for name in sorted(HONORED_PROPERTIES):
        props = HONORED_PROPERTIES[name]
        own = sorted(props - icons)
        reads = ", ".join(f"`{p}`" for p in own) or "nothing of its own"
        if icons <= props:
            reads += " (+ the shared icon set)"
        rows.append(f"| {name} | {reads} |")
    return "\n".join(rows) + "\n"


def _binding_rows() -> str:
    slots_seen = set().union(*HONORED_SHOW_SLOTS.values())
    order = [s for s in SHOW_SLOTS if s in slots_seen] + sorted(
        slots_seen - set(SHOW_SLOTS)
    )
    rows = []
    for name in sorted(HONORED_SHOW_SLOTS):
        honored = HONORED_SHOW_SLOTS[name]
        reads = ", ".join(f"`show.{s}`" for s in order if s in honored) or "nothing"
        rows.append(f"| {name} | {reads} |")
    return "\n".join(rows) + "\n"


def _subpage_section() -> str:
    """The sub-page rules, quoting the review's own sentences as the custom-page section does."""
    def said(action: dict) -> str:
        page = UIPage(id="main", name="Main", elements=[UIElement(
            id="tab_camera", type="button", bindings={"do": {"press": [action]}},
        )])
        found = reference_findings(
            page, page_ids={"main", "camera_controls"}, device_ids=set(), macro_ids=set(),
            subpage_ids={"camera_controls"}, container_ids={"source_box"},
        )
        return found[0].message

    return SUBPAGE_INTRO % {
        "fits": " or ".join(f"`{word}`" for word in choice_rule(UIElement, "subpage_fit").words),
        "moved": said({"action": "ui.navigate", "page": "camera_controls"}),
        "switched": said({"action": "ui.subpage", "container": "source_box", "page": "main"}),
    }


def _web_section() -> str:
    """The Web Page element's rules, its words and ranges read from the project model."""
    def ends(field: str) -> str:
        rules = UIElement.model_fields[field].metadata
        low = next(r.ge for r in rules if hasattr(r, "ge"))
        high = next(r.le for r in rules if hasattr(r, "le"))
        return f"{low} to {high}"

    return WEB_INTRO % {
        "permissions": _and_list(choice_rule(UIElement, "sandbox_permissions").words),
        "width": ends("web_page_width"),
        "height": ends("web_page_height"),
        "zoom": ends("web_zoom"),
        "offset": ends("web_left").split(" to ")[1],
    }


def _color_picker_section() -> str:
    """The Color Picker's rules, its sizes read from its layout."""
    def size(element: dict, wide: bool) -> str:
        width, height = picker_floor(picker_parts(element), wide)
        return f"{_px(width)} x {_px(height)}"

    return COLOR_PICKER_INTRO % {
        "shapes": " or ".join(f"`{word}`" for word in choice_rule(UIElement, "picker_shape").words),
        "most": MOST_SWATCHES,
        "count": len(DEFAULT_SWATCHES),
        "tall": size({}, False),
        "wide": size({}, True),
        "ratio": WIDE_FROM,
        "alone": size({"show_color_area": False}, True),
    }


def _and_list(names) -> str:
    names = list(names)
    if len(names) == 1:
        return f"`{names[0]}`"
    return ", ".join(f"`{n}`" for n in names[:-1]) + f" and `{names[-1]}`"


def _page_sections() -> str:
    """The sections on what a page shows besides its own controls: a page
    somebody wrote, a sub-page, a color a person picks, a page from another
    address, a master."""
    return "".join([
        _custom_page_section(),
        _subpage_section(),
        _color_picker_section(),
        _web_section(),
        _master_section(),
    ])


def render() -> str:
    dot = minimum_box({"type": "status_led"})
    assert dot is not None
    # A container to do the arithmetic in front of the reader, rather than
    # asserting that the parent matters and leaving them to work it out.
    container_w_pct, container_h_pct = 40, 30
    container_w = REFERENCE_WIDTH_PX * container_w_pct / 100
    container_h = REFERENCE_HEIGHT_PX * container_h_pct / 100
    in_container = minimum_percent({"type": "status_led"}, container_w, container_h)
    of_page = minimum_percent({"type": "status_led"})
    assert in_container is not None and of_page is not None

    captioned = minimum_box({"type": "status_led", "label": "Zone 1"})
    assert captioned is not None

    header = HEADER % {
        "dot": _px(dot.width_px),
        "captioned": _px(captioned.width_px),
        "ref_w": REFERENCE_WIDTH_PX,
        "ref_h": REFERENCE_HEIGHT_PX,
        "two_pct": _px(REFERENCE_WIDTH_PX * 0.02),
        "cw": container_w_pct,
        "ch": container_h_pct,
        "cw_px": container_w,
        "ch_px": container_h,
        "dot_in_container": f"{_pct(in_container[0])}%",
        "dot_of_page": f"{_pct(of_page[0])}%",
    }

    no_floor = sorted(set(HONORED_SHOW_SLOTS) - set(RULES))

    return "".join([
        header,
        TYPES_INTRO % {"names": _and_list(sorted(RENDERED_TYPES))},
        FIXED_INTRO % {"ref_w": REFERENCE_WIDTH_PX, "ref_h": REFERENCE_HEIGHT_PX},
        _fixed_rows(),
        CAPTION_INTRO,
        _caption_rows(),
        SCALED_INTRO % {"rem": _px(REM_BASE_PX)},
        _scaled_rows(),
        _counted_section(),
        NOTES_INTRO,
        _note_rows(),
        NO_FLOOR_INTRO % {"names": _and_list(no_floor)},
        FONT_DRIVEN_INTRO % {"rows": _font_driven_rows()},
        TOUCH_INTRO % {
            "mm": _px(TOUCH_MIN_MM),
            "ppi": round(TOUCH_PX_PER_INCH),
            "px": round(TOUCH_MIN_PX),
            "w_pct": f"{_pct(TOUCH_MIN_PX / REFERENCE_WIDTH_PX * 100)}%",
            "h_pct": f"{_pct(TOUCH_MIN_PX / REFERENCE_HEIGHT_PX * 100)}%",
            "types": _and_list(sorted(TOUCHABLE_TYPES)),
        },
        BINDINGS_INTRO,
        _binding_rows(),
        BINDINGS_TAIL % {
            "state_label_types": _and_list(sorted(STATE_LABEL_TYPES)),
            "state_icon_types": _and_list(sorted(STATE_ICON_TYPES)),
            "state_image_types": _and_list(sorted(STATE_IMAGE_TYPES)),
        },
        DO_ACTIONS % {
            "actions": "\n".join(f"- `{name}`" for name in sorted(DISPATCHED_ACTIONS)),
            "shared": _and_list(sorted(DISPATCHED_ACTIONS & BUILTIN_STEP_ACTIONS)),
            "macro_only": _and_list(sorted(MACRO_ONLY_ACTIONS)),
        },
        PROPERTIES_INTRO,
        _property_rows(),
        PROPERTIES_TAIL % {
            "structural": _and_list(sorted(STRUCTURAL_PROPERTIES)),
            "inert": _inert_list(),
        },
        _keypad_section(),
        _matrix_section(),
        COMPARISON_INTRO,
        _page_sections(),
        WRITE_TAIL,
    ])


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    path = repo_root / ARTIFACT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {ARTIFACT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
