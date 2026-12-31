"""What a device on another driver has in the place of each thing a collection
uses: its commands, their settings, the values those take, and what it reports.

One that has the same name, or says the same in other words
(``core/collection_alike``), is used. Any other is a question, with the closest
one named and listed first and never chosen: ``mute`` is close to ``mute_off``
and does something else. Left without an answer it stays as it was saved, and :mod:`openavc.core.collection_fit` says what does not work. :meth:`StandIn.said`
is the name to write for one of the collection's.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from openavc.core.collection_alike import Alike, alike, closest_first, words
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_refs import COMMAND, OPTION, READING, SETTING, SHOWN, Ref, Shape
from openavc.core.collection_choice import Choice, Option
from openavc.drivers.param_labels import param_label, readable_key
from openavc.drivers.spec import CHILD_RESERVED_PROPS, PLATFORM_DEVICE_KEYS
from openavc.drivers.listed_values import listed_values

#: The names a stand-in answers for.
SAID = frozenset({COMMAND, SETTING, OPTION, READING, SHOWN})


class StandIn:
    """One device in the place of ``role``, whose driver is not the one the
    collection was saved with, or lacks some of it. ``add`` takes each choice
    and gives it back with the programmer's answer in it."""

    def __init__(self, id_: str, role: DeviceRole, name: str, info: Mapping[str, Any], add: Callable[[Choice], Choice]) -> None:
        self.id, self.role, self.name, self._add = id_, role, name, add
        self.commands: Mapping[str, Any] = info.get("commands") or {}
        self.readings: Mapping[str, Any] = info.get("state_variables") or {}
        self.types: Mapping[str, Any] = info.get("child_entity_types") or {}
        self._shape = Shape.of(self.commands, self.types)
        #: What is used in the place of each: by its kind, what it is of, and its name.
        self._new: dict[tuple[str, str, str], str] = {}

    def settle(self, readings: bool = True) -> StandIn:
        for command in self.role.commands:
            self._command(command)
        for reading in self.role.readings if readings else ():
            self._reading(reading)
        return self

    # --- What it says ---

    def said(self, ref: Ref) -> str:
        if ref.kind == SHOWN:
            return self._shown(ref.of, ref.name)
        return self._new.get((ref.kind, ref.of, ref.name)) or ref.name

    def child_type(self, child_type: str) -> str:
        """The type it has for one of the collection's child entities, empty for none."""
        for command, takes in self.role.child_params.items():
            there = self._shape.child_params.get(self._named(COMMAND, "", command), {})
            for setting, taken in takes.items():
                found = there.get(self._named(SETTING, command, setting))
                if taken == child_type and found:
                    return found
        return child_type if child_type in self.types else ""

    def lacks(self, reading: str) -> bool:
        """Whether nothing it reports is in the place of ``reading``."""
        return (READING, "", reading) in self._new and not self._new[READING, "", reading]

    def _named(self, kind: str, of: str, name: str) -> str:
        return self._new.get((kind, of, name)) or name

    def _shown(self, reading: str, value: str) -> str:
        """The value it reports for one the collection compares with: one its
        driver lists, else the one its command is given for the same thing."""
        child_type, _, last = reading.partition(".")
        plain = child_type not in self.role.children
        definition = self.readings.get(self._named(READING, "", reading)) if plain else None
        listed = _labels(definition)
        if value in listed:
            return value
        found = alike([value], listed)
        if found.sure:
            return found.id
        about = words(reading if plain else last)
        given = {new for (kind, of, name), new in self._new.items() if kind == OPTION and name == value and about <= words(of)}
        return given.pop() or value if len(given) == 1 else value

    # --- What it asks ---

    def _command(self, command: str) -> None:
        new = command
        if command not in self.commands:
            called = readable_key(command)
            labels = {id_: param_label(id_, definition) for id_, definition in self.commands.items()}
            new = self._pick(Ref(COMMAND, command), [command], labels, called, f"{self.name} has no {called}.")
        for setting, values in self.role.settings.get(command, {}).items() if new else ():
            self._setting(command, new, setting, values)

    def _setting(self, command: str, new: str, setting: str, values: Mapping[str, str]) -> None:
        """What one setting of a command is there: the one of that name, one
        that says the same, or the only one left on both sides."""
        there = _mapping(_mapping(self.commands.get(new)).get("params"))
        given, of = self.role.settings[command], param_label(new, self.commands.get(new))
        name = setting
        if setting not in there:
            labels = {id_: param_label(id_, definition) for id_, definition in there.items() if id_ not in given}
            only = len(labels) == 1 and sum(one not in there for one in given) == 1
            name = self._pick(
                Ref(SETTING, setting, of=command), [setting], labels, f"{readable_key(setting)} ({of})",
                f"{of} on {self.name} has no {readable_key(setting)}.",
                Alike(next(iter(labels)), sure=True) if only else None,
            )
        listed = _labels(there.get(name))
        for value, label in values.items() if listed else ():
            if value not in listed:
                self._pick(
                    Ref(OPTION, value, of=f"{command}.{setting}"), [value, label], listed,
                    f"{label} ({of})", f"{self.name} has no {label}.",
                )

    def _reading(self, reading: str) -> None:
        child_type, starred, last = reading.partition(".*")
        if starred:
            self._child_reading(reading, child_type, last.removeprefix("."))
        elif reading not in self.readings and reading not in PLATFORM_DEVICE_KEYS:
            self._pick_reading(reading, reading, self.readings)

    def _child_reading(self, reading: str, child_type: str, last: str) -> None:
        there = self.child_type(child_type)
        if not there:
            return
        held = _mapping(_mapping(self.types[there]).get("state_variables"))
        new = last
        if last and last not in held and last not in CHILD_RESERVED_PROPS:
            new = self._pick_reading(reading, last, held) or last
        self._new[READING, "", reading] = ".".join([there, "*", *([new] if new else [])])

    def _pick_reading(self, reading: str, last: str, held: Mapping[str, Any]) -> str:
        called = readable_key(last)
        labels = {id_: param_label(id_, definition) for id_, definition in held.items()}
        return self._pick(Ref(READING, reading), [last], labels, called, f"{self.name} has no {called}.")

    def _pick(
        self, ref: Ref, names: Iterable[str], labels: Mapping[str, str], called: str, missing: str, found: Alike | None = None,
    ) -> str:
        """Ask which of ``labels`` is used in the place of ``ref``."""
        names = list(names)
        found = found or alike(names, labels)
        first = [found.id] if found.id else []
        options = [Option(id_, labels[id_]) for id_ in dict.fromkeys([*first, *closest_first(names, labels)])]
        closest = f" The closest is {labels[found.id]}." if first and not found.sure else ""
        key = ".".join(filter(None, (ref.of, ref.name)))
        choice = self._add(Choice(
            f"{ref.kind}:{self.id}:{key}", names[-1], f"Instead of {called}", options, found.id if found.sure else "",
            ask=not found.sure and bool(options), note=missing + closest, optional=True,
        ))
        self._new[ref.kind, ref.of, ref.name] = choice.chosen
        return choice.chosen


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _labels(definition: Any) -> dict[str, str]:
    """The values a setting or a reading lists, each with its label."""
    return {str(one["value"]): one["label"] for one in listed_values(_mapping(definition))}
