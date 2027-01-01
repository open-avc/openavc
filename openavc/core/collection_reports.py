"""What another make of device reports in the place of each reading a
collection uses, and in the place of each value it compares one with.

What has no answer is not set: it is written as a status, or a value, that
nothing ever is, so nothing lights or runs by it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from openavc.core.collection_alike import closest_first, in_order, said
from openavc.core.collection_between import REPORTS, VALUE, Between
from openavc.core.collection_choice import Choice, Option
from openavc.core.collection_does import Does
from openavc.core.collection_likely import ALL_BUT, NOT_ENOUGH, Near, the_likeliest
from openavc.core.collection_offer import Doing
from openavc.core.collection_places import Answer
from openavc.core.collection_there import ON_OR_OFF, Command, Listed, Setting
from openavc.core.collection_told import Shown, as_text
from openavc.core.collection_wants import Want
from openavc.core.not_connected import open_name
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
        self._written: dict[str, str] = {}  # the same, of the very child entity where one was picked for it
        #: The keys of those picked whose child entity is not.
        self.half: set[str] = set()
        self._values: dict[tuple[str, str], Any] = {}

    def settle(self, want: Want) -> None:
        for reading in [one for one in want.reads if one not in PLATFORM_DEVICE_KEYS]:
            self._read(reading, want.reads[reading])
        for (reading, value), by in want.shown.items():
            self._show(self._compared(reading, self.was(reading).value(value)), by)
        for (reading, value), by in want.any.items():
            one = self._compared(reading, _ON_OR_OFF[value])
            self._show(one if one and _is_on_by_a_word(one.was, one.there) else None, by)

    def _compared(self, reading: str, meant: Listed) -> _Compared | None:
        """None for a reading that is not set."""
        there = self.there.readings.get(self._readings[reading]) if self._written.get(reading) else None
        return None if there is None else _Compared(reading, self.was(reading), there, meant)

    def reading(self, reading: str) -> str:
        """What stands for one, a child entity's without which one (``zone.*.level``)."""
        return self._instead(reading, self._readings)

    def written(self, reading: str) -> str:
        """The same as it is written: with the child entity in it where one was
        picked for it alone (``input.3.level``)."""
        return self._instead(reading, self._written)

    def _instead(self, reading: str, held: Mapping[str, str]) -> str:
        if self.between.is_same_driver or reading in PLATFORM_DEVICE_KEYS:
            return reading
        return held[reading] if self._written.get(reading) else open_name(reading)

    def shown(self, shown: Shown) -> Any:
        """The value there, as it is where nothing needs another."""
        value = self._values.get((shown.reading, as_text(shown.value)))
        return shown.value if value is None or as_text(value) == as_text(shown.value) else value

    def was(self, reading: str) -> Setting:
        return self.between.was(reading)

    # --- A reading ---

    def _read(self, reading: str, by: list[str]) -> None:
        type_, star, last = reading.partition(".*")
        there = self._type_there(type_) if star else ""
        if star and last.removeprefix(".") in {"", *CHILD_RESERVED_PROPS}:
            # What every child entity has, whatever its type.
            self._readings[reading] = self._written[reading] = there and f"{there}.*{last}"
        elif star and self.was(reading).names_it:
            # Every type has a name too, each in a reading of its own.
            self._readings[reading] = self._written[reading] = there and self.there.name_reading(there)
        else:
            self._ask(reading, there, by)

    def _type_there(self, type_: str) -> str:
        return self.between.types.get(type_) or (type_ if type_ in self.there.child_types else "")

    def _ask(self, reading: str, type_: str, by: list[str]) -> None:
        """``type_`` is what the child entity is there, empty when nothing says yet."""
        is_child, was = ".*" in reading, self.was(reading)
        same = self.there.same_reading(was.named, type_) if type_ or not is_child else ""
        near = self._nearness(reading, type_)
        called = {id_: _in_words(id_, one) for id_, one in self.there.readings.items()}
        ids = sorted(called, key=lambda id_: (-round(near[id_].much, 3), in_order(called[id_])))
        likeliest = the_likeliest(near) or "" if self.between.suggests else ""
        choice = self.between.add(Choice(
            self.between.key(REPORTS, reading), was.called, f"Status: {_in_words(reading, was)}",
            [Option(id_, called[id_]) for id_ in ids], same or likeliest,
            ask=bool(called) and not self._is_surely(was, same), optional=True, used_by=by,
        ))
        self._found(reading, choice)

    def _nearness(self, reading: str, type_: str) -> dict[str, Near]:
        """How close each thing it reports is: those of the child entity in
        the place of the collection's before all others, and half as much for
        a number in the place of a word."""
        was, is_child = self.was(reading), ".*" in reading
        near = self.between.likely.readings(was, self._told_instead(reading))
        found = {}
        for id_, one in near.items():
            is_its = (id_.partition(".*")[0] == type_) if type_ else (".*" in id_) == is_child
            is_sort = self.there.readings[id_].is_number == was.is_number
            is_good = one.says > ALL_BUT and is_its and is_sort
            found[id_] = Near(one.much / (1 if is_sort else 2) + 4 * is_its, one.says if is_good else NOT_ENOUGH)
        return found

    def _told_instead(self, reading: str) -> list[Command]:
        """What is told instead of the commands that set something."""
        answers = [one for one in self._does.answers.values() if reading in one.doing.command.sets]
        return [one.offer.command for one in answers]

    def _is_surely(self, was: Setting, same: str) -> bool:
        """Whether one of the same name need not be looked at: neither name
        says more, and it is no number where the other was a word."""
        there = self.there.readings.get(same)
        return there is not None and was.named.is_surely(there.named) and not {was.sort, there.sort} >= {"number", "word"}

    def _found(self, reading: str, choice: Choice) -> None:
        """Keep what is picked, with which child entity it is of where nothing
        in the collection stands for that."""
        new = choice.chosen
        self._readings[reading] = self._written[reading] = new
        if not self._is_of_its_own(reading, new):
            return
        its = new.partition(".*")[0]
        which = self._does.places.which(f"{reading}>{new}", its, Choice(
            "", choice.called, f"{self.there.readings[new].called}: {readable_key(its)}", [], note=f"For {choice.name}.",
            used_by=choice.used_by,
        ))
        self._written[reading] = new.replace("*", which, 1) if which else ""
        if not which:
            self.half.add(choice.key)

    def _is_of_its_own(self, reading: str, new: str) -> bool:
        """Whether what is picked is about a child entity that nothing in the
        collection stands for."""
        (type_, star, _last), (its, there, _rest) = reading.partition(".*"), new.partition(".*")
        return bool(there) and not (star and self.between.types.setdefault(type_, its) == its)

    # --- What it is compared with ---

    def _show(self, one: _Compared | None, by: list[str]) -> None:
        if one is None:
            return
        found = one.there.the_one(one.meant)
        if found is None:
            sent = self._as_it_is_sent(one)
            found = self._ask_value(one, sent, by) if one.there.is_listed else sent
        if found is not None:
            self._values[one.reading, one.meant.text] = found.value

    def _as_it_is_sent(self, one: _Compared) -> Listed | None:
        """What a command is given now for the same thing: a device reports
        its input by the name it is chosen by."""
        given = {new for answer in self._does.answers.values() if _sends(answer, one) for new in answer.offer.fixed.values()}
        return given.pop() if len(given) == 1 else None

    def _ask_value(self, one: _Compared, sent: Listed | None, by: list[str]) -> Listed:
        """``sent`` is the likeliest, where a command that sets it was
        answered. Without an answer it is one it never is."""
        called = {value.text: value.called for value in one.there.values}
        choice = self.between.add(Choice(
            self.between.key(VALUE, f"{one.reading}={one.meant.text}"), one.meant.called, f"{one.was.called} is {one.meant.called}",
            [Option(id_, f"{one.there.called} is {called[id_]}") for id_ in closest_first([one.meant.called], called)],
            sent.text if sent and sent.text in called else "", ask=True, optional=True, used_by=by,
        ))
        return one.there.value(choice.chosen) if choice.chosen else Listed(open_name(one.meant.text))


_ON_OR_OFF = {as_text(one.value): one for one in ON_OR_OFF}


def _is_on_by_a_word(was: Setting, there: Setting) -> bool:
    """Whether what was on, or was not, by itself says so with a word there."""
    return (was.type == "boolean" or was.is_number) and there.has_codes


def _sends(answer: Answer, one: _Compared) -> bool:
    """Whether a command was given the very value, for the very thing the reading reports."""
    is_set = one.reading in answer.doing.command.sets
    return any(value.text == one.meant.text and (is_set or _is_about(one.was, setting, answer.doing)) for setting, value in answer.doing.written)


def _is_about(was: Setting, setting: Setting, doing: Doing) -> bool:
    sends = {word for one in (setting.named, doing.command.named) for name in one for word in said(name)}
    return bool(said(was.id)) and sends >= set(said(was.id))


def _in_words(id_: str, one: Setting) -> str:
    type_, star, _last = id_.partition(".*")
    return f"{one.called} ({readable_key(type_).lower()})" if star else one.called
