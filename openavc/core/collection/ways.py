"""The ways to do what a collection does on another make of device: the one
that says the same, where there is one, and everything there is to pick from
where there is not.

:func:`sure` is the one that is the same through and through: the same name,
the same values by their labels, and a place for every setting.
"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import product
from math import prod

from openavc.core.collection.carry import by_name, can_take, carried, to_carry
from openavc.core.collection.offer import Doing, Offer
from openavc.core.collection.scale import scale_of
from openavc.core.collection.there import Command, Listed, Setting, There

#: The most ways of giving a command its values that are listed one by one.
_MOST_WAYS = 100


def sure(doing: Doing, there: There) -> Offer | None:
    """The one that says the same as ``doing`` in every part, or None."""
    command = there.same_command(doing.command.named)
    if command is None:
        return None
    offer, placed = by_name(doing, command)
    return offer if not offer.missing and placed == doing.command.settings.keys() else None


def offers(doing: Doing, there: There) -> Iterator[Offer]:
    """Every way to do something there: each command, once for each value it lists."""
    for command in there.commands:
        yield from _ways(doing, command)


def _ways(doing: Doing, command: Command) -> list[Offer]:
    base, _placed = by_name(doing, command)
    values = _values(command, base)
    says_enough = not base.missing or len(values) == 1
    found = {base.id: base} if base.fixed and says_enough else {}
    names: dict[tuple[str, ...], dict[str, str]] = {}  # the same whatever the values are
    for fixed in values:
        if tuple(fixed) not in names:
            goes_along = to_carry(doing) if fixed else doing.command.settings.values()
            names[tuple(fixed)] = carried(doing, command, fixed, goes_along)
        way = Offer(command, fixed, names[tuple(fixed)])
        found.setdefault(way.id, way)
    return list(found.values())


def _values(command: Command, base: Offer) -> list[dict[str, Listed]]:
    """What the settings that list their values can be given: one for each it
    needs, every way there is, or one for any of them when it needs none."""
    listing = [one for one in command.settings.values() if one.is_listed and one.id not in base.names.values()]
    needed = [one for one in listing if one.is_required]
    if needed:
        return _every_way(needed) or [{}]
    return [{}, *(way for one in listing for way in _every_way([one]))]


def _every_way(needed: list[Setting]) -> list[dict[str, Listed]]:
    """Each with each, none when there are too many to look through: the
    values are asked for then, once the command is picked."""
    if prod(len(one.values) for one in needed) > _MOST_WAYS:
        return []
    return [dict(zip((one.id for one in needed), values)) for values in product(*(one.values for one in needed))]


# --- What it would not do ---


def to_know(doing: Doing, way: Offer) -> str:
    """What a person has to know before picking a way to do it: what is not
    sent, what it asks for, what is given nothing, and a number it does not take."""
    return " ".join([*_not_sent(doing, way), *_asked_for(doing, way), *_given_nothing(doing, way), too_far(doing, way)]).strip()


def _not_sent(doing: Doing, way: Offer) -> Iterator[str]:
    lost = [one for one in way.without(doing) if doing.given(one) is None]
    nowhere = [one.called for one in lost if not any(can_take(there, one, doing) for there in way.empty)]
    if nowhere:
        yield f"{_and(nowhere)} {'is' if len(nowhere) == 1 else 'are'} not sent."


def _asked_for(doing: Doing, way: Offer) -> Iterator[str]:
    """What it needs that nothing the collection sends can be."""
    lost = way.without(doing)
    needs = [one.called for one in way.missing if not any(can_take(one, setting, doing) for setting in lost)]
    if needs:
        yield f"Also asks for {_and(needs)}."


def _given_nothing(doing: Doing, way: Offer) -> Iterator[str]:
    free = [one for one in way.empty if not one.is_required and not _has_its_own(way, one)]
    lost = way.without(doing)
    nothing = [one.called for one in free if not any(can_take(one, setting, doing) for setting in lost)]
    if nothing:
        yield f"Nothing is sent for {_and(nothing[:_MOST_SAID])}."


#: How many settings that are given nothing are named.
_MOST_SAID = 2


def _and(names: list[str]) -> str:
    return " and ".join(names)


def _has_its_own(way: Offer, setting: Setting) -> bool:
    """Whether the driver has a value for a setting that is given none."""
    definition = way.command.defined.get(setting.id)
    return isinstance(definition, dict) and definition.get("default") not in (None, "")


def sends_a_code(doing: Doing, way: Offer) -> bool:
    """Whether a number goes along that says something on the other make
    alone: one of a list, or one the setting there does not go to."""
    return any(one.is_listed for one, _value in _goes_along(doing, way)) or bool(too_far(doing, way))


def _goes_along(doing: Doing, way: Offer) -> list[tuple[Setting, Listed]]:
    return [one for one in doing.written if one[0].id in way.names]


def too_far(doing: Doing, way: Offer) -> str:
    """How far it goes, where it would be given a number that it does not take."""
    return " ".join(_too_far(doing, way))


def _too_far(doing: Doing, way: Offer) -> Iterator[str]:
    """How far each setting goes that would be given a number outside it."""
    for setting, value in _goes_along(doing, way):
        scale = scale_of(way.command.settings[way.names[setting.id]])
        if scale and not scale.has(value.text):
            yield f"It takes {scale}, not {value.called}."
