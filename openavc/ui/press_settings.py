"""THE press settings: what the first entry of a ``do.press`` list holds for the press.

A button's press mode and what the mode needs (its toggle fields, its hold
timings, its Off and Long Press actions) are written on the first entry of the
control's press list, beside that entry's own action. The panel reads them
there (``web/panel/modules/press.js``) and so does the server
(``core/ui_events.py``). This module says:

- **Which fields they are** (``PRESS_SETTING_FIELDS``). The Builder's copy is
  ``PRESS_CONFIG_KEYS`` (``components/shared/buttonBindingHelpers.ts``), and
  ``tests/test_ui_tools_doors_pinned.py`` holds the two lists equal.
- **When the first entry may hold them and no action of its own**
  (``press_settings_alone``): when its mode runs the action it holds, so the
  button still does something. A tap then runs the entries after it. It is
  what a button keeps when its only tap action is removed in the Builder
  (``pressAfterActionEdit``) or goes with a deleted page.
- **Which entries of a list are actions** (``settings_first``,
  ``action_places``, ``actions_run``): the structure check
  (``ui/page_structure.py``), the action review (``ui/page_review.py``) and the
  press itself (``core/ui_events.py``) ask, so none of them reads the settings
  as an action with no name.
- **What an action sheds when an edit makes it the first**
  (``without_press_settings``), which a page delete asks
  (``cloud/tools/ui_rewrites.py``).

Duck-typed and import-free: it reads any JSON without raising. The Builder's
copies are ``pressSettingsAlone``, ``settingsFirst`` and ``withoutPressConfig``
in ``buttonBindingHelpers.ts``, and
``tests/fixtures/press_settings_alone_cases.json`` holds both sides to one
answer.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

#: What the FIRST action of ``do.press`` carries for the press rather than for
#: itself: the mode, and what the mode needs (the panel's ``pressOf``,
#: ``web/panel/modules/press.js``). They are the control's, so an edit that
#: takes the first action away leaves them with the action that is first next.
PRESS_SETTING_FIELDS = (
    "mode",
    "off_action",
    "hold_action",
    "hold_repeat_ms",
    "hold_threshold_ms",
    "toggle_key",
    "toggle_value",
    "on_label",
    "off_label",
)

#: A press mode's own action, by its field: what a press in that mode runs
#: besides the press list. A toggle's runs on a press while it is on, a
#: tap-and-hold's on a long press.
MODE_ACTION_FIELDS = {"toggle": "off_action", "tap_hold": "hold_action"}


def press_settings_alone(entry: Any) -> bool:
    """Whether ``entry``, the first of a press list, holds the press's settings
    and no action of its own, and is whole that way: it names no action, and
    its mode runs the action it holds, a toggle with a key to watch its
    ``off_action``, a tap-and-hold its ``hold_action``."""
    if not isinstance(entry, Mapping) or entry.get("action") not in (None, ""):
        return False
    held = _mode_action(entry)
    return isinstance(held, Mapping) and bool(held)


def _mode_action(entry: Mapping[str, Any]) -> Any:
    """The action ``entry``'s mode runs besides the press list, as written;
    None when its mode runs none. A toggle with no key to watch presses as a
    tap, so its ``off_action`` never runs."""
    mode = entry.get("mode")
    field = MODE_ACTION_FIELDS.get(mode) if isinstance(mode, str) else None
    if field is None:
        return None
    if mode == "toggle" and not _is_text(entry.get("toggle_key")):
        return None
    return entry.get(field)


def _is_text(value: Any) -> bool:
    """A string that is not blank."""
    return isinstance(value, str) and value != ""


def settings_first(interaction: str, entries: Sequence[Any]) -> bool:
    """Whether a ``do.<interaction>`` list opens with the press's settings
    alone. Only a press list can."""
    return interaction == "press" and bool(entries) and press_settings_alone(entries[0])


def action_places(interaction: str, entries: Sequence[Any]) -> list[tuple[int, Any]]:
    """Each entry of a ``do.<interaction>`` list that is an action, with its
    place in the list: every entry, less a first that holds the press's
    settings alone."""
    return list(enumerate(entries))[1 if settings_first(interaction, entries) else 0:]


def actions_run(interaction: str, entries: Sequence[Any]) -> list[Any]:
    """The entries of a ``do.<interaction>`` list a ``<interaction>`` runs, in
    order."""
    return [entry for _, entry in action_places(interaction, entries)]


def without_press_settings(action: Mapping[str, Any]) -> dict[str, Any]:
    """``action`` without the fields a press's first action carries for the
    press. One written on a later action is never read there, so an action
    that becomes first sheds its own before it is handed the press's."""
    return {field: value for field, value in action.items() if field not in PRESS_SETTING_FIELDS}
