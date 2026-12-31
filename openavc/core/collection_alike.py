"""Whether two names say the same: ``preset_recall`` and ``Recall Preset``,
``hdmi1`` and ``HDMI 1``.

A name is its words, whatever joins them, in any alphabet. Their order counts
where it says something: next to a number, and around ``to`` and ``from``
(``1x2`` is not ``2x1``, and ``PC to TV`` is not ``TV to PC``). A plus or a
minus is a word too (``Zoom +``, ``-10 dB``), and the dash that only joins
(``HDMI-1``) is not.

:class:`Named` is a thing as a driver names it: the id it goes by and the label a
person reads. Two are the same when either says the same, unless the labels
have another number or sign in them (``zoom``, one called Zoom + and one
Zoom). The values a driver lists are stricter (:func:`is_same_value`): the
label decides, since ``1`` is HDMI 1 on one device and VGA on another.
Names that are only close are never taken for one another
(:func:`closest_first` lists those first, for a person to pick from).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Container, Iterable, Mapping
from functools import lru_cache
from typing import NamedTuple

from openavc.drivers.truth_words import read_truth

_LETTERS, _DIGITS = r"[^\W\d_]+", r"\d+"
_DASH = "[-\u2212\u2013]"
#: ``-10``, ``Vol -``, ``Zoom - (slow)``, and a plus anywhere.
_SIGN = rf"\+|(?:(?<=\s)|(?<=\()|(?<![\s\S])){_DASH}(?=\d)|{_DASH}(?=\s*(?:$|[()]))"
_WORD = re.compile(f"{_SIGN}|{_LETTERS}|{_DIGITS}")
#: Where a word starts inside another: ``setInput``, and not ``dB``.
_STEP = re.compile(r"(?<=[a-z])(?=[A-Z][a-z])|(?<=[a-z]{2})(?=[A-Z])")
_ORDERED = frozenset({"to", "from"})
#: The fewest letters that make a value a word, and not a code of the device's own.
_WORD_LETTERS = 3

Said = tuple[str, ...]


@lru_cache(maxsize=16384)
def said(name: str) -> Said:
    """What a name says: its words, sorted where their order says nothing."""
    plain = _STEP.sub(" ", unicodedata.normalize("NFKC", name)).casefold()
    words = [_one(word) for word in _WORD.findall(plain)]
    in_order = any(word.isdecimal() or word in _ORDERED for word in words)
    return tuple(words if in_order else sorted(words))


def _one(word: str) -> str:
    if word.isdecimal():
        return word.lstrip("0") or "0"
    return word if word.isalpha() or word == "+" else "-"


class Named(NamedTuple):
    """One thing as a driver names it, ``label`` empty when it gives none."""

    id: str
    label: str = ""

    def is_same(self, other: Named) -> bool:
        if _is_one(self.id, other.id):
            return not (self.label and other.label) or _counts(self.label) == _counts(other.label)
        return _is_one(self.label or self.id, other.label or other.id)


def is_same_value(one: Named, other: Named) -> bool:
    """The same for two values a driver lists: their labels are, or one that
    has none is a word that says it."""
    if one.label and other.label:
        return _is_one(one.label, other.label)
    return any(_is_one(mine, its) for mine in _value_names(one) for its in _value_names(other))


def _value_names(one: Named) -> tuple[str, ...]:
    is_word = sum(map(str.isalpha, one.id)) >= _WORD_LETTERS or read_truth(one.id) is not None and not one.id.isdecimal()
    return tuple(filter(None, (one.label, one.id if is_word or not one.label else "")))


def _is_one(mine: str, its: str) -> bool:
    return said(mine) == said(its) != ()


def _counts(name: str) -> Said:
    """The numbers and signs in a name."""
    return tuple(word for word in said(name) if not word.isalpha())


def the_same(one: Named, others: Iterable[Named], same: Callable[[Named, Named], bool] = Named.is_same) -> str:
    """The id of the only one of ``others`` that says the same, empty for none or several."""
    found = [other.id for other in others if same(one, other)]
    return found[0] if len(found) == 1 else ""


def closest_first(names: Iterable[str], others: Mapping[str, str], less: Container[str] = ()) -> list[str]:
    """The ids of ``others``, those with the most words of ``names`` first,
    each in ``less`` after all that have as many."""
    wanted = _words(names)
    close = {id_: _shared(wanted, _words((id_, called))) - (id_ in less) / 2 for id_, called in others.items()}
    return sorted(others, key=lambda id_: (-close[id_], others[id_].casefold()))


def _words(names: Iterable[str]) -> frozenset[str]:
    return frozenset(word for name in names for word in said(name))


def _shared(wanted: frozenset[str], its: frozenset[str]) -> float:
    """How close it is: the words both have, a little less for each one that only it has."""
    return len(wanted & its) - len(its - wanted) / 100
