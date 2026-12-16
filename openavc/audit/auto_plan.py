"""The audit's own pass over a driver's commands: which it sends next, with what, and how it goes back.

A person running an audit tries few commands, and a report that tried few says little. The pass
(``audit/auto_pass.py``) sends the ones the audit can both check and put back, one at a time, through
the same Send a pressed command takes. This module is its plan, read again before every send from the
device as it reports itself then. It sends nothing.

**Which commands.** One that declares what it sets (``sets``), or the route command of a routing plane
the driver declares in its ``routing:`` block (never a guessed plane: a command shaped like a route can
copy settings between channels). Never a status query (Run all status queries sends those), one that
asks first (a confirmation, a restart, a file), one that puts the device to sleep (``sleeps_device``:
its control port closes, so nothing could put it back), one that takes a secret value, or one that
needs a value the audit does not choose. The suggested commands go first, then the rest in the driver's order.

**Its values.** A value the device does not have now: another option of an enum or of a picker
(``options_state``), the other state of a flag, or one step from a number's current value (never a
bound, never an arbitrary figure: the audited device can be an amplifier). A command addressed to a
child goes to the first child of that type the driver registered. A parameter the command does not
vary keeps its default, or is left out when it is optional.

**Putting it back.** What each declared variable read before the send is put back by a send that
declares exactly those variables, each to the value it read: the same command with the other value
(exactly one of its choices may read as the old value, so a device that reports a label never picks
the wrong one), else another command (Power Off after Power On). A route goes back to the input the
destination had. A command with no way back is not sent. A variable already changing on its own, or
one the device has not reported, cannot be checked, so its command is not sent either.

Each command not sent is a :class:`NotTried` with why, in words the wizard and the report show as
they are.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from openavc.audit.changes import state_label
from openavc.audit.command_catalog import secret_params
from openavc.core.device_sleep import wake_command_of
from openavc.audit.driver_reading import AuditedDriver
from openavc.audit.effects import declared_effects, effect_holds
from openavc.audit.setting_reading import settings_by_variable
from openavc.drivers.spec import NUMERIC_TYPES, bare_placeholder

ASKS_FIRST = "Needs a confirmation, a restart or a file first."
SECRET = "Needs a secret value."
SLEEPS = "Puts the device to sleep, off the network."
SAYS_NOTHING = "Nothing is declared about what it changes, so it cannot be checked."
NEEDS_VALUE = "Needs a value for {param}, which is not chosen automatically."
NO_CHILD = "No {child} is registered yet."
NOT_REPORTED = "{label} has not been reported yet."
MOVING = "{label} was already changing."
ALREADY = "Already set, with no other value to try."
NO_WAY_BACK = "{label} cannot be put back."
ROUTE_NO_SOURCE = "No input is named for the route."


@dataclass(frozen=True)
class Send:
    """One command as the pass sends it: its values, and what the device should read after
    (each as ``effects.declared_effects`` words it). ``route``: the command declares no ``sets``,
    so what it should read rides on the trial."""

    command: str
    label: str
    params: dict[str, Any]
    expects: tuple[dict[str, Any], ...]
    route: bool = False

    def keys(self) -> set[str]:
        return {e["state_key"] for e in self.expects}


@dataclass(frozen=True)
class Step:
    """A command to try, the send that puts it back, and what its variables read before."""

    send: Send
    back: Send
    before: dict[str, Any]


@dataclass(frozen=True)
class NotTried:
    command: str
    label: str
    why: str

    def to_dict(self) -> dict[str, str]:
        return {"command": self.command, "label": self.label, "why": self.why}


@dataclass
class Device:
    """What the plan reads: the command list (``command_catalog``), the device's status values now,
    the driver, its registered children (child type -> local ids, in order), the routing planes it
    declares (``matrix_inference.propose_matrices``, declared only) and the keys already changing on
    their own."""

    catalog: list[dict[str, Any]]
    state: dict[str, Any]
    driver: AuditedDriver
    children: dict[str, list[Any]] = field(default_factory=dict)
    routes: list[dict[str, Any]] = field(default_factory=list)
    moving: set[str] = field(default_factory=set)

    @cached_property
    def _settings(self) -> dict[str, Any]:
        return settings_by_variable(self.driver.info)

    def label(self, key: str) -> str:
        return state_label(self.driver.info, key)

    def holds(self, key: str, expected: Any, actual: Any) -> bool:
        return effect_holds(expected, actual, self._settings.get(key))

    def sleeps(self, command: str) -> bool:
        """Does ``command`` put the device to sleep (``sleeps_device``), closing its control port?"""
        commands = self.driver.info.get("commands")
        return wake_command_of(commands if isinstance(commands, dict) else {}, command) is not None


def plan(device: Device, done: set[str]) -> tuple[Step | None, list[NotTried]]:
    """The next command to try (None when none is left) and every command not tried, with why.
    ``done``: the commands the pass has already sent, a put-back's included. A command put back by
    another command (Power On, by Power Off) goes after every command put back by itself: a device
    that refuses the way back for a while (a projector warming up) stops the pass, and should stop
    it last."""
    steps, skipped = _survey(device, done)
    own = [s for s in steps if s.back.command == s.send.command]
    return (own or steps or [None])[0], skipped


def preview(device: Device) -> tuple[int, list[NotTried]]:
    """How many commands the pass could try on the device as it reads now, each on its own, and
    why each other one could not be."""
    steps, skipped = _survey(device, set())
    return len(steps), skipped


def count(device: Device) -> int:
    return preview(device)[0]


def _survey(device: Device, done: set[str]) -> tuple[list[Step], list[NotTried]]:
    """Each command not yet ``done`` (status queries aside) planned once: the ones that can be
    tried, and the rest with why."""
    routes = {r["command"]: r for r in device.routes if r.get("command")}
    steps, skipped = [], []
    for entry in _in_order(device.catalog):
        if entry["name"] in done or entry.get("query"):
            continue
        found = _plan_one(entry, routes.get(entry["name"]), device)
        (steps if isinstance(found, Step) else skipped).append(found)
    return steps, skipped


def _in_order(catalog: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in catalog if e.get("suggested")] + [e for e in catalog if not e.get("suggested")]


def _plan_one(entry: dict[str, Any], route: dict[str, Any] | None, device: Device) -> Step | NotTried:
    why = _refusal(entry, device)
    if why is None and route is not None:
        return _route_step(entry, route, device)
    if why is None and not entry.get("sets"):
        why = SAYS_NOTHING
    if why is not None:
        return _not_tried(entry, why)
    return _sets_step(entry, device)


def _not_tried(entry: dict[str, Any], why: str) -> NotTried:
    return NotTried(entry["name"], str(entry.get("label") or entry["name"]), why)


def _refusal(entry: dict[str, Any], device: Device) -> str | None:
    if any((entry.get("asks_first"), entry.get("takes_file"), entry.get("returns_file"))):
        return ASKS_FIRST
    if device.sleeps(entry["name"]):
        return SLEEPS
    if secret_params(entry):
        return SECRET
    return None


def _plannable(entry: dict[str, Any], device: Device) -> bool:
    """A command the pass may send: not a status query, nothing asked first, and a declared ``sets``."""
    return not entry.get("query") and _refusal(entry, device) is None and bool(entry.get("sets"))


# -- a command that declares what it sets ----------------------------------------------------------

def _sets_step(entry: dict[str, Any], device: Device) -> Step | NotTried:
    choices = _choices(entry, device)
    if isinstance(choices, str):
        return _not_tried(entry, choices)
    found = _first_try(entry, choices, device)
    if isinstance(found, str):
        return _not_tried(entry, found)
    tried, before = found
    back = _way_back(entry, before, device)
    if back is None:
        return _not_tried(entry, NO_WAY_BACK.format(label=_labels(before, device)))
    return Step(tried, back, before)


def _first_try(entry: dict[str, Any], choices: "_Choices", device: Device) -> tuple[Send, dict[str, Any]] | str:
    """The first send that changes what the device reads now, with what it reads before; or why none."""
    sends = [s for s in (_send(entry, params, device) for params in choices.candidates()) if _filled(s)]
    if not sends:
        return ALREADY
    why = _unreadable(sends[0].keys(), device)
    if why is not None:
        return why
    before = {key: device.state.get(key) for key in sends[0].keys()}
    tries = [s for s in sends if not _reads(s, before, device)]
    return (tries[0], before) if tries else ALREADY


def _filled(send: Send) -> bool:
    """It declares something it sets, and every value it sets was given."""
    return bool(send.expects) and all(e["has_value"] for e in send.expects)


def _unreadable(keys: set[str], device: Device) -> str | None:
    """Why these variables cannot be checked: one the device has not reported, or one already
    changing on its own."""
    for key in sorted(keys):
        if device.state.get(key) is None:
            return NOT_REPORTED.format(label=device.label(key))
        if key in device.moving:
            return MOVING.format(label=device.label(key))
    return None


def _reads(send: Send, values: Mapping[str, Any], device: Device) -> bool:
    """Does every variable ``send`` sets already read what it would set it to?"""
    return all(device.holds(e["state_key"], e["expected"], values.get(e["state_key"])) for e in send.expects)


def _way_back(entry: dict[str, Any], before: dict[str, Any], device: Device) -> Send | None:
    """The send that puts ``before`` back: the same command if exactly one of its choices does,
    else the first other command that does."""
    own = _sends_reading(entry, before, device)
    if own is not None:
        return own
    others = (o for o in device.catalog if o["name"] != entry["name"] and _plannable(o, device))
    return next((b for b in (_sends_reading(o, before, device) for o in others) if b is not None), None)


def _sends_reading(entry: dict[str, Any], values: dict[str, Any], device: Device) -> Send | None:
    """The one send of ``entry`` that sets exactly ``values``' variables to those values; None for
    none, or for more than one (which of them reads as the old value cannot be told)."""
    choices = _choices(entry, device, around=values)
    if isinstance(choices, str):
        return None
    sends = (_send(entry, params, device) for params in choices.candidates())
    matches = [send for send in sends if _sets_exactly(send, values, device)]
    return matches[0] if len(matches) == 1 else None


def _sets_exactly(send: Send, values: dict[str, Any], device: Device) -> bool:
    return send.keys() == set(values) and _filled(send) and _reads(send, values, device)


def _send(entry: dict[str, Any], params: dict[str, Any], device: Device) -> Send:
    effects = declared_effects(entry, params, device.driver)
    return Send(entry["name"], str(entry.get("label") or entry["name"]), params, tuple(effects))


def _labels(values: Mapping[str, Any], device: Device) -> str:
    return ", ".join(device.label(key) for key in sorted(values))


# -- its values ---------------------------------------------------------------------------------------

@dataclass
class _Choices:
    """A command's values: the ones it keeps, and the parameter it varies with its options."""

    fixed: dict[str, Any]
    varied: str | None = None
    options: list[Any] = field(default_factory=list)

    def candidates(self) -> Iterator[dict[str, Any]]:
        if self.varied is None:
            yield dict(self.fixed)
            return
        for option in self.options:
            yield {**self.fixed, self.varied: option}


@dataclass(frozen=True)
class _Param:
    """The parameter a command varies: the command, its name and declaration, and the values the
    command keeps (a child id among them, which addresses the variable it sets)."""

    entry: dict[str, Any]
    name: str
    pdef: dict[str, Any]
    fixed: dict[str, Any]

    @property
    def kind(self) -> Any:
        return self.pdef.get("type")

    def key(self, device: Device) -> str | None:
        """The state key this parameter sets, as the command's declaration addresses it."""
        sets = self.entry.get("sets") or {}
        probe = declared_effects(self.entry, {**self.fixed, self.name: 0}, device.driver)
        return next((e["state_key"] for e in probe if bare_placeholder(sets.get(e["state"])) == self.name), None)


def _choices(entry: dict[str, Any], device: Device, around: Mapping[str, Any] | None = None) -> _Choices | str:
    """The command's values, or why the audit cannot choose them. ``around``: the values a number is
    stepped from (the device's own now, unless a put-back asks for others)."""
    params = {n: p for n, p in (entry.get("params") or {}).items() if isinstance(p, dict)}
    varied = _varied_param(entry, params)
    choices = _Choices(fixed={})
    for name, pdef in params.items():
        why = None if name == varied else _keep(choices.fixed, name, pdef, device)
        if why is not None:
            return why
    if varied is None:
        return choices
    param = _Param(entry, varied, params[varied], choices.fixed)
    choices.varied, choices.options = varied, _options(param, device, around)
    return choices if choices.options else _no_options(param, device)


def _no_options(param: _Param, device: Device) -> str:
    """Why the varied parameter has no value: a number whose variable the device has not reported,
    else a value the audit does not choose."""
    key = param.key(device) if param.kind in NUMERIC_TYPES else None
    if key is not None and device.state.get(key) is None:
        return NOT_REPORTED.format(label=device.label(key))
    return NEEDS_VALUE.format(param=_param_label(param.name, param.pdef))


def _varied_param(entry: dict[str, Any], params: dict[str, Any]) -> str | None:
    """The parameter the first placeholder in ``sets`` names, if the command has it."""
    refs = (bare_placeholder(value) for value in (entry.get("sets") or {}).values())
    return next((ref for ref in refs if ref in params), None)


def _keep(fixed: dict[str, Any], name: str, pdef: dict[str, Any], device: Device) -> str | None:
    """Fill a parameter the command does not vary, or say why it cannot be."""
    if pdef.get("type") == "child_id":
        return _first_child(fixed, name, pdef, device)
    if "default" in pdef:
        fixed[name] = pdef["default"]
    elif pdef.get("required"):
        return NEEDS_VALUE.format(param=_param_label(name, pdef))
    return None


def _first_child(fixed: dict[str, Any], name: str, pdef: dict[str, Any], device: Device) -> str | None:
    ids = device.children.get(str(pdef.get("child_type") or ""), [])
    if not ids:
        return NO_CHILD.format(child=str(pdef.get("child_type") or "child"))
    fixed[name] = ids[0]
    return None


def _param_label(name: str, pdef: dict[str, Any]) -> str:
    return str(pdef.get("label") or name)


def _options(param: _Param, device: Device, around: Mapping[str, Any] | None) -> list[Any]:
    """The values the varied parameter may take: its enum or picker, a flag's two, a child type's
    registered ids, or a number one step either side of where it reads."""
    if param.kind == "boolean":
        return [True, False]
    if param.kind == "child_id":
        return list(device.children.get(str(param.pdef.get("child_type") or ""), []))
    listed = _listed(param.pdef, device)
    if listed or param.kind not in NUMERIC_TYPES:
        return listed
    return _steps(param, device, around)


def _listed(pdef: dict[str, Any], device: Device) -> list[Any]:
    """An enum's values, or a picker's (``options_state``), each as the value it sends."""
    values = pdef.get("values")
    if not values and isinstance(pdef.get("options_state"), str):
        values = _picker(device.state.get(pdef["options_state"]))
    if not isinstance(values, list):
        return []
    return [_option_value(v) for v in values if _is_option(v)]


def _is_option(value: Any) -> bool:
    return not isinstance(value, dict) or "value" in value


def _option_value(value: Any) -> Any:
    return value.get("value") if isinstance(value, dict) else value


def _picker(raw: Any) -> list[Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    return raw if isinstance(raw, list) else []


def _steps(param: _Param, device: Device, around: Mapping[str, Any] | None) -> list[Any]:
    """One step down and one up from the number the variable it sets reads (down first: a level
    the pass changes is never raised when it can be lowered), and that number itself (the way
    back), each inside the parameter's bounds."""
    key = param.key(device)
    now = _number((around or device.state).get(key)) if key else None
    if now is None:
        return []
    step = _step(param.pdef)
    whole = param.kind == "integer"
    return [_as_param(v, whole) for v in (now - step, now + step, now) if _inside(v, param.pdef)]


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _step(pdef: dict[str, Any]) -> float:
    if pdef.get("type") == "integer":
        return 1.0
    decimals = pdef.get("decimals")
    return 10.0 ** -int(decimals) if isinstance(decimals, int) and 0 < decimals < 7 else 1.0


def _inside(value: float, pdef: dict[str, Any]) -> bool:
    low, high = _number(pdef.get("min")), _number(pdef.get("max"))
    return (low is None or value >= low) and (high is None or value <= high)


def _as_param(value: float, whole: bool) -> Any:
    return int(round(value)) if whole else round(value, 6)


# -- a declared route --------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Route:
    """A declared plane's route command, aimed at its first reachable destination: the parameters
    with ``$output`` and ``$input`` to fill, and the state key that destination reports through."""

    entry: dict[str, Any]
    params: dict[str, Any]
    destination: dict[str, Any]
    key: str
    prop: str

    def send(self, source: dict[str, Any]) -> Send:
        filled = {name: self._fill(value, source) for name, value in self.params.items()}
        expects = ({"state": self.prop, "state_key": self.key, "expected": _reported(source), "has_value": True},)
        label = str(self.entry.get("label") or self.entry["name"])
        return Send(self.entry["name"], label, filled, expects, route=True)

    def _fill(self, value: Any, source: dict[str, Any]) -> Any:
        if value == "$output":
            return self.destination.get("value")
        return source["value"] if value == "$input" else value


def _route_step(entry: dict[str, Any], route: dict[str, Any], device: Device) -> Step | NotTried:
    """Route the plane's first destination to an input it is not on now, and back."""
    aimed = _aimed(entry, route)
    why = aimed if isinstance(aimed, str) else _unreadable({aimed.key}, device)
    if why is not None:
        return _not_tried(entry, why)
    now = device.state.get(aimed.key)
    sources = [s for s in route.get("sources") or [] if _is_source(s)]
    elsewhere = [s for s in sources if not device.holds(aimed.key, _reported(s), now)]
    back = [s for s in sources if device.holds(aimed.key, _reported(s), now)]
    if not elsewhere:
        return _not_tried(entry, ALREADY)
    if len(back) != 1:
        return _not_tried(entry, NO_WAY_BACK.format(label=device.label(aimed.key)))
    return Step(aimed.send(elsewhere[0]), aimed.send(back[0]), {aimed.key: now})


def _aimed(entry: dict[str, Any], route: dict[str, Any]) -> _Route | str:
    """The plane's route aimed at its first destination that is not offline, or why it cannot be."""
    params = _route_params(route)
    destinations = [d for d in route.get("destinations") or [] if _reachable(d)]
    if "$input" not in params.values() or not destinations:
        return ROUTE_NO_SOURCE
    key = _relative_key(str(destinations[0].get("route_key") or ""), str(route.get("device_id") or ""))
    return _Route(entry, params, destinations[0], key, str(route.get("route_property") or key))


def _route_params(route: dict[str, Any]) -> dict[str, Any]:
    """The parameters of the plane's route action, with ``$output`` and ``$input`` to fill."""
    actions = route.get("route") or [{}]
    return dict(actions[0].get("params") or {})


def _reachable(destination: Any) -> bool:
    return isinstance(destination, dict) and not destination.get("offline")


def _is_source(source: Any) -> bool:
    return isinstance(source, dict) and "value" in source


def _reported(source: dict[str, Any]) -> Any:
    """What the destination reads once routed from ``source``: the value it reports, where the
    routing reader paired one with what the command takes (send ``0``, read ``Mic``)."""
    return source.get("report_value", source.get("value"))


def _relative_key(route_key: str, device_id: str) -> str:
    """A proposal's ``device.<id>.<key>`` as the audit's own device state names it."""
    prefix = f"device.{device_id}."
    return route_key[len(prefix):] if route_key.startswith(prefix) else route_key
