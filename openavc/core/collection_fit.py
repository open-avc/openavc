"""What will not work on a device that is not the kind a collection was saved
with, once it has been added: read off the finished controls and macros, in the
sentences the running system refuses a command with.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, NamedTuple

from openavc.core.collection_choice import Check
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_match import Match, device_key
from openavc.core.collection_refs import READING, Ref, commands_in, in_words
from openavc.drivers.listed_values import listed_values
from openavc.drivers.param_labels import param_label, readable_key
from openavc.drivers.param_validation import (
    CommandParamError, missing_required_params, required_param_sentence, validate_closed_param_value,
)


class _Stand(NamedTuple):
    """A device on another driver: its name and the commands it has."""

    name: str
    commands: Mapping[str, Any]


class _Setting(NamedTuple):
    """One setting a command is given: its name, what the device's driver says
    of it, empty when it has none, and the command and the device in words."""

    name: str
    definition: Mapping[str, Any] | None
    command: str
    device: str


class Misfits:
    """What a person has to look at, each thing once, in the order found.
    ``roles`` is each device as the collection was saved with it."""

    def __init__(self, match: Match, roles: Mapping[str, DeviceRole]) -> None:
        self.match, self.roles = match, roles
        self.found: list[Check] = []

    def add(self, *checks: Check) -> None:
        self.found += [check for check in dict.fromkeys(checks) if check not in self.found]

    def reading(self, ref: Ref, where: str) -> None:
        """A value shown or tested that the device does not have."""
        stand_in = self.match.stand_ins.get(ref.device) if ref.kind == READING else None
        if stand_in is None or not where:
            return
        if stand_in.lacks(ref.name):
            called = readable_key(ref.name.rpartition(".")[2])
            self.add(Check(where, f"{stand_in.name} has no {called}. Choose another value for it."))

    def script(self, file: str, roles: Iterable[str]) -> None:
        """A script written for one kind of device and used with another."""
        for role in sorted(set(roles) & self.match.stand_ins.keys()):
            was = self.roles[role].driver_name or self.roles[role].name
            self.add(Check(file, f"It was written for {was}. Check that it works with {self.match.stand_ins[role].name}."))

    def commands(self, elements: Iterable[Mapping[str, Any]], macros: Iterable[Mapping[str, Any]]) -> None:
        """Each command its device would refuse, by the control or macro it is in."""
        stands = {
            self.match.chosen(device_key(role)): _Stand(one.name, one.commands) for role, one in self.match.stand_ins.items()
        }
        for where, holder in (*((in_words(e), e) for e in elements), *((m["name"], m) for m in macros)):
            for node in commands_in(holder):
                stand = stands.get(node["device"])
                self.add(*(Check(where, note) for note in _notes(node, holder, stand)) if stand else ())


def _notes(node: Mapping[str, Any], holder: Mapping[str, Any], stand: _Stand) -> list[str]:
    command, given = node["command"], node.get("params") or {}
    definition = stand.commands.get(command)
    if definition is None:
        return [f"{stand.name} has no {readable_key(command)}. Choose another command for it."]
    called, params = param_label(command, definition), definition.get("params") or {}
    missing = [required_param_sentence(called, param_label(name, params[name])) for name in missing_required_params(params, given)]
    wrong = (_wrong(_Setting(name, params.get(name), called, stand.name), value, holder) for name, value in given.items())
    return missing + [note for note in wrong if note]


def _wrong(setting: _Setting, value: Any, holder: Mapping[str, Any]) -> str:
    """Why the device would not take ``value`` for a setting, empty when it would."""
    if setting.definition is None:
        return f"{setting.command} on {setting.device} has no {readable_key(setting.name)}."
    if value == "$value":
        return _out_of_range(setting, holder)
    return "" if str(value).startswith("$") else _refused(setting, value)


def _refused(setting: _Setting, value: Any) -> str:
    listed = {str(one["value"]) for one in listed_values(setting.definition or {})}
    if listed:
        return "" if str(value) in listed else f"{setting.command} on {setting.device} has no {value}. Choose another value for it."
    try:
        validate_closed_param_value(setting.command, setting.name, dict(setting.definition or {}), value)
    except CommandParamError as problem:
        return str(problem)
    return ""


def _out_of_range(setting: _Setting, holder: Mapping[str, Any]) -> str:
    """A slider that goes further than the command does, or not as far."""
    there = _ends(setting.definition or {}, ("min", "max"))
    here = _ends(holder, ("output_min", "output_max")) or _ends(holder, ("min", "max"))
    if not there or here in ((), there):
        return ""
    return f"{setting.command} takes {there[0]:g} to {there[1]:g}, and this control goes from {here[0]:g} to {here[1]:g}."


def _ends(held: Mapping[str, Any], names: Iterable[str]) -> tuple[float, ...]:
    ends = tuple(held.get(name) for name in names)
    return ends if all(isinstance(end, (int, float)) for end in ends) else ()
