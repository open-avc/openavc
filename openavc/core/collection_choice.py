"""One thing a collection connects to, as it is asked and answered."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple


class Option(NamedTuple):
    """One thing a choice can be, and what to know before choosing it."""

    id: str
    name: str
    note: str = ""


@dataclass
class Choice:
    """One thing outside the collection it connects to. ``key`` is how an
    answer names it (``device:projector``, ``child:dsp:zone:2``), ``called``
    what it was called where the collection was made, and ``name`` that and
    what kind of thing it is."""

    key: str
    called: str
    name: str
    options: list[Option]
    chosen: str = ""
    ask: bool = False
    note: str = ""
    #: Kept as it was saved, with nothing here to check it against yet.
    unsure: bool = False
    #: Without an answer it stays as it was saved, and waits for nothing.
    optional: bool = False


class Check(NamedTuple):
    """Something a person has to look at after adding: what it is, and why."""

    name: str
    note: str
