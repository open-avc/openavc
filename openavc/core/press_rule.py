"""THE press rule on the server: what a press of a control sends, as the panel decides it.

The panel decides what a press sends (``web/panel/modules/press.js``): the
mode on the first action of ``do.press``, and for a toggle whether it is lit.
The server only ever sees the frame, so anything that reasons about a press
without a panel asks this module, its copy of those few lines:

- ``press_mode``: a control's mode (the panel's ``pressOf``);
- ``resolve_press``: the frame a real press would send now, a toggle judged
  against its key (the AI's simulated press asks it);
- ``panel_sends``: whether a panel ever sends an interaction for a control,
  by its mode (the action-offline mark, ``ui/action_devices.py``, and the
  AI's simulated press ask it), over the places ``core/ui_events.action_slots``
  hands out.

``tests/test_press_parity.py`` runs the panel's own ``pressOf``,
``frameAtPress`` and ``sendAtRelease`` beside these over one corpus.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from openavc.core.condition_eval import same_value
from openavc.core.ui_events import PRESS_HELD_ACTIONS, control_field
from openavc.ui.automatic import chosen
from openavc.ui.page_structure import PRESS_MODES
from openavc.ui.press_settings import MODE_ACTION_FIELDS
from openavc.ui.reading_offline import reading_offline, reporting_device


#: Controls whose press is a tap whatever their first action says: a camera
#: preset's editor offers actions and no mode. The panel's ``TAP_ONLY_TYPES``
#: (``modules/press.js``) is the same set.
TAP_ONLY_TYPES = frozenset({"camera_preset"})


def press_mode(element: Any) -> tuple[str, dict[str, Any]]:
    """A control's interaction mode, and the action carrying it.

    Mirrors the panel's ``pressOf`` (``modules/press.js``): mode lives on the
    FIRST action of ``do.press``, a toggle without a ``toggle_key`` has
    nothing to compare, so it degrades to tap rather than doing nothing, and
    a control in ``TAP_ONLY_TYPES`` is a tap. ``element`` is the project's
    model or a dict.
    """
    bindings = control_field(element, "bindings")
    do_map = bindings.get("do") if isinstance(bindings, Mapping) else None
    actions = do_map.get("press") if isinstance(do_map, Mapping) else None
    first = actions[0] if isinstance(actions, list) and actions else actions
    first = first if isinstance(first, dict) else {}
    mode = first.get("mode") or "tap"
    if mode == "toggle" and not first.get("toggle_key"):
        mode = "tap"
    if control_field(element, "type") in TAP_ONLY_TYPES:
        mode = "tap"
    return mode, first


#: The interactions a panel sends in one press mode only (``modules/press.js``):
#: ``toggle_off`` from a toggle with a key while it is lit, ``hold`` from a
#: tap-and-hold held past its threshold. Each is the interaction that runs
#: that mode's own action (``MODE_ACTION_FIELDS``), so in any other mode what
#: it would run never runs.
MODE_ONLY_INTERACTIONS = {
    PRESS_HELD_ACTIONS[field]: mode for mode, field in MODE_ACTION_FIELDS.items()
}


def panel_sends(element: Any, interaction: str) -> bool:
    """Whether a panel ever sends ``interaction`` for ``element``, judged by
    its press mode (``press_mode``) as ``modules/press.js`` sends: every
    interaction does but a press in a mode the panel does not know
    (``page_structure.PRESS_MODES``; one written as a list or an object
    included), which sends nothing but its release,
    and the ``MODE_ONLY_INTERACTIONS``, each only in its own mode. A toggle
    with no ``toggle_value`` matches no reading, so it is never lit and never
    sends its Off. ``tests/test_press_parity.py`` holds it to the panel's
    frames, and to the panel's own copy (``modules/press.js``
    ``panelSends``, which its macro runs ask).

    ``action_slots`` is blind to the mode, as the dispatch is, since the
    server runs whatever arrives (the AI's simulated press can send a Long
    Press to a tap). A reader asking what a press on the panel can do asks
    this too: a tap's leftover Off action, or a ``do.hold`` list on a toggle,
    holds actions no press runs.
    """
    mode, first = press_mode(element)
    if interaction == "press":
        return isinstance(mode, str) and mode in PRESS_MODES
    only = MODE_ONLY_INTERACTIONS.get(interaction)
    if only is None:
        return True
    return mode == only and (mode != "toggle" or first.get("toggle_value") is not None)


def resolve_press(
    element: Any, state: Any, wake_devices: Collection[str] = (), settings: Any = None,
) -> tuple[str, str | None]:
    """Which event a real press on this element would send, and why.

    **The panel decides this, not the server.** A touch on a toggle button
    compares the bound key against ``toggle_value`` in the browser and sends
    either ``ui.press`` or ``ui.toggle_off``; the server only ever sees the
    verdict. That is correct for the panel and wrong for anything trying to
    *verify* a panel -- calling ``handle_ui_event("press", ...)`` directly fires
    the on-branch no matter what the device is currently doing, so a toggle
    checked twice reports the same command twice and there is no way to tell a
    broken toggle from a simulation that cannot see one.

    So this is a mirror, and it is a mirror of a few lines. The comparison is
    the platform's one rule (``core/condition_eval.py``), which the panel's
    ``modules/press.js`` asks through its copy -- that is what lets
    ``toggle_value: true`` match a driver's boolean ``True``, or "on", which is
    how nearly every toggle in a real project is written. A reading that has
    not arrived is off, and so is one from a device that is away: the panel
    presses a toggle the way its light is drawn, judged by
    ``ui/reading_offline.py`` (``wake_devices`` are the devices the press
    wakes, which keep their reading while asleep). A control whose project
    draws a device that is away its own way keeps its last reading instead
    (``ui/automatic.py`` over ``settings``, the project's panel settings).
    ``tests/test_press_parity.py`` runs both over one corpus and holds them to
    the same verdict.

    Returns the event type plus a sentence explaining the choice, or None when
    the element is not a toggle and there was no choice to make.
    """
    mode, action = press_mode(element)
    if mode != "toggle":
        return "press", None
    key = action.get("toggle_key")
    draws_away = state is not None and chosen(settings, element, "device_away") is not False
    if draws_away and reading_offline(key, state, wake_devices):
        return "press", _away_note(key, state)
    want = action.get("toggle_value")
    current = state.get(key) if state is not None else None
    active = same_value(current, want)
    verdict = "==" if active else "!="
    why = (
        f"toggle_key '{key}' is {current!r} {verdict} toggle_value {want!r}, so a press "
        f"here {'leaves' if active else 'reaches'} the toggled-on state -- dispatching "
        f"{'off_action' if active else 'the press action'}."
    )
    return ("toggle_off" if active else "press"), why


def _away_note(key: str, state: Any) -> str:
    """Why a toggle whose device is away presses as off."""
    device_id = reporting_device(key)
    word = state.get(f"device.{device_id}.presence")
    return (
        f"toggle_key '{key}' reads from device '{device_id}', which is {word}, so the toggle "
        f"reads as off and a press here reaches the toggled-on state -- dispatching the press action."
    )
