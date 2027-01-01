"""One command for everything a control sends with it: a button's one value, or
every row of a dropdown, a list or a matrix.

A control has one command for all of its rows, so what stands for them has to
be one command too, with one setting that is another for each row. Where each
row needs a command of its own there is none, and it stays as it was saved.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

from openavc.core.collection.offer import Offer
from openavc.core.collection.told import Said, Told


class _Rows(NamedTuple):
    """Where what is listed for one setting goes: the setting there, what each
    row is now, and the rest of what the command is given."""

    to: str
    rows: tuple[Any, ...]
    names: Mapping[str, str]
    values: Mapping[str, Any]


def as_one(told: Told, offers: Sequence[Offer]) -> Said | None:
    """``offers`` are what stands for the command, or for each row in turn."""
    first = offers[0]
    if not told.rows:
        return Said(first.command.id, first.names, _sent(first))
    held = _placed(told, offers) if len({one.command.id for one in offers}) == 1 else {}
    whole = [({**rows.names, name: rows.to}, rows.values) for name, rows in held.items()]
    if len(held) < len(told.rows) or whole.count(whole[0]) < len(whole):
        return None
    names, values = whole[0]
    listed = {rows.to: told.params[name] for name, rows in held.items()}
    return Said(
        first.command.id, {name: new for name, new in names.items() if name not in held},
        {**values, **listed}, {name: rows.rows for name, rows in held.items()},
    )


def _placed(told: Told, offers: Sequence[Offer]) -> dict[str, _Rows]:
    """What becomes of the rows listed for each setting that has one place for them."""
    at, found = 0, dict[str, _Rows]()
    for name, rows in told.rows.items():
        its = offers[at:at + len(rows)]
        at += len(rows)
        if _is_one_way(its) and (one := _of_rows(name, rows, its)):
            found[name] = one
    return found


def _of_rows(name: str, rows: tuple[Any, ...], offers: Sequence[Offer]) -> _Rows | None:
    """The rows as they are in the setting that takes them, or as what each is given there."""
    first = offers[0]
    if name in first.names:
        return _Rows(first.names[name], rows, first.names, _sent(first))
    to = _what_differs(offers)
    if to is None:
        return None
    rest = {id_: value for id_, value in _sent(first).items() if id_ != to}
    return _Rows(to, tuple(one.fixed[to].value for one in offers), first.names, rest)


def _is_one_way(offers: Sequence[Offer]) -> bool:
    """Whether they only have another value in the same setting."""
    ways = [(one.names, one.fixed.keys()) for one in offers]
    return all(way == ways[0] for way in ways)


def _what_differs(offers: Sequence[Offer]) -> str | None:
    """The one setting that is given something else for each row."""
    fixed = offers[0].fixed
    differs = [id_ for id_ in fixed if len({one.fixed[id_].text for one in offers}) > 1] or list(fixed)
    return differs[0] if len(differs) == 1 else None


def _sent(offer: Offer) -> dict[str, Any]:
    return {name: value.value for name, value in offer.fixed.items()}
