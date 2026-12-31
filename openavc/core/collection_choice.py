"""One thing a collection connects to, as it is asked and answered."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from openavc.drivers.usable_number import usable_number


class Option(NamedTuple):
    """One thing a choice can be, and what to know before choosing it."""

    id: str
    name: str
    note: str = ""


class Typed(NamedTuple):
    """A value a person writes in, where there is nothing to pick from: a
    number and how far it goes, or any text."""

    is_number: bool = False
    low: float | None = None
    high: float | None = None

    def read(self, text: str) -> float | str | None:
        """The value some text is, None for one it cannot be."""
        if not self.is_number:
            return text or None
        value = usable_number(text)
        is_in = value is not None and (self.low is None or value >= self.low) and (self.high is None or value <= self.high)
        return value if is_in else None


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
    #: The answer so far. With ``ask`` it is the likeliest, for a person to look at.
    chosen: str = ""
    ask: bool = False
    note: str = ""
    #: Kept as it was saved, with nothing here to check it against yet.
    unsure: bool = False
    #: Without an answer it stays as it was saved, and waits for nothing.
    optional: bool = False
    #: Connected already, and not to be chosen again: there to say what the rest is about.
    settled: bool = False
    #: The controls, macros and scripts it is for.
    used_by: list[str] = field(default_factory=list)
    #: The parts of the project that wait for it, by kind and id, for what is not connected.
    waits_in: set[tuple[str, str]] = field(default_factory=set)
    #: Written in, and not picked from ``options``.
    typed: Typed | None = None

    def can_be(self, answer: str) -> bool:
        """Whether an answer is one it can have. The one worked out is, also
        where there is no list to pick from yet."""
        if answer in {"", self.chosen, *(option.id for option in self.options)}:
            return True
        return self.typed is not None and self.typed.read(answer) is not None


def key_of(kind: str, role: str, rest: str = "") -> str:
    """The key of a choice about a device, or about something on it. An id
    with a colon in it is written without, since a key is read by its colons."""
    name = role.replace("%", "%25").replace(":", "%3A")
    return f"{kind}:{name}:{rest}" if rest else f"{kind}:{name}"


def device_key(role: str) -> str:
    return key_of("device", role)


def child_key(role: str, child_type: str, used: str) -> str:
    return key_of("child", role, f"{child_type}:{used}")


def child_of(key: str) -> tuple[str, str, str]:
    """The device a child entity's key names, with its type and its id."""
    _kind, _role, child_type, used = key.split(":", 3)
    return role_of(key), child_type, used


#: What a choice can be about that is outside any device.
_OUTSIDE = ("group", "page", "control")


def role_of(key: str) -> str:
    """The collection's device a choice is about, itself or something on it,
    empty for one that is about none."""
    kind, name, *_rest = key.split(":")
    return "" if kind in _OUTSIDE else name.replace("%3A", ":").replace("%25", "%")


def without_role(key: str) -> str:
    """The key of something on a device, whichever that is."""
    kind, _role, *rest = key.split(":")
    return ":".join([kind, *rest])


def with_role(key: str, role: str) -> str:
    kind, _, rest = key.partition(":")
    return key_of(kind, role, rest)


def outside_key(kind: str, name: str) -> str:
    return f"{kind}:{name}"


class Check(NamedTuple):
    """Something for a person to look at, and why: ``kind`` and ``id`` are the
    control, macro or script it is in, as the project calls it, and ``about``
    marks what is said there (:func:`trace`): once that is no more, neither is this."""

    name: str
    note: str
    kind: str = ""
    id: str = ""
    about: str = ""


def trace(*held: Any) -> str:
    """A short mark of something a control, a macro or a script does."""
    return hashlib.sha256(json.dumps(held, default=str).encode()).hexdigest()[:12]
