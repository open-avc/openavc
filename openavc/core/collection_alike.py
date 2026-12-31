"""Which of a list of names is meant by another one: ``preset_recall`` for
``recall_preset``, ``HDMI 1`` for ``hdmi_1``.

Names are compared as words, in any order. The same words are the same thing.
One that only has more words, or fewer, is a guess for a person to look at,
made only when there is one: ``mute_on`` may be ``audio_mute_on``, and is
never ``mute_off``. A bare number says nothing: a device's ``02`` need not be
another's input 2.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from functools import lru_cache
from typing import NamedTuple

_WORD = re.compile(r"[a-z]+|\d+")
_STEP = re.compile(r"([a-z])([A-Z])")


class Alike(NamedTuple):
    """The id of the one meant, empty for none, and whether it says the same."""

    id: str = ""
    sure: bool = False


@lru_cache(maxsize=4096)
def words(name: str) -> frozenset[str]:
    return frozenset(word.lstrip("0") or "0" for word in _WORD.findall(_STEP.sub(r"\1 \2", name).lower()))


def _said(names: Iterable[str]) -> set[frozenset[str]]:
    return {its for its in map(words, names) if not all(word.isdecimal() for word in its)}


def alike(names: Iterable[str], others: Mapping[str, str]) -> Alike:
    """The one of ``others``, each with its label, that any of ``names`` means."""
    wanted = _said(names)
    said = {id_: _said((id_, label)) for id_, label in others.items()}
    same = [id_ for id_, its in said.items() if its & wanted]
    if len(same) == 1:
        return Alike(same[0], sure=True)
    near = [id_ for id_, its in said.items() if _is_near(wanted, its)]
    return Alike(near[0]) if not same and len(near) == 1 else Alike()


def _is_near(wanted: set[frozenset[str]], its: set[frozenset[str]]) -> bool:
    return any(a < b or b < a for a in wanted for b in its)


def closest_first(names: Iterable[str], others: Mapping[str, str]) -> list[str]:
    """The ids of ``others``, those with the most words of ``names`` first."""
    wanted = _all_words(names)
    return sorted(others, key=lambda id_: (-len(wanted & _all_words((id_, others[id_]))), others[id_].casefold()))


def _all_words(names: Iterable[str]) -> frozenset[str]:
    return frozenset().union(*_said(names))
