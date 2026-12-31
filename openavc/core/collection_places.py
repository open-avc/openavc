"""What a command picked on another make of device has to know besides: which
of its settings takes what the collection gave one of its own, and a value for
each it needs that the collection has nothing for. A child entity is picked
from those there are, and what has no list is written in.

Everything a device can do can be picked, so whatever such a thing needs is
asked here, and nothing is left out for needing it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from openavc.core.collection_alike import closest_first
from openavc.core.collection_between import GIVES, NEEDS, Between
from openavc.core.collection_carry import can_take
from openavc.core.collection_children import child_words, written_in
from openavc.core.collection_choice import Choice, Option, Typed
from openavc.core.collection_offer import Doing, Offer
from openavc.core.collection_there import Listed, Setting

#: The answer for a setting that goes nowhere: the command is sent without it.
LEFT_OUT = "?"


@dataclass(frozen=True)
class Answer:
    """What is used for one use: a way to do it, with every setting of it that
    has a place, and what asks for it."""

    doing: Doing
    offer: Offer
    by: tuple[str, ...] = ()


class Places:
    def __init__(self, between: Between) -> None:
        self.between = between
        self._placed: dict[str, Choice] = {}  # what was asked of the settings
        self._last: dict[str, str] = {}  # the last child entity picked of each type, and value of each setting

    def filled(self, answer: Answer) -> Offer | None:
        """The same with a place for each setting whose name does not say which
        it is, and a value for each it needs besides; None while one is not answered."""
        doing, offer = answer.doing, answer.offer
        for setting in offer.without(doing):
            can = self.takers(doing, offer, setting)
            to = self._place(answer, setting, can) if can else LEFT_OUT
            if not to:
                return None
            offer = Offer(offer.command, offer.fixed, {**offer.names, **({setting.id: to} if to != LEFT_OUT else {})})
        given = {one.id: self._value(answer, one) for one in offer.missing}
        if None in given.values():
            return None
        return Offer(offer.command, {**offer.fixed, **{name: value for name, value in given.items() if value}}, offer.names)

    def has_all(self, doing: Doing, offer: Offer, is_said: bool) -> bool:
        """Whether each has a place for the other, once it is said which. What
        is written needs none with ``is_said``, where the name says it all."""
        lost = [one for one in offer.without(doing) if not is_said or doing.given(one) is None]
        takers = [self.takers(doing, offer, setting) for setting in lost]
        return all(takers) and all(any(one in can for can in takers) for one in offer.missing)

    def takers(self, doing: Doing, offer: Offer, setting: Setting) -> list[Setting]:
        """The settings given nothing yet that could take what this one was."""
        return [one for one in offer.empty if can_take(one, setting, doing) and self.between.is_of_its_type(setting, one)]

    def _place(self, answer: Answer, setting: Setting, can: list[Setting]) -> str:
        """Which of the settings that ``can`` take it does, asked once for a
        command: its id, ``LEFT_OUT`` for none of them, empty without an answer."""
        was, now = answer.doing.command, answer.offer.command
        key = self.between.key(GIVES, f"{was.id}>{now.id}:{setting.id}")
        choice = self._placed.get(key) or self.between.add(Choice(
            key, setting.called, f"{was.called}: {setting.called}",
            [Option(one.id, one.called) for one in can] + ([] if any(one.is_required for one in can) else [Option(LEFT_OUT, "Leave it out")]),
            can[0].id if len(can) == 1 and (self.between.suggests or can[0].is_required) else "", ask=True, optional=True,
            note=f"Which setting of {now.called} gets this value?",
        ))
        self._placed[key] = choice
        choice.used_by += [one for one in answer.by if one not in choice.used_by]
        return choice.chosen if choice.chosen in {LEFT_OUT, *(one.id for one in can)} else ""

    # --- What it needs besides ---

    def _value(self, answer: Answer, setting: Setting) -> Listed | None:
        """What a setting there is given that the collection has nothing for."""
        doing, command = answer.doing, answer.offer.command
        rest, name = f"{doing.use.key}>{command.id}:{setting.id}", f"{command.called}: {setting.called}"
        by = list(answer.by)
        if setting.child_type:
            id_ = self.which(rest, setting.child_type, Choice("", setting.called, name, [], used_by=by))
            return Listed(self.between.there.shape.child_value(setting.child_type, id_)) if id_ else None
        called = {one.text: one.called for one in setting.values}
        said = [value.called for _setting, value in doing.written] or [doing.called]
        choice = self._ask(rest, f"{command.id}:{setting.id}", Choice(
            "", setting.called, name, [Option(id_, called[id_]) for id_ in closest_first(said, called)], used_by=by,
            typed=None if setting.is_listed else Typed(setting.is_number, setting.low, setting.high),
        ))
        return _as_given(choice, setting) if choice.chosen else None

    def which(self, rest: str, child_type: str, choice: Choice) -> str:
        """Which child entity of a type nothing in the collection stands for:
        the one picked for the last such thing until another is."""
        choice.options = child_options(child_type, self.between.children(child_type))
        choice.typed = None if choice.options else written_in(self.between.there.shape, child_type)
        return self._ask(rest, child_type, choice).chosen

    def _ask(self, rest: str, last: str, choice: Choice) -> Choice:
        choice.key, choice.ask, choice.optional = self.between.key(NEEDS, rest), True, True
        ids, before = [option.id for option in choice.options], self._last.get(last, "")
        choice.chosen = (before or (ids[0] if len(ids) == 1 else "")) if self.between.suggests else ""
        choice = self.between.add(choice)
        self._last[last] = choice.chosen or before
        return choice


def _as_given(choice: Choice, setting: Setting) -> Listed:
    value: Any = choice.typed.read(choice.chosen) if choice.typed else None
    return setting.value(choice.chosen) if value is None else Listed(value)


def child_options(child_type: str, held: Mapping[str, str]) -> list[Option]:
    return [Option(id_, child_words(child_type, id_, name)) for id_, name in held.items()]
