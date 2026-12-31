"""What is likely the same on another make of device where the names do not say
so outright: THE order things are listed in for a person to pick from, and
whether the first is good enough to be picked for them, to be looked at
(``Choice.ask``).

Everything it goes by, the two drivers say themselves:

- the names of a command and the values it is given. A word most of a device's
  commands have says little, and the word for the child entity a command is
  given says nothing: ``Mute Zone`` is ``Mute Channel``;
- what a command is declared to change (``sets:``). ``Dark`` and ``Blackout
  On`` are the same where both set the blackout to on, and a status that one
  command sets is the status that the other one sets;
- the commands a driver puts forward (``quick_actions``), between two that are
  as close.

A few words for the same thing (:data:`_SAME`) help the order, and pick only
where nothing else is said. Nothing is left out for being unlikely.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from functools import cached_property, lru_cache
from math import log
from typing import Any, NamedTuple, TypeVar

from openavc.core.collection_alike import ANY_COMMAND, Named, said
from openavc.core.collection_offer import Doing, Offer
from openavc.core.collection_there import Command, Listed, Setting, There
from openavc.core.collection_told import as_text
from openavc.drivers.spec import bare_placeholder
from openavc.drivers.truth_words import read_truth

#: Words that say the same of a device.
_SAME = {
    word: words[0] for words in (
        ("level", "volume", "gain", "fader"), ("source", "input"),
        ("recall", "load", "run", "activate"), ("preset", "scene", "snapshot"),
    ) for word in words
}
#: A name with one of these, where the other has none, is about something else.
_ANOTHER = frozenset({
    "off", "not", "no", "read", "query", "get", "poll", "refresh", "toggle", "up", "down", "step", "nudge", "increase", "decrease",
    "stop", "clear", "reset", "all", "set", "save", "store",
    "end", "exit", "leave", "cancel", "quit", "finish", "abort", "disable", "deactivate", "disconnect", "disarm", "disengage", "close", "hide",
    "pause", "lower", "deny", "reject", "decline", "release", "remove", "delete", "eject", "unlock", "bypass", "previous", "next",
})
_ON_OR_OFF = frozenset({"on", "off"})
#: How much of two names has to be the same for one to be picked for the other.
_ENOUGH = 0.6
#: How close two are that differ in an ``on`` alone: ``Mute`` is ``Mute On``.
_NOT_SAID = 0.95
#: How much closer one the driver puts forward is.
_PUT_FORWARD = 0.03

Words = frozenset[str]
_Any = TypeVar("_Any")


class _Way(NamedTuple):
    """One way to say what something does: all of its words, and which of them
    are the values it is given. ``is_name`` says it is what it is called, and
    not what it changes."""

    words: Words
    values: Words = frozenset()
    is_name: bool = True

    def with_(self, values: Words, is_name: bool = True) -> _Way:
        return _Way(self.words | values, values, is_name)


class _Weighed(NamedTuple):
    """A way to say it, with its words as plainly as they can be said and how much they tell."""

    way: _Way
    plain: Words
    much: float


#: What one name says of what another does: not enough to be picked for it, all
#: but a word, all of it and a word more, or the very same.
NOT_ENOUGH, ALL_BUT, ALL_AND_MORE, THE_SAME = range(4)


class Near(NamedTuple):
    """How close something is, 0 to a little over 1, and what it says of the other."""

    much: float = 0.0
    says: int = NOT_ENOUGH


class _Known:
    """The words one kind of thing on a device is called by, and how much each tells."""

    def __init__(self, names: Iterable[Words]) -> None:
        held = list(names)
        self._times, self._of = Counter(word for words in held for word in words), len(held)
        self._tell: dict[str, float] = {}

    def _tells(self, word: str) -> float:
        """Near 0 for one that everything there has, 1 for one that nothing has."""
        if word not in self._tell:
            self._tell[word] = log(1 + self._of / max(self._times[word], 0.5)) / log(1 + 2 * max(self._of, 1))
        return self._tell[word]

    def weighed(self, ways: Iterable[_Way]) -> list[_Weighed]:
        spelled = dict.fromkeys(way._replace(words=frozenset(self._spelled(way.words))) for way in ways)
        plain = [(way, frozenset(_SAME.get(word, word) for word in way.words)) for way in spelled]
        return [_Weighed(way, words, sum(map(self._tells, words))) for way, words in plain]

    def _spelled(self, words: Words) -> Iterable[str]:
        """``unmute`` is ``mute off`` on a device that has a word for ``mute``."""
        for word in words:
            is_undone = word.startswith("un") and word[2:] in self._times
            yield from (word[2:], "off") if is_undone else (word,)

    def nearest(self, mine: Iterable[_Weighed], its: Iterable[_Weighed]) -> Near:
        """By the way to say them that brings the two closest."""
        found = [self._near(one, other) for one in mine for other in its if not one.plain.isdisjoint(other.plain)]
        return Near(max(one.much for one in found), max(one.says for one in found)) if found else Near()

    def _near(self, mine: _Weighed, its: _Weighed) -> Near:
        both, apart = mine.plain & its.plain, mine.plain ^ its.plain
        if not apart:
            return Near(1.0, THE_SAME)
        if all(word.isdecimal() or word in _ON_OR_OFF for word in both):
            return Near()  # nothing that says what it is about
        if apart == {"on"}:
            return Near(_NOT_SAID, THE_SAME)
        says = self._says(mine.way, its.way) if mine.way.is_name == its.way.is_name else NOT_ENOUGH
        return Near(2 * sum(map(self._tells, both)) / (mine.much + its.much), says)

    def _says(self, mine: _Way, its: _Way) -> int:
        """Whether one says all that the other does and little more, nothing of
        it a value, or something that the device tells apart."""
        more, less = its.words - mine.words, mine.words - its.words
        tells_apart = _ANOTHER | its.values | mine.values | {word for word in less if self._times[word]}
        if not tells_apart.isdisjoint(more | less) or 2 * len(mine.words & its.words) < _ENOUGH * (len(mine.words) + len(its.words)):
            return NOT_ENOUGH
        return {(0, True): ALL_AND_MORE, (1, False): ALL_BUT}.get((len(less), bool(more)), NOT_ENOUGH)


@lru_cache(maxsize=4096)
def _name_ways(named: Named, less: Words = frozenset()) -> frozenset[_Way]:
    """What a name says by its id, and by its label, without ``less``."""
    return frozenset(_Way(frozenset(words) - less or frozenset(words)) for one in named if (words := said(one)))


def _value_words(values: Iterable[Listed]) -> Words:
    """The words of some values: on and off by any word for them."""
    return frozenset(word for one in values for word in _words_of(one.value, one.called))


def _words_of(value: Any, called: str) -> Iterable[str]:
    truth = value if isinstance(value, bool) else None if _is_number(called) else read_truth(called)
    return said(called) if truth is None else ("on" if truth else "off",)


def _is_number(text: str) -> bool:
    return not any(map(str.isalpha, text))


class Likely:
    """How close what a collection does is to what one device can do and
    reports. ``state`` is a reading of the device the collection was saved
    with, by its name."""

    def __init__(self, there: There, state: Callable[[str], Setting]) -> None:
        self.there, self._state = there, state
        self._forward = {id_ for id_ in there.put_forward if id_ in there.defined}
        self._here: dict[tuple[Any, ...], list[_Weighed]] = {}  # each thing done, by what it is given
        self._ways: dict[str, list[_Weighed]] = {}  # each way to do one there

    # --- Commands ---

    @cached_property
    def _commands(self) -> _Known:
        return _Known(frozenset().union(*(way.words for way in _names(one))) for one in self.there.commands)

    def command(self, mine: Command, its: Command) -> Near:
        """Two commands by themselves, whatever they are given."""
        return self._commands.nearest(self._said_here(mine, {}), self._said_there(its.id, its, {}))

    def way(self, doing: Doing, offer: Offer) -> Near:
        """One thing done, and one way to do it there, with the values each is
        given. A command that is not sent by hand without being asked about has
        to say the very same to be picked."""
        given = {setting.id: value for setting, value in doing.written if setting.id not in offer.names}
        near = self._commands.nearest(self._said_here(doing.command, given), self._said_there(offer.id, offer.command, offer.fixed))
        if offer.command.asks_first and near.says < THE_SAME:
            return Near(near.much)
        return near._replace(much=near.much + _PUT_FORWARD) if near.much and offer.command.id in self._forward else near

    def _said_here(self, command: Command, given: Mapping[str, Listed]) -> list[_Weighed]:
        key = (command.id, *((name, value.text) for name, value in given.items()))
        if key not in self._here:
            self._here[key] = self._commands.weighed(_ways_of(command, given, self._state))
        return self._here[key]

    def _said_there(self, id_: str, command: Command, given: Mapping[str, Listed]) -> list[_Weighed]:
        if id_ not in self._ways:
            self._ways[id_] = self._commands.weighed(_ways_of(command, given, self._read))
        return self._ways[id_]

    def _read(self, reading: str) -> Setting:
        return self.there.readings.get(reading) or Setting(reading.rpartition(".")[2])

    # --- What it reports ---

    def readings(self, was: Setting, told: Iterable[Command] = ()) -> dict[str, Near]:
        """How close each thing it reports is to one the collection shows,
        ``told`` being what is told instead of the commands that set that one:
        what they are called says what they set."""
        sets = {reading for one in told for reading in one.sets}
        mine = self._reports.weighed([*_name_ways(was.named), *(way for one in told for way in _names(one))])
        return {
            id_: Near(2.0, THE_SAME if len(sets) == 1 else NOT_ENOUGH) if id_ in sets else self._reports.nearest(mine, its)
            for id_, its in self._said_of_each.items()
        }

    @cached_property
    def _reports(self) -> _Known:
        return _Known(frozenset().union(*(way.words for way in _name_ways(one.named))) for one in self.there.readings.values())

    @cached_property
    def _said_of_each(self) -> dict[str, list[_Weighed]]:
        return {id_: self._reports.weighed(_name_ways(one.named)) for id_, one in self.there.readings.items()}


def _ways_of(command: Command, given: Mapping[str, Listed], state: Callable[[str], Setting]) -> Iterable[_Way]:
    """What it is called and what it is declared to change, with the values it is given."""
    values = _value_words(given.values())
    yield from (way.with_(values) for way in _names(command))
    for reading, value in command.sets.items():
        its, param = state(reading), bare_placeholder(value)
        to = given.get(param) if param else its.value(as_text(value))
        yield from (way.with_(_value_words([to] if to else ()), is_name=False) for way in _name_ways(its.named))


def _names(command: Command) -> frozenset[_Way]:
    """What a command is called, without the word for the child entity it is
    given, and without a ``set`` that only says it is given a value: ``Set
    Home`` is not ``Home``."""
    types = [one.child_type for one in command.settings.values() if one.child_type]
    says_any = len(command.settings) > len(types) or not _ON_OR_OFF.isdisjoint(said(command.called))
    return _name_ways(command.named, frozenset(word for type_ in types for word in said(type_)) | (ANY_COMMAND if says_any else set()))


def the_likeliest(near: Mapping[_Any, Near]) -> _Any | None:
    """The one to pick: good enough, and closer than any other that is."""
    enough = sorted(((one.much, i, id_) for i, (id_, one) in enumerate(near.items()) if one.says), reverse=True)
    is_clear = len(enough) == 1 or len(enough) > 1 and enough[0][0] - enough[1][0] > _PUT_FORWARD / 2
    return enough[0][2] if is_clear else None
