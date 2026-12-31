"""One thing a collection connects to, as it is asked and answered."""

from __future__ import annotations

from dataclasses import dataclass, field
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
    #: The controls, macros and scripts it is for.
    used_by: list[str] = field(default_factory=list)


def device_key(role: str) -> str:
    return f"device:{role}"


def child_key(role: str, child_type: str, used: str) -> str:
    return f"child:{role}:{child_type}:{used}"


def outside_key(kind: str, name: str) -> str:
    return f"{kind}:{name}"


class Check(NamedTuple):
    """Something for a person to look at, and why: ``kind`` and ``id`` are the
    control, macro or script it is in, as the project calls it."""

    name: str
    note: str
    kind: str = ""
    id: str = ""
