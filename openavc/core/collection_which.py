"""Which way another make of device does what a collection does with a command.

Every way there is is listed, the likeliest first (``core/collection_likely``).
The one that says the same is used, the likeliest is picked to be looked at
where it is clear enough, and the rest is left for a person to pick. Of several
that only have another number in them the first is asked, and what is picked for
it is taken for the rest where it has a place for the number that is another.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openavc.core.collection_alike import in_order
from openavc.core.collection_between import DOES, Between
from openavc.core.collection_carry import can_take
from openavc.core.collection_choice import Choice, Option
from openavc.core.collection_likely import ALL_BUT, THE_SAME, Near, the_likeliest
from openavc.core.collection_offer import Doing, Offer
from openavc.core.collection_places import Answer, Places
from openavc.core.collection_told import Use
from openavc.core.collection_ways import offers, sends_a_code, to_know, too_far


class Which:
    def __init__(self, between: Between, places: Places) -> None:
        self.between, self.places = between, places
        self._first: dict[tuple[Any, ...], tuple[Choice, Doing]] = {}  # the one asked of each family
        self._picked: dict[str, str] = {}  # the command picked for each, with one of the values it lists
        #: The keys of those picked with something they need to know not answered.
        self.half: set[str] = set()

    def way(self, doing: Doing, same: Offer | None, by: list[str]) -> Offer | None:
        """The way that is picked, ``same``, like the first of its family, or
        the likeliest, until somebody picks another. None too while something
        it needs to know has no answer."""
        held = {offer.id: self._of_its_types(doing, offer) for offer in [*offers(doing, self.between.there), *([same] if same else [])]}
        near = {id_: self._nearness(doing, offer) for id_, offer in held.items()}
        choice = self._choice(doing, held, near, by)
        if same and _has_every_child(held[same.id], doing):
            choice.chosen, choice.ask = same.id, not doing.command.named.is_surely(same.command.named)
        else:
            self._as_the_first(choice, doing, held)
            self._suggest(choice, near)
        choice.ask = choice.ask or bool(choice.chosen and too_far(doing, held[choice.chosen]))
        choice = self.between.add(choice)
        self._first.setdefault(doing.family, (choice, doing))
        return self._taken(choice, Answer(doing, held[choice.chosen], tuple(by))) if choice.chosen else None

    def map_types(self, use: Use, offer: Offer) -> None:
        """Which type of child entity stands for each of the collection's, by
        the first command that has a place for one."""
        for name, child_type in use.children:
            if name in offer.names:
                self.between.types.setdefault(child_type, offer.command.settings[offer.names[name]].child_type)

    def _taken(self, choice: Choice, answer: Answer) -> Offer | None:
        """The way that is picked, once all it needs to know is answered."""
        offer = self.places.filled(answer)
        if offer is None:
            self.half.add(choice.key)
            return None
        _say(choice, too_far(answer.doing, offer))
        self.map_types(answer.doing.use, offer)
        if offer.fixed:
            self._picked[answer.doing.use.command] = offer.command.id
        return offer

    # --- What there is to pick ---

    def _choice(self, doing: Doing, held: Mapping[str, Offer], near: Mapping[str, Near], by: list[str]) -> Choice:
        """The likeliest first, of those as likely one with a place for all of
        it and nothing more to know, and a command alone after the same with a
        value."""
        called = {id_: offer.called(doing) for id_, offer in held.items()}
        notes = {id_: to_know(doing, offer) for id_, offer in held.items()}
        with_a_value = {offer.command.id for offer in held.values() if offer.fixed}
        lacks = {id_: not self.places.has_all(doing, offer, is_said=False) for id_, offer in held.items()}
        ids = sorted(held, key=lambda id_: (-round(near[id_].much, 3), lacks[id_], bool(notes[id_]), id_ in with_a_value, in_order(called[id_])))
        return Choice(
            self.between.key(DOES, doing.use.key), doing.called, doing.called, [Option(id_, called[id_], notes[id_]) for id_ in ids],
            optional=True, used_by=by,
        )

    def _nearness(self, doing: Doing, offer: Offer) -> Near:
        """How close it is: half as much without a place for everything, and
        before any other for one more value of what was picked for the same command."""
        near = self.between.likely.way(doing, offer)
        if not self.places.has_all(doing, offer, is_said=near.says == THE_SAME):
            near = Near(near.much / 2)
        elif _is_doubtful(doing, offer, near):
            near = Near(near.much)
        is_picked = self._picked.get(doing.use.command) == offer.command.id
        return near._replace(much=near.much + 2 * is_picked)

    def _of_its_types(self, doing: Doing, offer: Offer) -> Offer:
        """The same without a place for a child entity of another type than the rest has it as."""
        settings = offer.command.settings
        lost = [name for name, new in offer.names.items() if not self.between.is_of_its_type(doing.setting(name), settings[new])]
        return offer if not lost else Offer(
            offer.command, offer.fixed, {name: new for name, new in offer.names.items() if name not in lost},
        )

    # --- What is picked before a person does ---

    def _as_the_first(self, choice: Choice, doing: Doing, held: Mapping[str, Offer]) -> None:
        """What was picked for the first of its family, where that has a place
        for the number. Until that is answered this one is not asked."""
        first, was = self._first.get(doing.family, (None, doing))
        like = held.get(first.chosen) if first else None
        if like and _has_a_place(like, doing, was):
            choice.chosen = like.id
        waits = first is not None and not first.chosen
        choice.ask = bool(choice.options) and not choice.chosen and not waits
        if first and waits:
            choice.note = f"Choose it for {(first.used_by or [first.name])[0]} first."

    def _suggest(self, choice: Choice, near: Mapping[str, Near]) -> None:
        if choice.ask and self.between.suggests:
            choice.chosen = the_likeliest(near) or ""


def _say(choice: Choice, note: str) -> None:
    """Say something more of what is chosen: how far a setting goes counts
    only once it is said which one the number goes to."""
    choice.options = [
        one._replace(note=f"{one.note} {note}".strip()) if one.id == choice.chosen and note not in one.note else one
        for one in choice.options
    ]


def _has_every_child(offer: Offer, doing: Doing) -> bool:
    """Whether each child entity it is given has a place there."""
    return not any(one.child_type for one in offer.without(doing))


def _is_doubtful(doing: Doing, offer: Offer, near: Near) -> bool:
    """One that would be sent a code of the other make, or that says less and
    does not say where everything goes, however close it is."""
    says_less = near.says == ALL_BUT and bool(offer.without(doing))
    return says_less or sends_a_code(doing, offer)


def _has_a_place(like: Offer, doing: Doing, first: Doing) -> bool:
    """Whether each number that is another one than the ``first`` has can go to
    a setting there: what became of the same number then goes for this one."""
    before, now = dict(first.use.written), dict(doing.use.written)
    numbers = [one for one, value in doing.written if value.is_plain_number and before.get(one.id) != now[one.id]]
    return not like.fixed and all(
        one.id in like.names or any(can_take(there, one, doing) for there in like.empty) for one in numbers
    )
