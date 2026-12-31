"""What another make of device is told in the place of each command a
collection sends.

What says the same is used without asking (``core/collection_ways``). Any
other is a question, one for each different thing the collection does, with the
closest listed first and never chosen. Of several that only have another number
in them, the first is asked, and what is picked for it is taken for the rest
where it can be. What is left without an answer stays as it was saved.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from openavc.core.collection_alike import closest_first
from openavc.core.collection_between import DOES, GIVES, Between
from openavc.core.collection_carry import can_take
from openavc.core.collection_choice import Choice, Option
from openavc.core.collection_offer import Doing, Offer
from openavc.core.collection_rows import as_one
from openavc.core.collection_there import Setting, There
from openavc.core.collection_told import Said, Told, Use, uses_of
from openavc.core.collection_ways import offers, sure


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
        """The command to write in the place of one, None where it stays as it was saved."""
        uses = uses_of(told, self.between.role.child_params.get(told.command, {}))
        found = [answer.offer for use in uses if (answer := self.answers.get(use))]
        return as_one(told, found) if len(found) == max(sum(map(len, told.rows.values())), 1) else None

    # --- Which way ---

    def _the_same(self, doing: Doing) -> Offer | None:
        if self.between.is_same_driver and doing.use.command in self.there.defined:
            return _as_it_is(doing, self.there)
        return sure(doing, self.there)

    def _asked(self, doing: Doing, same: Offer | None, by: list[str]) -> Offer | None:
        """The way that is picked, ``same`` or like the first of its family
        until somebody picks another."""
        held = {offer.id: offer for offer in [*offers(doing, self.there), *([same] if same else [])]}
        choice = self._choice(doing, held, by)
        if same:
            choice.chosen = same.id
        else:
            self._as_the_first(choice, doing)
        choice = self.between.add(choice)
        self._first.setdefault(doing.family, choice)
        if not choice.chosen:
            return None
        offer = self._with_the_rest(Answer(doing, held[choice.chosen], tuple(by)))
        self._map_types(doing.use, offer)
        if offer.fixed:
            self._picked[doing.use.command] = offer.command.id
        return offer

    def _choice(self, doing: Doing, held: Mapping[str, Offer], by: list[str]) -> Choice:
        """The closest first, a command alone after the same with a value, and
        before all of those the other values of what was picked for another
        value of the same command."""
        called, picked = {id_: offer.called(doing) for id_, offer in held.items()}, self._picked.get(doing.use.command)
        alone = {id_ for id_, offer in held.items() if not offer.fixed and any(other.startswith(f"{id_}?") for other in held)}
        in_order = sorted(closest_first([doing.called], called, alone), key=lambda id_: held[id_].command.id != picked)
        return Choice(
            self.between.key(DOES, doing.use.key), doing.called, doing.called, [Option(id_, called[id_]) for id_ in in_order],
            optional=True, used_by=by,
        )

    def _as_the_first(self, choice: Choice, doing: Doing) -> None:
        """What was picked for the first of its family, where that only has the
        number to carry. Until that is answered this one is not asked."""
        first = self._first.get(doing.family)
        if first and "?" not in first.chosen and any(one.id == first.chosen for one in choice.options):
            choice.chosen = first.chosen
        waits = first is not None and not first.chosen
        choice.ask = bool(choice.options) and not choice.chosen and not waits

    def _map_types(self, use: Use, offer: Offer | None) -> None:
        """Which type of child entity stands for each of the collection's, by
        the first command that has a place for one."""
        for name, child_type in use.children if offer else ():
            if name in offer.names:
                self.between.types.setdefault(child_type, offer.command.settings[offer.names[name]].child_type)

    # --- A place for every setting ---

    def _with_the_rest(self, answer: Answer) -> Offer:
        """The same with a place for each setting whose name does not say which it is."""
        doing, offer = answer.doing, answer.offer
        names = {
            name: new for name, new in offer.names.items()
            if self._is_of_its_type(doing.setting(name), offer.command.settings[new])
        }
        for setting in _has_to_go(answer, names):
            taken = {*offer.fixed, *names.values()}
            there = [one for id_, one in offer.command.settings.items() if id_ not in taken]
            can = [one for one in there if can_take(one, setting, doing) and self._is_of_its_type(setting, one)]
            names |= self._place(answer, setting, can) if can else {}
        return Offer(offer.command, offer.fixed, names)

    def _is_of_its_type(self, setting: Setting, there: Setting) -> bool:
        """Whether a child entity stays the type the rest has it as."""
        return not setting.child_type or self.between.types.get(setting.child_type, there.child_type) == there.child_type

    def _place(self, answer: Answer, setting: Setting, can: list[Setting]) -> dict[str, str]:
        """Which of the settings that ``can`` take it does, asked once for a command."""
        was, now = answer.doing.command, answer.offer.command
        key = self.between.key(GIVES, f"{was.id}>{now.id}:{setting.id}")
        choice = self._placed.get(key) or self.between.add(Choice(
            key, setting.called, f"{was.called}: {setting.called}", [Option(one.id, one.called) for one in can],
            can[0].id if len(can) == 1 and can[0].is_required else "", ask=True, optional=True,
            note=f"Choose the setting of {now.called} it goes to.",
        ))
        self._placed[key] = choice
        choice.used_by += [one for one in answer.by if one not in choice.used_by]
        return {setting.id: choice.chosen} if choice.chosen in {one.id for one in can} else {}


def _as_it_is(doing: Doing, there: There) -> Offer:
    """The same command on the same driver, each value as it is."""
    command = there.command(doing.use.command)
    return Offer(command, {}, {name: name for name in doing.command.settings if name in command.settings})


def _has_to_go(answer: Answer, names: Mapping[str, str]) -> Iterable[Setting]:
    """The settings whose value is lost without a place: one that is written
    is not, once another was picked for what it does."""
    written = dict(answer.doing.use.written) if answer.offer.fixed else {}
    return [one for name, one in answer.doing.command.settings.items() if name not in names and name not in written]
