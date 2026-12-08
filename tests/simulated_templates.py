"""What the simulator validator judges of a driver's template text, beside what
the simulator built from the same file sends, for the tests that hold one to
the other.

The validator never runs a handler: it predicts a ``respond:`` template's
reply (``handler_replies.template_reply``) and a ``notifications:`` message
(``notification_checks.rendered``) from the simulated device's starting state,
and says which ``{state.key}`` references stay literal by judging each against
the keys the device holds (``validator_simulator.state_keys``). Here the
simulator answers for real: each template handler is fired by the lines the
driver itself sends (``driver_sends.probed_lines``), on a simulator fresh
from its build, and each notification goes out through the simulator's own
send path. Each comparison is (where, what the validator judges, what the
simulator sends, the references the validator says stay literal, the
references the simulator left, less any a project's own child would fill).
"""

from __future__ import annotations

from typing import Any, NamedTuple

from openavc.drivers.spec import without_null_sections
from openavc.simulator.driver_sends import probed_lines
from openavc.simulator.handler_replies import _reply_templates, template_reply
from openavc.simulator.notification_checks import rendered
from openavc.simulator.template_handler import CAPTURE_TOKEN, STATE_TOKEN, state_ref, unheld_refs
from openavc.simulator.validate import _known_state_keys
from openavc.simulator.validation_result import ValidationResult
from openavc.simulator.validator_simulator import (
    StateKeys,
    built_simulator,
    muted_log,
    simulated,
    state_keys,
)
from openavc.simulator.yaml_auto import YAMLAutoSimulator
from openavc.transport.binary_helpers import received_text


class Compared(NamedTuple):
    where: str
    judged: str
    sent: str
    said_literal: frozenset[str]
    left_literal: frozenset[str]


def compared(definition: dict) -> list[Compared]:
    """Each template reply the driver's own lines draw, and each
    notification message, as the validator judges it and as the simulator
    sends it. Empty for a file whose simulator cannot be built (the
    validator's own error) or that has no ``simulator:`` section."""
    definition = without_null_sections(definition)
    section = definition.get("simulator")
    if not isinstance(section, dict):
        return []
    result = ValidationResult("x", str(definition.get("id")), "yaml")
    simulator = built_simulator(result, definition)
    if simulator is None:
        return []
    device = simulated(section, simulator, definition)
    keys = state_keys(
        _known_state_keys(definition.get("state_variables", {}), device.initial, section),
        simulator,
    )
    with muted_log():
        return [
            *_replies(definition, device, keys),
            *_notifications(definition, device, keys),
        ]


def _fresh(definition: dict) -> YAMLAutoSimulator:
    return YAMLAutoSimulator(str(definition.get("id")), {}, driver_def=definition)


def _replies(definition: dict, device: Any, keys: StateKeys) -> list[Compared]:
    queries = (definition.get("polling") or {}).get("queries") or []
    # Only ever asked which handler a line reaches, which changes nothing in
    # it: a line that draws no reply to compare costs no build of its own.
    probe = _fresh(definition)
    found = []
    for line in probed_lines(definition.get("commands") or {}, queries, definition):
        text = received_text(line.encode()).strip()
        if not _draws_a_judged_reply(probe, device, text):
            continue
        simulator = _fresh(definition)
        _family, handler, match = simulator._first_handler(text)
        sent = simulator._execute_explicit_handler(handler, match)
        found.append(_comparison(
            f"reply to {line!r}", handler.respond, template_reply(handler.respond, device),
            (sent or b"").decode(), keys,
        ))
    return found


def _draws_a_judged_reply(simulator: YAMLAutoSimulator, device: Any, text: str) -> bool:
    """Whether ``text`` reaches a template handler whose reply the validator
    judges: one of the section's own, with a reply, that the validator does
    not say it cannot know."""
    first = simulator._first_handler(text) if text else None
    if first is None or first[0].handlers != "_explicit_handlers":
        return False
    handler = first[1]
    entry = _section_entry(device.handlers, handler)
    if entry is None or not isinstance(handler.respond, str) or not handler.respond:
        return False
    _templates, unknowable = _reply_templates(entry)
    return not (unknowable or CAPTURE_TOKEN.search(handler.respond))


def _section_entry(entries: list, handler: Any) -> dict | None:
    """The ``command_handlers`` entry the simulator built ``handler`` from."""
    for entry in entries:
        if not isinstance(entry, dict) or "handler" in entry:
            continue
        pattern = entry.get("receive") or entry.get("match")
        if f"^{pattern}$" == handler.pattern.pattern and entry.get("respond") == handler.respond:
            return entry
    return None


def _notifications(definition: dict, device: Any, keys: StateKeys) -> list[Compared]:
    notifications = device.section.get("notifications")
    if not isinstance(notifications, dict):
        return []
    state_vars = definition.get("state_variables") or {}
    found = []
    for key, value_map in notifications.items():
        templates = {"*": value_map} if isinstance(value_map, str) else value_map
        if not isinstance(templates, dict):
            continue
        for trigger, template in templates.items():
            value, judged = rendered(device, state_vars, key, str(trigger), str(template))
            found.append(_comparison(
                f"notification {key!r} at {value!r}", str(template), judged,
                _sent_notification(definition, str(template), key, value), keys,
            ))
    return found


def _sent_notification(definition: dict, template: str, key: Any, value: Any) -> str:
    """The message the simulator delivers for ``template`` when ``key``
    takes ``value``, through its own send path."""
    simulator = _fresh(definition)
    delivered: list[str] = []
    simulator._deliver_notification = delivered.append
    simulator._send_notification(template, key, value)
    (message,) = delivered
    return message


def _comparison(where: str, template: str, judged: str, sent: str, keys: StateKeys) -> Compared:
    unseeded = _UnseededChildren(keys)
    left = frozenset(
        m.group(0) for m in STATE_TOKEN.finditer(sent) if state_ref(m.group(1), unseeded) is None
    )
    said = frozenset(unheld_refs(template, keys)) if keys else frozenset()
    return Compared(where, judged, sent, said, left)


class _UnseededChildren:
    """The keys of a child the project may add and the roster does not seed:
    the validator takes them as held, and a simulator with no project leaves
    them as written."""

    def __init__(self, keys: StateKeys):
        self._keys = keys

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and key not in self._keys.keys and self._keys.child_key(key)
