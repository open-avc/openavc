"""
Panel UI-event runtime — turns a touch-panel interaction into system effects.

A peer of the macro engine: where MacroEngine runs an authored step list,
this runs the action list a UI element's ``do.<interaction>`` binding
declares, plus the two-way ``show.value.write_back`` link that lets a
control drive the state key it reflects.

Owned by the engine (``engine.ui_events``), which forwards every panel
event through ``Engine.handle_ui_event``. Reads the live project through
the engine because a reload replaces it wholesale.

THE rule for where a control holds actions and what runs each is here too:
``action_slots`` walks them and the dispatch runs what it hands out
(``slot_run_by``), so a reader that asks it walks what a press can run;
``actions_in_place`` lists them in the order a reader reports them. Which of
those a press on a panel can reach is ``core/press_rule.panel_sends``, by the
press mode.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable

from openavc.core.condition_eval import match_key
from openavc.core.device_manager import failed_command
from openavc.core.event_bus import check_project_emit, emit_page_move, emit_subpage_switch
from openavc.core.macro_text import no_such_macro
from openavc.core.panel_reach import LIVE, Interaction, PanelChoice, PanelOrigin
from openavc.core.picked_color import color_fields
from openavc.core.saved_params import saved_kwargs
from openavc.core.script_engine import ScriptCallError
from openavc.core.state_store import check_authored_write, platform_key_sentence
from openavc.core.value_resolver import resolve_ref
from openavc.core.ws_hub import subpage_frame
from openavc.drivers.command_outcome import outcome_fields
from openavc.ui.matrix_model import destination_for, destination_place, resolve_axis
from openavc.ui.press_settings import action_places
from openavc.utils.background import failure_logger
from openavc.utils.logger import get_logger

if TYPE_CHECKING:
    from openavc.core.engine import Engine

log = get_logger(__name__)


#: Every action name a ``do.<interaction>`` binding can carry.
#:
#: This IS the chain in ``execute_action``, written down -- ``tests/
#: test_ui_events_actions.py`` re-derives it from that chain and fails if the
#: two part company. It is a set rather than a comment because two other things
#: need it: ``ui.page_review`` warns on an action outside it before a panel is
#: ever written, and the ``else`` at the end of the chain says it out loud for
#: the panels nobody reviewed.
#:
#: A name outside this set reaches no branch at all. The panel sends the
#: interaction, the runtime walks the list, and nothing happens -- which is
#: indistinguishable, from the room, from a dead device.
DISPATCHED_ACTIONS = frozenset({
    "device.command", "event.emit", "macro", "script.call", "state.set",
    "ui.navigate", "ui.subpage", "value_map",
})


# --- Where a control holds actions -------------------------------------------
#
# THE places a control holds actions, and what runs each. ``action_slots`` is
# the one walk of them and ``handle`` runs what it hands out, so a reader that
# asks it walks exactly what a press can run: the panel's action-offline mark
# (``ui/action_devices``), the page review, the reference check and the AI's
# simulated press. tests/test_ui_action_slots.py holds the dispatch to it both
# ways, each of those readers to it through its own door, the readers of what
# still names a device, a macro or a page (the delete dialog, a macro delete,
# a page delete) to finding every place it holds, and every other reader's
# copy of a slot name to the table. The Builder's copy of the walk is ``actionSlots`` in
# ``bindingActions.ts`` (its page review, Validate and command list read it),
# and the panel's is ``web/panel/modules/action_slots.js`` (the macro runs'
# claims and busy mark), each over the table ``ui/review_gen`` generates; the
# same test holds those readers to it, run in Node:
#
# - ``do.<interaction>``: a list (or one action) per interaction in
#   ``DISPATCHED_INTERACTIONS``, run by that interaction;
# - a press action's ``PRESS_HELD_ACTIONS`` field, run by its interaction;
# - a matrix destination's ``DESTINATION_ROUTE``, run by a route to it;
# - a ``value_map`` action's ``VALUE_MAP_ENTRIES``: the one the interaction's
#   value picks runs (``execute_action``), and an option holds one action
#   (``option_action``), so one written as a list runs nothing.

#: The interactions the server runs a control's ``do`` lists for, each the
#: name of the list it runs (``api/ws.py`` passes it as the event; one matrix
#: touch arrives as one of the four route kinds, by its flags). ``toggle_off``
#: is a toggle pressed while it is on. It runs a ``do.toggle_off`` list when
#: the control has one; the Builder never writes one, so the lists it authors
#: (``ACTION_SLOTS``) are the other ten.
DISPATCHED_INTERACTIONS = (
    "press", "release", "hold", "toggle_off", "change", "select", "submit",
    "route", "audio_route", "mute_route", "audio_mute_route",
)

#: The actions a press action holds for another interaction, by the field each
#: is written in: a toggle's Off action runs on ``toggle_off``, a Long Press
#: action on ``hold``. Each is read from the first ``do.press`` action that has
#: the field, whatever its value, and only when the control has no ``do`` list
#: of its own for that interaction.
PRESS_HELD_ACTIONS = {"off_action": "toggle_off", "hold_action": "hold"}

#: A matrix destination's own action list. A ``route`` to that destination
#: runs it instead of ``do.route``; an empty one is a destination made inert.
#: The destination is the first whose value matches what the panel sent
#: (``matrix_model.destination_for``), so a later one with the same value is
#: never routed to.
DESTINATION_ROUTE = "route"

#: A ``value_map`` action's one action per value.
VALUE_MAP_ENTRIES = "map"


def option_action(option: Any) -> Mapping[str, Any] | None:
    """THE action a ``value_map`` option holds: the option itself, when it is
    one action, else None. An option runs one action (``execute_action``);
    one written as a list of actions, or as anything else, holds none, so
    choosing it runs nothing. ``action_slots`` hands each option out as its
    one entry, which is an action exactly when this says so. The Builder's
    twin is ``optionAction`` (``bindingActions.ts``), and the AI's check and
    Validate say an option that holds none (``ui/page_structure``)."""
    return option if isinstance(option, Mapping) else None


def option_runs_nothing(key: Any, option: Any) -> str | None:
    """What choosing the option ``key`` does when it is written and holds no
    action (``option_action``), or None when it holds one or none is written."""
    if option is None or option_action(option) is not None:
        return None
    held = "a list of actions, and an option runs one" if isinstance(option, list) else "no action"
    return f"the option '{key}' holds {held}, so choosing it runs nothing"


@dataclass(frozen=True)
class ActionSlot:
    """One place on a control that holds actions (``action_slots``).

    ``kind`` is ``"do"`` for a ``do.<interaction>`` list, else the field the
    slot is written in: a ``PRESS_HELD_ACTIONS`` field, ``DESTINATION_ROUTE``
    or ``VALUE_MAP_ENTRIES``. ``interaction`` runs it. ``entries`` are what it
    holds as written, each with its place in its list (a press list's first
    entry that holds the press's settings alone is not one); ``actions`` are
    the ones a run executes. A slot inside an action names that action's slot
    and place in ``held_by``; a destination's route names the destination; a
    ``value_map`` entry, the value it is for in ``key``.
    """

    kind: str
    interaction: str
    entries: tuple[tuple[int, Any], ...]
    held_by: tuple[ActionSlot, int] | None = None
    destination: Mapping[str, Any] | None = None
    key: Any = None

    @property
    def actions(self) -> list[Mapping[str, Any]]:
        """The entries a run executes, in order: the ones that are actions."""
        return [entry for _, entry in self.entries if isinstance(entry, Mapping)]


def control_field(element: Any, name: str) -> Any:
    """A field of a control, whether it is the project's model or a dict."""
    return element.get(name) if isinstance(element, Mapping) else getattr(element, name, None)


def action_slots(element: Any) -> list[ActionSlot]:
    """THE places ``element`` holds actions, each with what runs it.

    The ``do`` lists in ``DISPATCHED_INTERACTIONS`` order, then the press
    action's held actions, then each matrix destination's own route, then every
    ``value_map``'s entries, wherever the ``value_map`` sits. Only a place a
    run can reach is one: a held action the control's own ``do`` list for its
    interaction stands in front of, or a destination another with the same
    value comes before, is not. ``element`` is the project's model or a dict.
    """
    bindings = control_field(element, "bindings")
    do = bindings.get("do") if isinstance(bindings, Mapping) else None
    do = do if isinstance(do, Mapping) else {}
    slots = [_listed("do", name, do.get(name)) for name in DISPATCHED_INTERACTIONS if do.get(name)]
    slots += _held_slots(do, slots) + _destination_slots(element)
    for slot in slots:  # grows as it goes: a value_map inside a value_map's entry
        slots += _map_slots(slot)
    return slots


def _listed(kind: str, interaction: str, listed: Any, **where: Any) -> ActionSlot:
    """A slot holding a list of actions, or one action written alone."""
    entries = listed if isinstance(listed, list) else [listed]
    return ActionSlot(kind, interaction, tuple(action_places(interaction, entries)), **where)


def _held_slots(do: Mapping[str, Any], slots: list[ActionSlot]) -> list[ActionSlot]:
    """The press action's held actions a run can reach."""
    press = do.get("press")
    entries = press if isinstance(press, list) else [press]
    holder = next((s for s in slots if s.kind == "do" and s.interaction == "press"), None)
    found = []
    for field, interaction in PRESS_HELD_ACTIONS.items():
        place = next((i for i, e in enumerate(entries) if isinstance(e, Mapping) and field in e), None)
        if place is not None and not do.get(interaction):
            held = entries[place][field]
            found.append(ActionSlot(field, interaction, ((0, held),), held_by=(holder, place)))
    return found


def _destination_slots(element: Any) -> list[ActionSlot]:
    """Each matrix destination's own route a route can reach: one on the
    first row its value routes to (``matrix_model.destination_place``)."""
    if control_field(element, "type") != "matrix":
        return []
    rows = resolve_axis(control_field(element, "matrix_config"), "destinations")
    return [
        _listed(DESTINATION_ROUTE, "route", entry[DESTINATION_ROUTE], destination=entry)
        for place, entry in enumerate(rows)
        if isinstance(entry.get(DESTINATION_ROUTE), list)
        and destination_place(rows, entry.get("value")) == place
    ]


def _map_slots(slot: ActionSlot) -> list[ActionSlot]:
    """The entries of each ``value_map`` action ``slot`` holds, by value as
    text: the Builder reads the map out of JSON, where a value that looks like
    a number comes first whatever order it was written in, so the order is
    the text's on both sides. Each option is its slot's one entry, as written,
    so its ``actions`` are what ``option_action`` says it holds."""
    return [
        ActionSlot(VALUE_MAP_ENTRIES, slot.interaction, ((0, inner),), held_by=(slot, place), key=key)
        for place, action in slot.entries
        if isinstance(action, Mapping) and action.get("action") == "value_map"
        and isinstance(action.get(VALUE_MAP_ENTRIES), Mapping)
        for key, inner in sorted(action[VALUE_MAP_ENTRIES].items(), key=lambda item: str(item[0]))
    ]


def actions_in_place(element: Any) -> list[tuple[ActionSlot, int, Mapping[str, Any]]]:
    """Every action ``action_slots`` hands out, each with its slot and its
    place there, in the order a reader lists them: the slots that hold no
    other's in ``action_slots`` order, and after each action the slots it
    holds (a press action's Off and Long Press actions, a ``value_map``'s
    entries), the same way down. What a press list's first entry holds when
    it holds the press's settings alone comes before the entries after it.
    The Builder's twin is ``actionsInPlace`` (``bindingActions.ts``)."""
    slots = action_slots(element)
    held = _held_by_place(slots)
    return [found for slot in slots if slot.held_by is None for found in _in_place(slot, held)]


def _held_by_place(slots: list[ActionSlot]) -> dict[tuple[int, int], list[ActionSlot]]:
    """The slots each action holds, by its slot and its place there."""
    held: dict[tuple[int, int], list[ActionSlot]] = {}
    for slot in (s for s in slots if s.held_by is not None):
        holder, place = slot.held_by
        held.setdefault((id(holder), place), []).append(slot)
    return held


def _in_place(
    slot: ActionSlot, held: dict[tuple[int, int], list[ActionSlot]],
) -> list[tuple[ActionSlot, int, Mapping[str, Any]]]:
    """``slot``'s actions, each followed by what it holds."""
    entries = dict(slot.entries)
    places = sorted(set(entries) | {place for holder, place in held if holder == id(slot)})
    found = []
    for place in places:
        own = entries.get(place)
        found += [(slot, place, own)] if isinstance(own, Mapping) else []
        found += [inner for each in held.get((id(slot), place), []) for inner in _in_place(each, held)]
    return found


def slot_run_by(element: Any, interaction: str, output: Any = None) -> ActionSlot | None:
    """The slot an ``interaction`` on ``element`` runs, or None when it runs
    nothing: a route to a destination with its own route runs that (the panel
    sends the destination's value, ``output``); else the control's ``do`` list
    for the interaction, else the press action's held action for it, which
    ``action_slots`` hands out only when there is no such list."""
    slots = action_slots(element)
    if interaction == "route":
        live = destination_for(control_field(element, "matrix_config"), output)
        own = next((s for s in slots if s.kind == DESTINATION_ROUTE and s.destination == live), None)
        if own is not None:
            return own
    return next(
        (s for s in slots if s.interaction == interaction and s.kind in ("do", *PRESS_HELD_ACTIONS)), None,
    )


def _refused_set(key: str) -> str:
    """What the panel says of a Set Variable action the authored-write rule
    refused (``check_authored_write``): which key, and that nothing was set."""
    if platform_key_sentence(key):
        return f"'{key}' is set by OpenAVC itself, so this control cannot set it."
    return f"This control's value for '{key}' is not a single value, so nothing was set."


def _press_context(element: Any, event_ctx: dict[str, Any]) -> dict[str, Any]:
    """What a macro run from a control can read about the press.

    Reaches the steps as ``$trigger.<field>``, the same namespace a triggered
    macro reads, because a press IS what fired this run and a second namespace
    for the same idea would be two things to learn instead of one.

    ``tag`` is the author's own word for this control (element.tag); ``element``
    is its id, which every control has whether or not anybody tagged it. The
    event tokens ride along unchanged, so ``$trigger.value`` is the same
    already-scaled reading ``$value`` hands a device command on the same press,
    rather than a second, rawer answer to the same question.
    """
    return {
        **event_ctx,
        "tag": getattr(element, "tag", None),
        "element": getattr(element, "id", None),
    }


_log_task_exception = failure_logger(log, "Background task failed")


def find_element(project: Any, element_id: str) -> Any | None:
    """The element an interaction with this id reaches: the first page holding
    it, else the master element with it, else None.

    Pages first, matching the panel's own precedence: a page element wins a
    duplicate id, because that is the one it drew last. The masters count:
    without them the whole cross-page layer -- nav bars, a home button, a
    header status LED -- is inert to anything that comes through here. The
    AI's simulated press resolves a toggle and explains a silence against this
    same answer, so what it reports and what the runtime dispatches are always
    the same element.
    """
    ui = getattr(project, "ui", None) if project else None
    if ui is None:
        return None
    on_pages = (el for page in getattr(ui, "pages", None) or [] for el in page.elements)
    masters = getattr(ui, "master_elements", None) or []
    return next(
        (el for el in itertools.chain(on_pages, masters) if el.id == element_id), None,
    )


#: The display range a slider or fader covers when its Min or Max is blank,
#: the panel's own (``web/panel/modules/level.js``) and the Builder's placeholders.
_LEVEL_DEFAULT_MIN = 0.0
_LEVEL_DEFAULT_MAX = 100.0


def _display_range(element: Any) -> tuple[float, float]:
    """The display range a slider's or fader's travel covers, read the way the
    panel's control reads it: a blank end is the default, and a Min above its
    Max is turned round (the panel draws the control the right way up, so its
    top sends the top of the output range)."""
    low = getattr(element, "min", None)
    high = getattr(element, "max", None)
    low = _LEVEL_DEFAULT_MIN if low is None else low
    high = _LEVEL_DEFAULT_MAX if high is None else high
    return (high, low) if low > high else (low, high)


class UIEventRuntime:
    """Executes the bindings behind panel interactions."""

    def __init__(self, engine: Engine):
        self._engine = engine
        #: (element id, action) pairs already reported -- see _warn_undispatched.
        self._warned_actions: set[tuple[str, str]] = set()

    def forget_undispatched_actions(self) -> None:
        """Report a bad action again after the project is replaced.

        The dedupe below exists to keep one bad binding out of every log line,
        not to say it once for the life of the process. Somebody who reloads a
        project is trying to fix something, and a second silence reads as
        having fixed it.
        """
        self._warned_actions.clear()

    async def handle(
        self, event_type: str, element_id: str, data: dict[str, Any] | None = None,
        run: Interaction = LIVE,
    ) -> list[dict[str, Any]]:
        """
        Handle a UI event from a connected panel.

        Looks up the element's bindings and dispatches the appropriate action.

        Returns what it dispatched, one record per action, in the order they
        ran. It exists for ``simulate_ui_action``, which had no way to tell a
        button that fired from a button that did nothing: a ``device.command``
        writes no state key directly (it goes out the wire and comes back on a
        poll or a push), so watching the state store reported "success, no
        changes" for a working control, and the caller reasonably believed it.

        The WebSocket door reads it too, for the one field a touch does have
        somewhere to put: an ``error`` on a record is a failure this method
        deliberately swallowed to keep the rest of the press running, and the
        panel turns it into a message on the glass.

        A dry run (``run.dry_run``) walks the same resolution and returns the same records
        without any of the effects -- no command on the wire, no state write, no
        macro, no navigation broadcast. It threads through the real path rather
        than re-deriving one, because a preview that resolves differently from
        the thing it previews is worse than no preview. It is off by default:
        the panel is the caller that matters and it always means it.

        ``run.origin`` is the panel the interaction came from, for a Go to
        Page or a Show Sub-page that moves the panel that was pressed, and
        for a macro the press starts (``core/panel_reach``).
        """
        engine = self._engine
        data = data or {}
        dry_run = run.dry_run
        dispatched: list[dict[str, Any]] = []

        # Emit the raw UI event. A dry run emits nothing: scripts and triggers
        # subscribe to these, so the "preview" would drive the room.
        if not dry_run:
            event_name = f"ui.{event_type}.{element_id}"
            await engine.events.emit(event_name, {"element_id": element_id, **data})

        # Find the element and its bindings
        element = find_element(engine.project, element_id)
        if not element:
            return dispatched

        bindings = element.bindings
        show = bindings.get("show") if isinstance(bindings.get("show"), dict) else {}

        # Two-way LINK: a control whose value is bound with write_back drives the
        # state key it reflects (_two_way_key says which). The value source for
        # both a slider/select/text_input ("change") and a list row ("select")
        # is show.value.
        link_key = None if dry_run else self._two_way_key(element, show)
        # change → scale the display value to the element's output range;
        # select → write the tapped item's value as-is (a list has no output
        # range). Value is already a flat primitive (validated at the WS
        # boundary). The panel reads this same key to reflect the control, so
        # the write closes the two-way loop and lets bindings/triggers/macros
        # react to it.
        if link_key and event_type == "change":
            engine.state.set(link_key, self.scale_value_forward(element, data.get("value")), source="ui")
        elif link_key and event_type == "select":
            engine.state.set(link_key, data.get("value"), source="ui")

        # The one place this interaction runs actions from, in order.
        slot = slot_run_by(element, event_type, data.get("output"))
        for action_item in slot.actions if slot else ():
            await self.execute_action(action_item, data, element, dispatched, run)
        return dispatched

    async def execute_action(
        self, action_def: dict[str, Any], data: dict[str, Any],
        element: Any = None, dispatched: list[dict[str, Any]] | None = None,
        run: Interaction = LIVE,
    ) -> None:
        """Execute a single UI binding action.

        ``dispatched`` collects a record per action for a caller that needs to
        know what happened rather than only what changed. Optional because the
        panel does not want one, and None here must stay as cheap as it looks.
        """
        engine = self._engine
        action = action_def.get("action", "")
        dry_run, origin = run.dry_run, run.origin

        def record(**fields: Any) -> None:
            if dispatched is not None:
                dispatched.append({"action": action, **fields})
                if dry_run:
                    # An action that says it would not run says so itself; one
                    # recorded as not run (``ran=False``) would not run either.
                    dispatched[-1].setdefault("would_run", fields.get("ran") is not False)

        # The UI-event tokens a binding can reference. Built once so the
        # device.command and state.set branches resolve them identically: $value
        # is scaled to the element's output range; $input/$output come from
        # matrix route bindings; $mute comes from mute_route / audio_mute_route
        # bindings; $red and the rest are a picked color in its other forms
        # (picked_color.py). Always every key, so they resolve from the event,
        # never from the state store. Any other $var/$device/$system ref falls through
        # to the state store (the same shared resolver the macro engine uses).
        event_ctx = {
            "value": self.scale_value_forward(element, data.get("value")),
            "input": data.get("input"),
            "output": data.get("output"),
            "mute": data.get("mute"),
            **color_fields(data.get("value")),
        }

        if action == "value_map":
            mapped_action = self._picked_option(action_def, data.get("value"), element, record)
            if mapped_action:
                await self.execute_action(mapped_action, data, element, dispatched, run)

        elif action == "macro":
            macro_id = action_def.get("macro", "")
            if macro_id:
                # Asked BEFORE the task, because after it there is nobody to
                # tell. A macro runs in the background so a warm-up sequence
                # cannot block the press, and the refusal a missing macro
                # raises therefore lands in a task nothing is awaiting: the
                # press was recorded as started, the log got an exception, and
                # the room got a button that does nothing and says nothing.
                # Deleting a macro and leaving the button that ran it is the
                # ordinary way to arrive here.
                if not engine.macros.has_macro(macro_id):
                    self._warn_once(
                        element, f"macro:{macro_id}",
                        f"runs the macro '{macro_id}', which is not in this "
                        f"project, so nothing runs when it fires",
                    )
                    record(macro=macro_id, started=False, error=no_such_macro(macro_id))
                    return
                if dry_run:
                    record(macro=macro_id, started=False)
                    return
                # What the press knows about itself, handed to the macro the
                # way a trigger hands over its payload -- so the steps read it
                # as $trigger.tag / $trigger.element. Without it a macro run
                # from a control learned nothing about which control ran it,
                # and an array of buttons that differ only in one value needed
                # one macro each (or a script), while the sibling
                # device.command branch below had resolved $value all along.
                # The panel that was pressed goes with it, for a step that
                # moves that panel alone (core/panel_reach).
                task = asyncio.create_task(
                    engine.macros.execute(macro_id, _press_context(element, event_ctx), panel=origin)
                )
                task.add_done_callback(_log_task_exception)
                record(macro=macro_id, started=True)

        elif action == "device.command":
            device_id = action_def.get("device", "")
            command = action_def.get("command", "")
            params = dict(action_def.get("params", {}))
            # Resolve $-references in each param: the UI-event tokens above
            # ($value scaled, $input/$output/$mute), then any $var/$device/
            # $system ref from the state store.
            for k, v in params.items():
                params[k] = resolve_ref(v, state=engine.state, event_ctx=event_ctx)
            # The record goes back to whoever pressed, the cloud AI's
            # simulated press included: a secret parameter shows as ***.
            shown = engine.devices.params_shown(device_id, command, params)
            if dry_run:
                # The params are resolved above and reported, because that is
                # the half worth previewing: a $value that resolves to None is
                # the mistake, and it is invisible until the command is sent.
                record(device=device_id, command=command, params=shown, sent=False)
                return
            try:
                # A value this action saved on this system is filled in by the
                # send; the record keeps the marker (core/saved_params.py).
                await engine.devices.send_command(
                    device_id, command, params, **saved_kwargs(action_def.get("params")),
                )
                record(device=device_id, command=command, params=shown, sent=True)
            except Exception as exc:  # Catch-all: driver send_command may raise arbitrary errors
                log.exception(f"Binding command failed: {device_id}.{command}")
                # sent and outcome from the failure's own code: a partly done
                # or unconfirmed command reached the device.
                record(
                    device=device_id, command=command, params=shown, **outcome_fields(exc),
                    error=self._command_error(device_id, command, exc),
                )

        elif action == "state.set":
            key = action_def.get("key", "")
            # Support "value_from": "element" to use the element's current value
            if action_def.get("value_from") == "element":
                value = data.get("value")
            else:
                # Resolve a $-reference in the literal value, with the same
                # event context as device.command — so $value works in a
                # state.set value and $var/$device/$system refs resolve like the
                # macro state.set, not pass through as a literal "$..." string.
                value = resolve_ref(
                    action_def.get("value"), state=engine.state, event_ctx=event_ctx
                )
            # The rule a script and a macro's Set Variable are held to: not a
            # key OpenAVC owns, and one value. The Builder writes neither; a
            # hand-edited, imported or AI-written binding can, and its press
            # goes on with its other actions. The log has the rule's sentence,
            # the panel a short one of its own.
            refused = check_authored_write(key, value)
            if refused:
                self._warn_once(element, f"state.set:{key}", f"sets '{key}', which is refused: {refused}")
                record(key=key, value=value, ran=False, error=_refused_set(key))
                return
            if not dry_run:
                engine.state.set(key, value, source="ui")
            record(key=key, value=value)

        elif action == "ui.navigate":
            await self._navigate(action_def, record, dry_run=dry_run, origin=origin)

        elif action == "ui.subpage":
            await self._show_subpage(action_def, record, dry_run=dry_run, origin=origin)

        elif action == "script.call":
            # Calls the function. It used to emit `script.call.<name>` and
            # nothing subscribed it to the function of that name, so a control
            # naming one ran it only if the script had also written
            # `@on_event("script.call.<name>")` -- a spelling no document
            # mentions. The Builder offered every function in every script, so
            # picking one off that list produced a dead button.
            func_name = action_def.get("function", "")
            # Which script, where the name is not unique. Written by the
            # Builder, which knows it; absent on anything hand-authored, and
            # then the name has to stand alone.
            script_id = str(action_def.get("script", "") or "")
            params = dict(action_def.get("params", {}))
            for k, v in params.items():
                params[k] = resolve_ref(v, state=engine.state, event_ctx=event_ctx)
            if func_name:
                if dry_run:
                    # Same half worth previewing as device.command: what the
                    # arguments RESOLVE to. A $value that resolves to None is
                    # the mistake, and it is invisible until the press.
                    record(function=func_name, params=params, called=False)
                    return
                if engine.scripts is None:
                    record(
                        function=func_name, params=params, called=False,
                        error=f"No script function named '{func_name}'.",
                    )
                    return
                try:
                    await engine.scripts.call_function(func_name, params, script_id)
                    record(function=func_name, params=params, called=True)
                except ScriptCallError as exc:
                    # Caught, not raised: the rest of the press still runs, the
                    # same way a device.command that never reached its device
                    # does. The sentence rides the record to the glass.
                    log.warning(f"Binding script call failed: {func_name}: {exc}")
                    record(
                        function=func_name, params=params, called=False,
                        error=self._script_call_error(exc),
                    )

        elif action == "event.emit":
            await self._emit_action(action_def, event_ctx, element, record, dry_run=dry_run)

        else:
            # Everything above is a name this runtime knows. Anything else used
            # to fall off the end of the chain in silence -- a retired spelling,
            # a typo, or a macro step name written where a binding action goes.
            #
            # Recorded as well as logged, because `dispatched` is what
            # simulate_ui_action shows the AI when it verifies its own write,
            # and an empty list is what a control with NO binding returns --
            # the exact ambiguity that tool was built to remove. No `error`
            # field on purpose: the WS door turns one of those into a message
            # on the panel, and a room full of people cannot act on the name of
            # an action.
            record(ran=False)
            self._warn_undispatched(action, element)

    async def _navigate(
        self, action_def: dict[str, Any], record: Callable[..., None], *, dry_run: bool,
        origin: PanelOrigin | None,
    ) -> None:
        """A control's ``ui.navigate``: the panels it names move to the page
        (``panels``, every one by default; ``core/panel_reach``). One spelling
        on purpose: the macro step, the WS frame and this binding action are
        all ``ui.navigate``, so the same move is written the same way wherever
        it is authored. A control surface's deck-page action is a different
        thing living in plugin config -- it moves the deck's own pages by
        index, never a panel page -- and keeps its own ``navigate`` name."""
        page_id = action_def.get("page", "")
        if not page_id:
            return
        choice = PanelChoice.of(action_def)
        if not dry_run:
            await emit_page_move(self._engine.events, page_id, self._engine.project)
            await self._move({"type": "ui.navigate", "page_id": page_id}, choice, origin)
        record(page=page_id, **choice.described())

    async def _show_subpage(
        self, action_def: dict[str, Any], record: Callable[..., None], *, dry_run: bool,
        origin: PanelOrigin | None,
    ) -> None:
        """A control's ``ui.subpage``: a Sub-page Container shows another
        sub-page on the panels it names, as ``ui.navigate`` moves them. The
        binding action, the macro step and the WS frame share the one
        spelling."""
        container_id = action_def.get("container", "")
        subpage_id = action_def.get("page", "")
        if not (container_id and subpage_id):
            return
        choice = PanelChoice.of(action_def)
        if not dry_run:
            await emit_subpage_switch(self._engine.events, container_id, subpage_id)
            await self._move(subpage_frame(container_id, subpage_id), choice, origin)
        record(container=container_id, page=subpage_id, **choice.described())

    async def _move(self, message: dict[str, Any], choice: PanelChoice, origin: PanelOrigin | None) -> None:
        """The engine's broadcast for every panel, else the ones
        ``core/panel_reach`` picks."""
        if choice.everyone:
            await self._engine.broadcast_ws(message)
        else:
            await self._engine.move_panels(message, choice, origin)

    async def _emit_action(
        self, action_def: dict[str, Any], event_ctx: dict[str, Any], element: Any,
        record: Callable[..., None], *, dry_run: bool,
    ) -> None:
        """A control's ``event.emit``: the macro step, reachable from a control.

        The event NAME comes from the project rather than the panel, so this
        grants a panel exactly the authority running a macro already did --
        and it reaches the two things a script call cannot: a trigger, and a
        plugin. The platform's own names are refused
        (``core/event_bus.check_project_emit``): sent, one would tell every
        Startup trigger, or the cloud's alert monitor, something that did not
        happen. A refusal is recorded for the AI's simulated press and logged
        once, with no ``error`` field for the same reason as an action nothing
        dispatches: the room cannot act on it. The UI Builder's page check
        marks the control.
        """
        event_name = action_def.get("event", "")
        payload = dict(action_def.get("payload") or {})
        for k, v in payload.items():
            payload[k] = resolve_ref(v, state=self._engine.state, event_ctx=event_ctx)
        refused = check_project_emit(event_name)
        if refused:
            record(
                event=event_name, payload=payload, emitted=False, refused=refused,
                **({"would_run": False} if dry_run else {}),
            )
            self._warn_once(element, f"refused:{event_name}", f"has an Emit Event action that is refused. {refused}")
            return
        if not event_name:
            return
        if not dry_run:
            await self._engine.events.emit(event_name, payload)
        record(event=event_name, payload=payload)

    def _picked_option(
        self, action_def: dict[str, Any], sent: Any, element: Any, record: Callable[..., None],
    ) -> Mapping[str, Any] | None:
        """The action a ``value_map`` (a select's per-option actions) runs for
        the value ``sent``: the one action the option it picks holds
        (``option_action``), or None. The key is picked the way every authored
        map is (``condition_eval.match_key``): the exact key, then one apart
        from case, then one the value equals as a boolean or number. A value
        that matches no entry is the quiet failure this binding shape invites,
        so ``record`` says either way. An option that holds no action is
        recorded as not run, with why, for the AI's simulated press, and logged
        once; no ``error`` field, for the same reason as an action nothing
        dispatches: the WS door puts one on the panel, and the room cannot act
        on it. Validate and the AI's check mark the control."""
        element_value = "" if sent is None else str(sent)
        action_map = action_def.get("map", {})
        key = match_key(action_map, sent) if isinstance(action_map, dict) else None
        option = action_map.get(key) if key is not None else None
        runs_nothing = option_runs_nothing(key, option)
        if runs_nothing is not None:
            self._warn_once(element, f"option:{key}", f"has a select action where {runs_nothing}")
            record(value=element_value, matched=True, ran=False, refused=runs_nothing)
            return None
        mapped_action = option_action(option)
        record(value=element_value, matched=bool(mapped_action))
        return mapped_action

    def _two_way_key(self, element: Any, show: Mapping[str, Any]) -> str | None:
        """The key a control's two-way value writes, or None. Only writable
        keys round-trip: a device.* value is read-only and is driven by a
        device.command with $value (a write to it is overwritten at the next
        poll), and a key OpenAVC sets is refused as the control's Set Variable
        refuses it. Both guards are against a hand-edited or AI-written
        write_back; the Builder offers neither."""
        binding = show.get("value") if isinstance(show.get("value"), dict) else None
        key = binding.get("key", "") if binding and binding.get("write_back") else ""
        if not key or key.startswith("device."):
            return None
        refused = platform_key_sentence(key)
        if refused:
            self._warn_once(element, f"write_back:{key}", f"writes its value to '{key}', which is refused: {refused}")
            return None
        return key

    def _warn_once(self, element: Any, key: str, what: str) -> bool:
        """Say something about one element's binding, once.

        Deduped per (element, key) rather than per press, because a bad binding
        on a slider fires on every tick of a drag and a real signal buried in
        log spam is not a signal. Not deduped per key alone: the same mistake
        on two elements is two things to go and fix. Cleared when the project
        is replaced -- see forget_undispatched_actions.
        """
        el_id = str(getattr(element, "id", "") or "?")
        if (el_id, key) in self._warned_actions:
            return False
        self._warned_actions.add((el_id, key))
        log.warning(f"UI element '{el_id}' {what}")
        return True

    def _warn_undispatched(self, action: str, element: Any) -> None:
        """Say, once, that a binding names something nothing runs.

        The write door (``ui.page_review``) catches these when the AI or the
        Builder authors one. This catches the other population: a hand-edited
        ``.avc``, and a project written against a different version. Neither
        passes a door, and from the room both look like a broken device.
        """
        usable = ", ".join(sorted(DISPATCHED_ACTIONS))
        if not action:
            self._warn_once(
                element, action,
                f"has a binding entry with no action, so nothing runs when it "
                f"fires. Valid actions: {usable}",
            )
        else:
            self._warn_once(
                element, action,
                f"has the binding action '{action}', which nothing dispatches, "
                f"so nothing runs when it fires. Valid actions: {usable}",
            )

    def _command_error(self, device_id: str, command: str, exc: Exception) -> str:
        """Why the command did not go out, in words somebody can act on.

        Translated here because here is the last place the exception exists.
        The action list carries on past a failure on purpose -- one dead device
        must not stop the rest of a press -- so what gets written down is all
        anyone downstream will ever have, and ``str(exc)`` is not enough for
        that: a bare ``TimeoutError`` stringifies to the empty string, and a
        panel would put nothing at all on the glass, while a driver's own
        exception text was never written for the room at all.

        The panel's half of the one rule every command door answers with
        (``describe_command_failure``), so the same failure reads the same way
        whichever door it came through. The import is deferred to keep the
        module free of API imports at load time, matching how the project
        loader reaches for its save-error twin.
        """
        from openavc.api.error_messages import describe_command_failure

        engine = self._engine
        return describe_command_failure(
            exc, device_id, command, state=engine.state, project=engine.project,
            driver=engine.devices.get_driver(device_id),
        ).panel

    def _script_call_error(self, exc: ScriptCallError) -> str:
        """Why the script the control named did not do its job.

        A script call that died on a dead device is the same failure as
        pressing a button wired straight to that device, and the room must not
        be told it twice in two different ways -- so where the failure names a
        device, it reads exactly as ``device.command`` would: the device's own
        name, and what to check. What is dropped in that case is the function
        name, which belongs to whoever wrote the script rather than to whoever
        is standing at the panel; it is still on the record, in the log, and in
        the ``script.error`` event the IDE shows.

        A command the function sent through ``devices.send`` raises with its
        whole failure already worded (``carried_command_failure``), so the
        room gets that failure's half and the device's log is not written
        twice. Otherwise a command the driver failed is marked with its device
        and command by the device manager (``failed_command``), so it reads as
        a press on that command does, and a refusal the device manager raised
        before sending carries only the device's id.

        Anything else -- a name that does not exist, two scripts defining it,
        arguments that do not fit, a mistake inside the function, the author's
        own ``PanelMessage`` -- keeps the sentence ``ScriptCallError`` already
        carries, because there is no device in it to name.
        """
        from openavc.api.error_messages import carried_command_failure

        cause = exc.__cause__
        carried = carried_command_failure(cause)
        if carried is not None:
            return carried.panel
        sent = failed_command(cause)
        if sent is not None:
            return self._command_error(sent[0], sent[1], cause)
        device_id = getattr(cause, "device_id", "")
        if device_id:
            return self._command_error(str(device_id), "", cause)
        return str(exc)

    @staticmethod
    def scale_value_forward(element: Any, raw_value: Any) -> Any:
        """Scale a slider's or fader's display value to its device value.

        Stretched from the display range onto output_min..output_max, or held
        inside the output range (the dead space, and an output range of one
        value, which nothing can be stretched over). A reversed output range
        is stretched backwards, and turned round where the value is held
        inside it. A blank end of the output
        range is the control's own Min or Max (the Builder's "Same as Min");
        with both blank the value goes as it is. A display range of one
        value sends the bottom of the output range. The panel reads the same
        rule backwards to draw the device's reading (``LevelScale`` in
        ``web/panel/modules/level.js``); the two are held to one corpus,
        ``tests/fixtures/level_scale_cases.json``.
        """
        if raw_value is None or element is None:
            return raw_value
        output_min = getattr(element, "output_min", None)
        output_max = getattr(element, "output_max", None)
        if output_min is None and output_max is None:
            return raw_value
        display_min, display_max = _display_range(element)
        output_min = display_min if output_min is None else output_min
        output_max = display_max if output_max is None else output_max

        val = float(raw_value)
        if getattr(element, "scale_to_full", None) is False or output_min == output_max:
            result = sorted((output_min, val, output_max))[1]  # the middle one, whichever end is larger
        else:
            display_range = display_max - display_min
            frac = (val - display_min) / display_range if display_range else 0.0
            result = output_min + frac * (output_max - output_min)

        # Kill floating-point noise from the division so an identity/whole-number
        # scale returns 26.0, not 25.9999996. Then, if the control steps in whole
        # numbers over a whole-number output range and the result is whole, hand
        # back an int — so an untyped command param renders "26", not "26.0".
        # (A param declared type: integer coerces regardless, but this keeps the
        # value clean for drivers that declare nothing.)
        result = round(result, 9)
        step = getattr(element, "step", None)
        whole_control = (
            (step is None or (isinstance(step, (int, float)) and float(step).is_integer()))
            and float(output_min).is_integer()
            and float(output_max).is_integer()
        )
        if whole_control and result == int(result):
            return int(result)
        return result

