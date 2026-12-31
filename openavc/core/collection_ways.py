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

from openavc.core.collection_carry import by_name, can_take, carried, to_carry
from openavc.core.collection_offer import Doing, Offer
from openavc.core.collection_there import Command, Listed, Setting, There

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
    return [way for way in found.values() if _can_be_done(doing, way)]


def _values(command: Command, base: Offer) -> list[dict[str, Listed]]:
    """What the settings that list their values can be given: one for each it
    needs, every way there is, or one for any of them when it needs none."""
    listing = [one for one in command.settings.values() if one.is_listed and one.id not in base.names.values()]
    needed = [one for one in listing if one.is_required]
    if needed:
        return _every_way(needed) or [{}]
    return [{}, *(way for one in listing for way in _every_way([one]))]


def _every_way(needed: list[Setting]) -> list[dict[str, Listed]]:
    """Each with each, none when there are too many to look through."""
    if prod(len(one.values) for one in needed) > _MOST_WAYS:
        return []
    return [dict(zip((one.id for one in needed), values)) for values in product(*(one.values for one in needed))]


def _can_be_done(doing: Doing, way: Offer) -> bool:
    """Whether something the collection sends can go to each setting the
    command needs. One with too many values to list each is picked without."""
    left = [setting for id_, setting in doing.command.settings.items() if id_ not in way.names]
    return all(len(one.values) > _MOST_WAYS or any(can_take(one, setting, doing) for setting in left) for one in way.missing)
