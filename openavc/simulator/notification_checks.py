"""Whether a ``simulator.notifications:`` message reaches the driver and is
read: the simulator validator's ``notifications`` check.

A ``notifications:`` entry maps a state key to the message the simulator pushes
when that key changes: one template for any value, or one per value. This reads
the section's shape, each key and value key, and each ``{state.key}`` a
template names, judged with ``template_handler.state_ref`` against the keys the
simulated device holds; then renders each template with the simulator's own
renderer (``push_channels.render_notice``) at a sample value, from the
simulator's starting state and in the device's own numbers, as the simulator
sends it, and asks the driver's response rules, as the runtime selects them,
whether they read the message as pushed data
(``reply_reading.ReplyRules.reads_pushed``). A template the renderer leaves a
placeholder in is passed over: its message cannot be known here.

Whether a message can reach the driver at all is the simulator's own rule: a
transport whose simulator pushes on its control link, or a ``push:`` block of a
type the simulator sends on (``push_channels.declared_push``) whose target
comes to something with the driver's default settings filled in
(``push_channels.push_target``, which the simulator opens its channel from).
The "has no effect" warning names the types in words, so a new one is added to
its sentence.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Container
from typing import Any

from openavc.drivers.compiled_protocol import state_var_default
from openavc.drivers.declared_names import declared_enum_values
from openavc.drivers.spec import is_value_type, transport_has
from openavc.drivers.transport_choice import declared_transport
from openavc.simulator.driver_sends import effective_config
from openavc.simulator.push_channels import Notice, declared_push, push_target, render_notice
from openavc.simulator.reply_reading import ReplyRules
from openavc.simulator.send_templates import as_it_arrives
from openavc.simulator.template_handler import STATE_TOKEN, InWire, unheld_refs, value_as_it_is
from openavc.simulator.validation_result import ValidationResult
from openavc.simulator.validator_simulator import Simulated


def _default_for_type(var_def: dict) -> Any:
    """The value a state variable the initial state leaves out starts at: the
    simulator's own seed, so a template is rendered with a value the
    simulator would produce. A type the contract does not know (its check
    names it) is rendered as text."""
    if not is_value_type(var_def.get("type") if isinstance(var_def, dict) else None):
        return ""
    return state_var_default(var_def)


def check_notifications(
    result: ValidationResult, simulated: Simulated, driver_def: dict, known_keys: Container[str],
) -> None:
    """Validate the notifications: section (unsolicited push messages).

    Catches notification keys that aren't state keys (never fires), boolean
    value keys that can't match (lookup uses lowercase 'true'/'false'),
    {value} templates on boolean variables (emit Python's 'True'/'False'),
    {state.X} references to keys the device does not hold (left literal),
    and templates whose output no driver response rule reads. ``simulated``
    is the driver's ``simulator:`` section and the simulated device: the
    state it starts in, which a rule's ``only_when:`` gate is judged against
    and a template is rendered from (with no state, every gate is open and
    the section's seeds are the state), and its conversion to the device's
    own numbers.
    """
    notifications = simulated.section.get("notifications")
    if notifications is None:
        return
    if not isinstance(notifications, dict):
        result.error("notifications", "simulator.notifications must be a mapping")
        return
    if not notifications:
        return

    config = effective_config(driver_def)
    unsent = _why_unsent(driver_def, declared_transport(driver_def), config)
    if unsent:
        result.warning("notifications", unsent)

    check = _NotificationCheck(
        result=result,
        state_vars=driver_def.get("state_variables", {}),
        simulated=simulated,
        known_keys=known_keys,
        rules=ReplyRules.of(driver_def, config, simulated.starting_state),
    )
    for key, value_map in notifications.items():
        check.entry(key, value_map)


def _off_its_session(push: dict, transport: Any) -> bool:
    """An event stream rides the control session, so it needs HTTP."""
    return push["type"] == "sse" and transport != "http"


def _why_unsent(driver_def: dict, transport: Any, config: dict) -> str | None:
    """Why the simulator sends no ``notifications:`` message, or nothing when
    it does: on its control link, or on the channel the ``push:`` block
    opens."""
    if transport_has(transport, "control_link_push"):
        return None
    push = declared_push(driver_def)
    if push is None or _off_its_session(push, transport):
        return (
            f"notifications: has no effect for transport '{transport}'. Only "
            f"TCP, serial and UDP simulators push notification messages on "
            f"the control link (unless the driver declares a multicast, SSE, "
            f"TCP dial-back, HTTP-listener or UDP-listener push: block)"
        )
    named = " and ".join(
        f"{field} {push.get(field)!r}"
        for field, value in push_target(push, config).items() if not value
    )
    return named and (
        f"notifications: has no effect with the driver's default settings: the "
        f"push: block's {named} {_NOT_A_TARGET[push['type']]}, so a simulated "
        f"device sends no notification until its own settings give it one"
    )


# What a push: block's field did not come to, for the warning above.
_NOT_A_TARGET = {
    "multicast": "does not come to a multicast group and port",
    "sse": "does not come to a path starting with '/'",
    "udp_listener": "does not come to a port from 1 to 65535",
}


def _is_boolean_word(value: Any) -> bool:
    """The lookup's 'true' / 'false', which a boolean renders as the runtime's bool."""
    return isinstance(value, str) and value in ("true", "false")


# A placeholder the renderer left in a message, which cannot be validated
# statically: a ``{state.key}`` the device does not hold at the start
# (template_handler.STATE_TOKEN), or any other ``{name}``. It follows the
# placeholders the simulator's renderer (push_channels.render_notice)
# fills and leaves as written, so a new placeholder form there is one here
# too. A brace followed by a quote is JSON, not a placeholder, so a rendered
# JSON notification is still read below.
_UNRESOLVED_PLACEHOLDER = re.compile(r"\{[a-zA-Z_][\w.]*(:[^}]*)?\}")


def _left_a_placeholder(message: str) -> bool:
    return bool(STATE_TOKEN.search(message) or _UNRESOLVED_PLACEHOLDER.search(message))


@dataclasses.dataclass
class _NotificationCheck:
    """One ``notifications:`` section's entries: each key and its value map,
    each template's value key, and whether the driver reads the message a
    template renders."""

    result: ValidationResult
    state_vars: dict
    simulated: Simulated
    known_keys: Container[str]
    rules: ReplyRules

    def entry(self, key: Any, value_map: Any) -> None:
        """One state key's notification: a template string (for any value)
        or a value -> template mapping."""
        if self.known_keys and key not in self.known_keys:
            self.result.warning(
                "notifications",
                f"notification key '{key}' is not a state variable or "
                f"initial_state key, so it only fires if a handler writes that key"
            )

        var_type = self.state_vars.get(key, {}).get("type", "string")

        if isinstance(value_map, str):
            value_map = {"*": value_map}
        elif not isinstance(value_map, dict):
            self.result.error(
                "notifications",
                f"notification '{key}' must be a template string or a "
                f"value → template mapping, got: {value_map!r}"
            )
            return

        for trigger_value, template in value_map.items():
            self._template(key, var_type, str(trigger_value), str(template))

    def _template(self, key: Any, var_type: Any, trigger: str, template: str) -> None:
        """One template, under the value key that selects it (``*`` for any)."""
        self._value_key(key, var_type, trigger)
        self._state_refs(key, template)
        if var_type == "boolean" and "{value}" in template:
            self.result.error(
                "notifications",
                f"notification '{key}' template uses {{value}} but '{key}' is "
                f"boolean, and Python's str(True) produces 'True' not 'true'. Use "
                f"per-value templates ('true': ..., 'false': ...) instead."
            )
            return
        if self.rules.any:
            self._round_trip(key, trigger, template)

    def _value_key(self, key: Any, var_type: Any, trigger: str) -> None:
        """A value key the lookup can never select."""
        if var_type == "boolean" and trigger not in ("true", "false", "*"):
            self.result.error(
                "notifications",
                f"notification '{key}' value key {trigger!r} never matches. "
                f"Boolean lookups use lowercase 'true'/'false' (quote the keys "
                f"in YAML so they stay strings)"
            )
        if var_type == "enum" and trigger != "*":
            valid = declared_enum_values(self.state_vars[key]) or []
            if valid and trigger not in valid:
                self.result.warning(
                    "notifications",
                    f"notification '{key}' value key {trigger!r} is not one of "
                    f"the enum values {valid}"
                )

    def _state_refs(self, key: Any, template: str) -> None:
        """Each ``{state.X}`` naming a key the device does not hold, which
        the simulator leaves in the message as written."""
        if not self.known_keys:
            return
        for token in unheld_refs(template, self.known_keys):
            self.result.warning(
                "notifications",
                f"notification '{key}' template {template!r} references "
                f"{token} which is not a state key, so the "
                f"placeholder stays literal at runtime"
            )

    def _round_trip(self, key: Any, trigger: str, template: str) -> None:
        """Render the template as the simulator sends it (``rendered``) and
        warn when no response rule reads the message."""
        _sample, message = rendered(self.simulated, self.state_vars, key, trigger, template)
        if _left_a_placeholder(message):
            return
        # A template wrapped in CR/LF (dial-back containers embed the payload
        # as "\r\n<response>\r\n") or ending in the driver's own ">" is
        # read the way the runtime dispatches pushed data.
        if not self.rules.reads_pushed(message):
            self.result.warning(
                "notifications",
                f"notification '{key}' emits {message!r}, which no driver "
                f"response rule reads, so the driver will ignore it"
            )


def sample_value(simulated: Simulated, state_vars: dict, key: Any, trigger: str) -> Any:
    """The value a template is rendered with: under ``*``, the value the
    simulated device starts with (or the type's starting value); else the
    value key, a boolean's 'true'/'false' as the runtime's bool."""
    state = simulated.state
    var_def = state_vars.get(key, {})
    if trigger != "*":
        value: Any = trigger
    elif key in state:
        value = state[key]
    else:
        value = _default_for_type(var_def)
    if var_def.get("type") == "boolean" and _is_boolean_word(value):
        return value == "true"
    return value


def rendered(
    simulated: Simulated, state_vars: dict, key: Any, trigger: str, template: str,
) -> tuple[Any, str]:
    """The value ``template`` is judged at, and the message the simulator
    sends for it: rendered by the simulator's own renderer, from its starting
    state and in the device's own numbers, so a format spec ({value:d} on a
    boolean) and a scaled value are read the way they will emit, its escapes
    as the bytes they name unless its channel carries text."""
    value = sample_value(simulated, state_vars, key, trigger)
    to_wire, as_text = simulated.to_wire, simulated.notices_are_text
    message = render_notice(
        Notice(template, key, to_wire(key, value)), InWire(simulated.state, to_wire),
        str if as_text else value_as_it_is,
    )
    return value, message if as_text else as_it_arrives(message)
