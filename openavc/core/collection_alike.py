"""Whether two names say the same: ``preset_recall`` and ``Recall Preset``,
``hdmi1`` and ``HDMI 1``.

A name is its words, whatever joins them, in any alphabet. Their order counts
where it says something: next to a number, and around a word that sets one
thing against another (``1x2`` is not ``2x1``, ``PC to TV`` is not ``TV to
PC``, nor ``Camera over Laptop`` the other way about). A sign or a symbol is a
word too (``Zoom +``, ``-10 dB``, ``Skip >>``), and the dash that only joins
(``HDMI-1``) is not.

:class:`Named` is a thing as a driver names it: the id it goes by and the label a
person reads. Two are the same when their labels say the same, or their ids do
and the labels do not each say something else (``mute``, one called Audio Mute
and one Picture Mute). Where only one label says more, it is the same and worth
a look (:meth:`Named.is_surely`). The values a driver lists are stricter
(:func:`is_same_value`): the label decides, since ``1`` is HDMI 1 on one device
and VGA on another. Names that are only close are never taken for one another here:
what is likely the same is ``core/collection_likely``'s to say.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Container, Iterable, Mapping
from functools import lru_cache
from typing import NamedTuple

_LETTERS, _DIGITS = r"[^\W\d_]+", r"\d+"
_DASH = "[-\u2212\u2013]"
#: ``-10``, ``- 10``, ``Vol -``, ``Zoom - (slow)``.
_SIGN = rf"(?:(?<=\s)|(?<=\()|(?<![\s\S])){_DASH}(?=\s*\d)|{_DASH}(?=\s*(?:$|[()]))"
#: A plus, an arrow: anything that is no letter, digit, space or punctuation.
_SYMBOL = r"[+<>=~^|\u00ab\u00bb]|[^\w\s\x00-\x7f\u2010-\u2027\u2030-\u205e\u3000-\u303f\u2212]"
_WORD = re.compile(f"{_SIGN}|{_LETTERS}|{_DIGITS}|{_SYMBOL}")
#: Where a word starts inside another: ``setInput``, and not ``dB``.
_STEP = re.compile(r"(?<=[a-z])(?=[A-Z][a-z])|(?<=[a-z]{2})(?=[A-Z])")
_ORDERED = frozenset({"to", "from", "over", "under", "in", "into", "on", "onto", "before", "after", "with", "by", "and"})
#: What a label says of any command, and so of none.
ANY_COMMAND = frozenset({"set", "select", "choose", "send"})

Said = tuple[str, ...]


@lru_cache(maxsize=16384)
def said(name: str) -> Said:
    """What a name says: its words, sorted where their order says nothing."""
    words = [_one(word) for word in _words_in(name)]
    in_order = any(not word.isalpha() or word in _ORDERED for word in words[1:])
    return tuple(words if in_order else sorted(words))


def _words_in(name: str) -> list[str]:
    return _WORD.findall(_STEP.sub(" ", unicodedata.normalize("NFKC", name)).casefold())


def _one(word: str) -> str:
    if word.isdecimal():
        return word.lstrip("0") or "0"
    return "-" if re.fullmatch(_DASH, word) else word


class Named(NamedTuple):
    """One thing as a driver names it, ``label`` empty when it gives none."""

    id: str
    label: str = ""

    def is_same(self, other: Named) -> bool:
        if self.is_surely(other):
            return True
        apart = _is_one(self.id, other.id) and self._counts() == other._counts()
        return apart and not (self._more() and other._more())

    def is_surely(self, other: Named) -> bool:
        """Whether nothing in the names says that they are two."""
        if _is_one(self.id, other.id) and self._counts() == other._counts():
            return self._more() == other._more()
        return _is_one(self.label or self.id, other.label or other.id)

    def _more(self) -> frozenset[str]:
        """What the label says that the id does not."""
        return frozenset(said(self.label)) - set(said(self.id)) - ANY_COMMAND

    def _counts(self) -> Said:
        """The numbers and signs in the label, or in the id where it has none."""
        return tuple(word for word in said(self.label or self.id) if not word.isalpha())


def is_same_value(one: Named, other: Named) -> bool:
    """The same for two values a driver lists: what a person reads for each,
    the value itself where it has no label, is the very same."""
    return _in_a_row(one.label or one.id) == _in_a_row(other.label or other.id) != ()


@lru_cache(maxsize=16384)
def _in_a_row(name: str) -> Said:
    return tuple(_one(word) for word in _words_in(name))


def _is_one(mine: str, its: str) -> bool:
    return said(mine) == said(its) != ()


def the_same(one: Named, others: Iterable[Named], same: Callable[[Named, Named], bool] = Named.is_same) -> str:
    """The id of the only one of ``others`` that says the same, empty for none or several."""
    found = [other.id for other in others if same(one, other)]
    return found[0] if len(found) == 1 else ""


def closest_first(names: Iterable[str], others: Mapping[str, str], less: Container[str] = ()) -> list[str]:
    """The ids of ``others``, those with the most words of ``names`` first,
    each in ``less`` after all that have as many, and any that are as close as
    each other in the order a person counts (Cue 2 before Cue 10)."""
    wanted = _words(names)
    close = {id_: _shared(wanted, _words((id_, called))) - (id_ in less) / 2 for id_, called in others.items()}
    return sorted(others, key=lambda id_: (-close[id_], in_order(others[id_])))


@lru_cache(maxsize=16384)
def in_order(name: str) -> tuple[tuple[int, int, str], ...]:
    """What to sort a name by, as a person counts."""
    pieces = re.split(r"(\d+)", name.casefold())
    return tuple((0, int(piece), "") if piece.isdecimal() else (1, 0, piece) for piece in pieces if piece)


def _words(names: Iterable[str]) -> frozenset[str]:
    return frozenset().union(*map(said, names))


def _shared(wanted: frozenset[str], its: frozenset[str]) -> float:
    """How close it is: the words both have, a little less for each one that only it has."""
    return len(wanted & its) and len(wanted & its) - len(its - wanted) / 100
