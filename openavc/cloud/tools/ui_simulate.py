"""Pressing a control the way a panel would, without a panel: ``simulate_ui_action``.

The interaction goes through the engine's own door (``handle_ui_event``), so
what comes back is what a touch would have done: the actions it dispatched,
and the state changes heard while it ran. Three things a panel does that the
server never sees are done here instead. A navigate is broadcast as well as
emitted, since panels switch page only on the broadcast. A press on a toggle
is resolved against its bound key the way the browser resolves it
(``press_rule.resolve_press``, a device that is away reading as off unless the
press wakes it from sleep), or a working toggle reports its on branch every
time. A touch no panel sends for the control (a hold on a button that is not
a tap-and-hold, ``press_rule.panel_sends``) runs nothing and says so, rather
than running a Long Press action no press of it reaches. And a silence is
explained, against the element the runtime reached
(``ui_events.find_element``).

The capture hears everything the state store hears while the interaction runs,
so it keeps only what the action could have caused (not system metrics,
another tool, a cloud push, an ISC peer or discovery) and only what the cloud
may be sent (``state_relay``: the excluded keys, an address's password), as the
dispatched actions are (:func:`_shown_record`). Device
polling shares a device's source with a command's real effect, so it cannot be
told apart here.
"""

from typing import Any

from openavc.api.error_messages import describe_press_failure
from openavc.cloud.state_relay import cloud_state_value, is_cloud_excluded_key
from openavc.core.event_bus import emit_page_move
from openavc.core.panel_reach import Interaction
from openavc.core.press_rule import panel_sends, press_mode, resolve_press
from openavc.core.state_store import PLATFORM_SOURCES
from openavc.core.ui_events import PRESS_HELD_ACTIONS, action_slots, find_element, slot_run_by
from openavc.ui.action_devices import WAKE_DEVICES_KEY
from openavc.ui.missing_pages import PageNames, wrong_move
from openavc.utils.logger import get_logger
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import message_as

log = get_logger(__name__)

#: State-change sources a simulated interaction can never itself produce:
#: the ones OpenAVC tags its own writes with, which no authored writer may use.
_IGNORED_SOURCES = frozenset(PLATFORM_SOURCES)

#: The touches, sent as the event the press resolves to, with no data.
_TOUCHES = ("press", "release", "hold")
#: The interactions that carry a value.
_VALUE_EVENTS = ("change", "brightness", "submit")

#: A press mode, in the words the Builder offers it in.
_MODE_WORDS = {"tap": "Tap", "toggle": "Toggle", "hold_repeat": "Hold Repeat", "tap_hold": "Tap / Long Press"}


async def simulate_ui_action(engine: Any, state: Any, input: dict) -> dict:
    """One interaction with one control, or a page move, and what it did."""
    action = input.get("action", "")
    element_id = input.get("element_id", "")
    dry_run = bool(input.get("dry_run"))
    if action == "navigate":
        return await _navigate(engine, input.get("page_id", ""), dry_run)
    if not element_id:
        return {"error": "element_id is required for this action"}

    effective, toggle_note = _resolved(engine, state, action, element_id)
    unsent = _not_sent(engine, element_id, action, effective)
    if unsent is not None:
        return {
            "success": True,
            "action": action,
            **({"dry_run": True} if dry_run else {}),
            "element_id": element_id,
            "dispatched": [],
            "state_changes": [],
            "note": unsent,
        }
    with _Capture(state) as capture:
        event = _event_args(action, effective, element_id, input.get("value"))
        if event is None:
            return {"error": f"Unknown action: {action}"}
        try:
            dispatched = await engine.handle_ui_event(*event, run=Interaction(dry_run=dry_run))
        except Exception as e:
            # Catch-all: the same door a panel's touch takes, answered in the
            # words the Programmer gets; the exception stays on this system.
            log.exception(f"Simulated {action} on '{element_id}' failed")
            return {
                "error": describe_press_failure(e).programmer,
                "state_changes": capture.changes,
            }

    return {
        "success": True,
        "action": action,
        **({"dispatched_as": effective} if effective != action else {}),
        **({"toggle": toggle_note} if toggle_note else {}),
        **({"dry_run": True} if dry_run else {}),
        "element_id": element_id,
        # What the interaction actually DID. A device.command writes no state
        # key directly -- it goes out the wire and comes back on a poll or a
        # push -- so an empty capture is the expected result for a command
        # that fired, and the dispatched records are what tell it from a
        # control with nothing behind it.
        "dispatched": [_shown_record(record) for record in dispatched or []],
        "state_changes": capture.changes,
        **_nothing_ran_note(engine, element_id, effective, dispatched),
    }


def _shown_record(record: dict[str, Any]) -> dict[str, Any]:
    """One action the interaction dispatched, as the cloud may carry it: what
    it wrote to a state key as the state tools send that key's value, every
    other text in it with the secrets this system holds masked."""
    shown = message_as(Exit.CLOUD, record)
    if "key" in record and "value" in record:
        shown["value"] = message_as(Exit.CLOUD, cloud_state_value(record["key"], record["value"]))
    return shown


async def _navigate(engine: Any, page_id: Any, dry_run: bool) -> dict:
    """Every connected panel moved to a page, the way the runtime moves them:
    the page event emitted (none for ``$back`` or ``$dismiss``, which name no
    page) AND ``ui.navigate`` broadcast, since a panel switches page only on
    the broadcast. A move no panel makes (to a sub-page, or to a page that is
    not there) is refused in the words Validate uses."""
    if not page_id:
        return {"error": "page_id is required for navigate action"}
    wrong = _lands_nowhere(engine, page_id)
    if wrong:
        return {"error": f"Cannot navigate to {wrong}"}
    if dry_run:
        return {
            "success": True, "action": "navigate", "page_id": page_id,
            "dry_run": True, "state_changes": [],
            "note": f"Would move every connected panel to '{page_id}'.",
        }
    await emit_page_move(engine.events, page_id, engine.project)
    await engine.broadcast_ws({"type": "ui.navigate", "page_id": page_id})
    return {"success": True, "action": "navigate", "page_id": page_id, "state_changes": []}


def _lands_nowhere(engine: Any, page_id: Any) -> str | None:
    """Why a move to ``page_id`` moves no panel (a sub-page, or a page that is
    not there), said as Validate says it; None when it lands or there is no
    project to ask."""
    project = getattr(engine, "project", None)
    if project is None or not isinstance(page_id, str):
        return None
    return wrong_move(page_id, PageNames.of(project.ui))


def _resolved(engine: Any, state: Any, action: str, element_id: str) -> tuple[str, str | None]:
    """The event a real touch would send, and why, when the panel would choose.

    A press on a toggle is resolved BY THE PANEL, which compares the bound key
    against toggle_value and sends press or toggle_off; firing "press" here
    regardless reported the on branch twice for a working toggle.
    """
    if action == "press":
        element = find_element(getattr(engine, "project", None), element_id)
        if element is not None:
            settings = engine.project.ui.settings
            return resolve_press(element, state, _wake_devices(engine, element), settings)
    return action, None


def _not_sent(engine: Any, element_id: str, action: str, effective: str) -> str | None:
    """Why no panel sends this touch for the element, or None when one does:
    a hold reaches only a tap-and-hold, and a control in a mode the panel does
    not know sends nothing but its release (``press_rule.panel_sends``)."""
    element = find_element(getattr(engine, "project", None), element_id) if action in _TOUCHES else None
    if element is None or panel_sends(element, effective):
        return None
    mode = press_mode(element)[0]
    if not isinstance(mode, str) or mode not in _MODE_WORDS:
        return (
            f"'{element_id}' has the press mode {mode!r}, which a panel does not know, so it "
            f"sends nothing for it but the release: nothing ran."
        )
    only = f" Only a button in {_MODE_WORDS['tap_hold']} mode sends one." if effective == "hold" else ""
    return (
        f"'{element_id}' presses as {_MODE_WORDS[mode]}, so a panel never sends a {effective} "
        f"for it: nothing ran.{only}"
    )


def _wake_devices(engine: Any, element: Any) -> list[str]:
    """The devices a toggle's press wakes, as panels are served them
    (``Engine.panel_ui``, the copy ``find_element`` reaches: pages, then
    masters): one asleep keeps the toggle's reading. Worked out for a toggle
    only, since nothing else asks."""
    if press_mode(element)[0] != "toggle":
        return []
    ui = engine.panel_ui()
    if not isinstance(ui, dict):
        return []
    for served in _served_elements(ui):
        if served.get("id") == element.id:
            wakes = served.get(WAKE_DEVICES_KEY)
            return list(wakes) if isinstance(wakes, list) else []
    return []


def _served_elements(ui: dict) -> list[dict]:
    """A served definition's page elements, then its master elements."""
    pages = [el for page in ui.get("pages") or [] for el in page.get("elements") or []]
    return [el for el in pages + list(ui.get("master_elements") or []) if isinstance(el, dict)]


def _event_args(action: str, effective: str, element_id: str, value: Any) -> tuple | None:
    """What ``handle_ui_event`` is called with for this interaction, or None
    for one no panel sends."""
    if action in _TOUCHES:
        return (effective, element_id)
    if action in _VALUE_EVENTS:
        return (action, element_id, {"value": value})
    return None


class _Capture:
    """The state changes heard while an interaction runs, as the cloud may see them."""

    def __init__(self, state: Any) -> None:
        self._state = state
        self.changes: list[dict] = []

    def __enter__(self) -> "_Capture":
        self._sub = self._state.subscribe("*", self._heard)
        return self

    def __exit__(self, *exc: Any) -> None:
        self._state.unsubscribe(self._sub)

    def _heard(self, key: str, old_val: Any, new_val: Any, source: Any) -> None:
        if source in _IGNORED_SOURCES or is_cloud_excluded_key(key):
            return
        self.changes.append({
            "key": key,
            "old_value": cloud_state_value(key, old_val),
            "new_value": cloud_state_value(key, new_val),
        })


def _nothing_ran_note(engine: Any, element_id: str, action: str, dispatched: Any) -> dict:
    """Say why an interaction did nothing, when it did nothing.

    ``{"success": true, "state_changes": []}`` is what a working device command
    looks like AND what a button with no binding at all looks like. The
    dispatched records separate those two; the silence that is left is worth a
    sentence, about the element the event actually reached, the event it was
    sent as and the place that event runs (``ui_events.slot_run_by``, the
    dispatch's own answer): a toggle pressed while on is sent as
    ``toggle_off``, which runs a ``do.toggle_off`` binding, else the off_action
    inside the press action; a hold runs a ``do.hold`` binding, else the
    hold_action inside it.
    """
    if dispatched:
        return {}
    element = find_element(getattr(engine, "project", None), element_id)
    if element is None:
        return {
            "note": f"No element '{element_id}' is on any page or in the master "
                    f"elements, so nothing ran."
        }
    slot = slot_run_by(element, action)
    if slot is not None and slot.kind in PRESS_HELD_ACTIONS:
        return {"note": f"{_held_branch(element_id, slot.kind)}, but no action in it ran."}
    if slot is not None:
        return {"note": f"'{element_id}' has a do.{action} binding, but no action in it ran."}
    if action == "toggle_off":
        return {"note": (
            f"'{element_id}' is toggled on, so this press dispatched off_action, and its "
            f"press action has no off_action: nothing ran. Add one to the press action "
            f"to turn it off."
        )}
    run = sorted({s.interaction for s in action_slots(element) if s.kind in ("do", *PRESS_HELD_ACTIONS)})
    has = f" It has: {', '.join(run)}." if run else " It has no do bindings at all."
    return {"note": f"'{element_id}' has nothing bound to {action}.{has}"}


def _held_branch(element_id: str, field: str) -> str:
    """What dispatched the action a press action holds in ``field``."""
    if field == "off_action":
        return f"'{element_id}' is toggled on, so this press dispatched the off_action in its press action"
    return f"'{element_id}' was held, so this dispatched the hold_action in its press action"
