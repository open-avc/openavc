"""What another make of device reports in the place of each reading a
collection uses, and in the place of each value it compares one with."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from openavc.core.collection_alike import closest_first, said
from openavc.core.collection_between import REPORTS, VALUE, Between
from openavc.core.collection_choice import Choice, Option
from openavc.core.collection_does import Answer, Does
from openavc.core.collection_offer import Doing
from openavc.core.collection_there import Listed, Setting
from openavc.core.collection_told import Shown, as_text
from openavc.drivers.param_labels import readable_key
from openavc.drivers.spec import CHILD_RESERVED_PROPS, PLATFORM_DEVICE_KEYS


@dataclass(frozen=True)
class _Compared:
    """One value a reading is compared with: what the reading was and is now."""

    reading: str
    was: Setting
    there: Setting
    meant: Listed


class Reports:
    def __init__(self, between: Between, does: Does) -> None:
        self.between, self.there, self._does = between, between.there, does
        self._readings: dict[str, str] = {}
        self._values: dict[tuple[str, str], Any] = {}

    def settle(self, reads: Mapping[str, list[str]], shown: Mapping[tuple[str, str], list[str]]) -> None:
        for reading in [one for one in reads if one not in PLATFORM_DEVICE_KEYS]:
            self._read(reading, reads[reading])
        for (reading, value), by in shown.items():
            there, was = self.there.readings.get(self._readings.get(reading, "")), self.was(reading)
            if there is not None:
                self._show(_Compared(reading, was, there, was.value(value)), by)

    def reading(self, reading: str) -> str:
        return self._readings.get(reading) or reading

    def shown(self, shown: Shown) -> Any:
        value = self._values.get((shown.reading, as_text(shown.value)))
        return shown.value if value is None or as_text(value) == as_text(shown.value) else value

    def was(self, reading: str) -> Setting:
        """A reading as the driver it was saved with has it."""
        return Setting.of(self.between.role, reading)

    # --- A reading ---

    def _read(self, reading: str, by: list[str]) -> None:
        type_, star, last = reading.partition(".*")
        there = self._type_there(type_) if star else ""
        if star and last.removeprefix(".") in {"", *CHILD_RESERVED_PROPS}:
            # What every child entity has, whatever its type.
            self._found(reading, there and f"{there}.*{last}")
        else:
            self._ask(reading, there, by)

    def _type_there(self, type_: str) -> str:
        return self.between.types.get(type_) or (type_ if type_ in self.there.child_types else "")

    def _ask(self, reading: str, type_: str, by: list[str]) -> None:
        """``type_`` is what the child entity is there, empty when nothing says yet."""
        is_child, was = ".*" in reading, self.was(reading)
        same = self.there.same_reading(was.named, type_) if type_ or not is_child else ""
        called = {
            id_: _in_words(id_, one) for id_, one in self.there.readings.items()
            if (".*" in id_) == is_child and type_ in ("", id_.partition(".*")[0])
        }
        another_type = {id_ for id_ in called if self.there.readings[id_].is_number != was.is_number}
        choice = self.between.add(Choice(
            self.between.key(REPORTS, reading), was.called, f"Status: {_in_words(reading, was)}",
            [Option(id_, called[id_]) for id_ in closest_first([was.called], called, another_type)], same,
            ask=not same and bool(called), optional=True, used_by=by,
        ))
        self._found(reading, choice.chosen)

    def _found(self, reading: str, new: str) -> None:
        self._readings[reading] = new
        if new and ".*" in reading:
            self.between.types.setdefault(reading.partition(".*")[0], new.partition(".*")[0])

    # --- What it is compared with ---

    def _show(self, one: _Compared, by: list[str]) -> None:
        found = one.there.the_one(one.meant) or self._as_it_is_sent(one)
        if one.there.is_listed and not one.there.lists(found):
            found = self._ask_value(one, by)
        if found is not None:
            self._values[one.reading, one.meant.text] = found.value

    def _as_it_is_sent(self, one: _Compared) -> Listed | None:
        """What a command is given now for the same thing: a device reports
        its input by the name it is chosen by."""
        given = {new for answer in self._does.answers.values() if _sends(answer, one) for new in answer.offer.fixed.values()}
        return given.pop() if len(given) == 1 else None

    def _ask_value(self, one: _Compared, by: list[str]) -> Listed | None:
        called = {value.text: value.called for value in one.there.values}
        choice = self.between.add(Choice(
            self.between.key(VALUE, f"{one.reading}={one.meant.text}"), one.meant.called, f"{one.was.called} is {one.meant.called}",
            [Option(id_, f"{one.there.called} is {called[id_]}") for id_ in closest_first([one.meant.called], called)],
            ask=True, optional=True, used_by=by,
        ))
        return one.there.value(choice.chosen) if choice.chosen else None


def _sends(answer: Answer, one: _Compared) -> bool:
    """Whether a command was given the very value, for the very thing the reading reports."""
    return any(value.text == one.meant.text and _is_about(one.was, setting, answer.doing) for setting, value in answer.doing.written)


def _is_about(was: Setting, setting: Setting, doing: Doing) -> bool:
    sends = {word for one in (setting.named, doing.command.named) for name in one for word in said(name)}
    return bool(said(was.id)) and sends >= set(said(was.id))


def _in_words(id_: str, one: Setting) -> str:
    type_, star, _last = id_.partition(".*")
    return f"{one.called} ({readable_key(type_).lower()})" if star else one.called
