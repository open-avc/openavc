"""What another make of device is told in the place of each command a
collection sends.

What says the same is used without asking (``core/collection_ways``), and is
shown to be looked at where one of the two names says more. Any other is a
question, one for each different thing the collection does, with the closest
listed first and never chosen. Of several that only have another number in
them, the first is asked, and what is picked for it is taken for the rest where
it has a place for the number. What is left without an answer is not set: it is
written so that it sends nothing, and is asked again (``core/collection_connect``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from openavc.core.collection_alike import closest_first
from openavc.core.collection_between import DOES, GIVES, NEEDS, Between
from openavc.core.collection_carry import can_take
from openavc.core.collection_choice import Choice, Option
from openavc.core.collection_file import CommandInfo, SettingInfo
from openavc.core.collection_offer import Doing, Offer
from openavc.core.collection_rows import as_one
from openavc.core.collection_there import Listed, Setting, There
from openavc.core.collection_told import Said, Told, Use, uses_of
from openavc.core.collection_ways import in_full, offers, sure

#: The answer for a setting that goes nowhere: the command is sent without it.
LEFT_OUT = "?"


@dataclass(frozen=True)
class Answer:
    """What is used for one use: a way to do it, with every setting of it that
    has a place, and what asks for it."""

    doing: Doing
    offer: Offer
    by: tuple[str, ...] = ()


class Does:
    def __init__(self, between: Between) -> None:
        self.between, self.there = between, between.there
        self.answers: dict[Use, Answer] = {}
        self._first: dict[tuple[Any, ...], Choice] = {}  # the one asked of each family
        self._picked: dict[str, str] = {}  # the command picked for each, with one of the values it lists
        self._placed: dict[str, Choice] = {}  # what was asked of the settings
        #: The keys of those picked with something they need to know not answered.
        self.half: set[str] = set()

    def settle(self, wanted: Mapping[Use, list[str]]) -> None:
        """Ask everything. On the same driver only what it does not have is another."""
        doings = [(Doing.of(use, self.between.role), by) for use, by in wanted.items()]
        same = {doing.use: self._the_same(doing) for doing, _by in doings}
        for use, offer in same.items():
            self._map_types(use, offer)
        for doing, by in doings:
            offer = same[doing.use]
            if offer is None or not self.between.is_same_driver:
                offer = self._asked(doing, offer, by)
            if offer is not None:
                self.answers[doing.use] = Answer(doing, offer, tuple(by))

    def tell(self, told: Told) -> Said | None:
        """The command to write in the place of one, None where it is not set.
        On the same driver one it does not have stays as it was saved."""
        uses = list(uses_of(told, self.between.role.child_params.get(told.command, {})))
        found = [answer.offer for use in uses if (answer := self.answers.get(use))]
        said = as_one(told, found) if len(found) == len(uses) else None
        if said is None:
            return Said.same(told) if self.between.is_same_driver else None
        return said._replace(names={**self._left_blank(told, said), **said.names})

    def _left_blank(self, told: Told, said: Said) -> dict[str, str]:
        """A place for each setting that is given nothing, which clears a text."""
        info = self.between.role.command_info.get(told.command) or CommandInfo()
        used = {*said.names.values(), *said.values}
        free = [one for id_, one in self.there.command(said.command).settings.items() if id_ not in used]
        blank = [name for name, value in told.params.items() if value in (None, "") and name not in said.names]
        places = {name: _the_same_of(free, Setting.saved(name, info.settings.get(name) or SettingInfo())) for name in blank}
        return {name: place for name, place in places.items() if place}

    # --- Which way ---

    def _the_same(self, doing: Doing) -> Offer | None:
        if self.between.is_same_driver and doing.use.command in self.there.defined:
            return _as_it_is(doing, self.there)
        return sure(doing, self.there)

    def _asked(self, doing: Doing, same: Offer | None, by: list[str]) -> Offer | None:
        """The way that is picked, ``same`` or like the first of its family
        until somebody picks another. None too while something it needs to
        know has no answer."""
        held = {offer.id: self._of_its_types(doing, offer) for offer in [*offers(doing, self.there), *([same] if same else [])]}
        choice = self._choice(doing, held, by)
        if same and not any(one.child_type for one in held[same.id].without(doing)):
            choice.chosen, choice.ask = same.id, not doing.command.named.is_surely(same.command.named)
        else:
            self._as_the_first(choice, doing, held)
        choice = self.between.add(choice)
        self._first.setdefault(doing.family, choice)
        return self._taken(choice, Answer(doing, held[choice.chosen], tuple(by))) if choice.chosen else None

    def _taken(self, choice: Choice, answer: Answer) -> Offer | None:
        """The way that is picked, once all it needs to know is answered."""
        offer = self._with_the_rest(answer)
        if offer is None:
            self.half.add(choice.key)
            return None
        self._map_types(answer.doing.use, offer)
        if offer.fixed:
            self._picked[answer.doing.use.command] = offer.command.id
        return offer

    def _choice(self, doing: Doing, held: Mapping[str, Offer], by: list[str]) -> Choice:
        """The closest first, a command alone after the same with a value, and
        before all of those the other values of what was picked for another
        value of the same command."""
        called, picked = {id_: in_full(doing, offer) for id_, offer in held.items()}, self._picked.get(doing.use.command)
        alone = {id_ for id_, offer in held.items() if not offer.fixed and any(other.startswith(f"{id_}?") for other in held)}
        in_order = sorted(closest_first([doing.called], called, alone), key=lambda id_: held[id_].command.id != picked)
        return Choice(
            self.between.key(DOES, doing.use.key), doing.called, doing.called, [Option(id_, called[id_]) for id_ in in_order],
            optional=True, used_by=by,
        )

    def _as_the_first(self, choice: Choice, doing: Doing, held: Mapping[str, Offer]) -> None:
        """What was picked for the first of its family, where that has a place
        for the number. Until that is answered this one is not asked."""
        first = self._first.get(doing.family)
        like = held.get(first.chosen) if first else None
        if like and _has_a_place(like, doing):
            choice.chosen = like.id
        waits = first is not None and not first.chosen
        choice.ask = bool(choice.options) and not choice.chosen and not waits

    def _map_types(self, use: Use, offer: Offer | None) -> None:
        """Which type of child entity stands for each of the collection's, by
        the first command that has a place for one."""
        for name, child_type in use.children if offer else ():
            if name in offer.names:
                self.between.types.setdefault(child_type, offer.command.settings[offer.names[name]].child_type)

    # --- A place for every setting ---

    def _with_the_rest(self, answer: Answer) -> Offer | None:
        """The same with a place for each setting whose name does not say which
        it is, and a value for each it needs besides; None while one is not answered."""
        doing, offer = answer.doing, answer.offer
        for setting in offer.without(doing):
            can = [one for one in offer.empty if can_take(one, setting, doing) and self._is_of_its_type(setting, one)]
            to = self._place(answer, setting, can) if can else LEFT_OUT
            if not to:
                return None
            offer = Offer(offer.command, offer.fixed, {**offer.names, **({setting.id: to} if to != LEFT_OUT else {})})
        given = {one.id: self._value(answer, one) for one in offer.missing if one.is_listed}
        if None in given.values():
            return None
        return Offer(offer.command, {**offer.fixed, **{name: value for name, value in given.items() if value}}, offer.names)

    def _value(self, answer: Answer, setting: Setting) -> Listed | None:
        """The value picked for a setting there, one of too many to list with the command."""
        doing, command = answer.doing, answer.offer.command
        called = {one.text: one.called for one in setting.values}
        choice = self.between.add(Choice(
            self.between.key(NEEDS, f"{doing.use.key}>{command.id}:{setting.id}"), setting.called, f"{command.called}: {setting.called}",
            [Option(id_, called[id_]) for id_ in closest_first([doing.called], called)],
            ask=True, optional=True, note=f"For {doing.called}.", used_by=list(answer.by),
        ))
        return setting.value(choice.chosen) if choice.chosen else None

    def _of_its_types(self, doing: Doing, offer: Offer) -> Offer:
        """The same without a place for a child entity of another type than the rest has it as."""
        settings = offer.command.settings
        return Offer(offer.command, offer.fixed, {
            name: new for name, new in offer.names.items() if self._is_of_its_type(doing.setting(name), settings[new])
        })

    def _is_of_its_type(self, setting: Setting, there: Setting) -> bool:
        """Whether a child entity stays the type the rest has it as."""
        return not setting.child_type or self.between.types.get(setting.child_type, there.child_type) == there.child_type

    def _place(self, answer: Answer, setting: Setting, can: list[Setting]) -> str:
        """Which of the settings that ``can`` take it does, asked once for a
        command: its id, ``LEFT_OUT`` for none of them, empty without an answer."""
        was, now = answer.doing.command, answer.offer.command
        key = self.between.key(GIVES, f"{was.id}>{now.id}:{setting.id}")
        choice = self._placed.get(key) or self.between.add(Choice(
            key, setting.called, f"{was.called}: {setting.called}",
            [Option(one.id, one.called) for one in can] + ([] if any(one.is_required for one in can) else [Option(LEFT_OUT, "Leave it out")]),
            can[0].id if len(can) == 1 and can[0].is_required else "", ask=True, optional=True,
            note=f"Choose the setting of {now.called} it goes to.",
        ))
        self._placed[key] = choice
        choice.used_by += [one for one in answer.by if one not in choice.used_by]
        return choice.chosen if choice.chosen in {LEFT_OUT, *(one.id for one in can)} else ""


def _the_same_of(settings: list[Setting], was: Setting) -> str:
    """The one of ``settings`` that has the name of another, empty for none or for several."""
    found = [one.id for one in settings if one.named.is_same(was.named)]
    return found[0] if len(found) == 1 else ""


def _as_it_is(doing: Doing, there: There) -> Offer:
    """The same command on the same driver, each value as it is."""
    command = there.command(doing.use.command)
    return Offer(command, {}, {name: name for name in doing.command.settings if name in command.settings})


def _has_a_place(like: Offer, doing: Doing) -> bool:
    """Whether each number of what is done can go to a setting there."""
    numbers = [setting for setting, value in doing.written if value.is_plain_number]
    return not like.fixed and all(
        one.id in like.names or any(can_take(there, one, doing) for there in like.empty) for one in numbers
    )
