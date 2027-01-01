"""One thing a collection connects to, as it is asked and answered."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from openavc.core.collection_names import Part
from openavc.drivers.usable_number import usable_number


class Option(NamedTuple):
    """One thing a choice can be, and what to know before choosing it."""

    id: str
    name: str
    note: str = ""


_AN_ID = re.compile(r"[A-Za-z0-9_-]+")


class Typed(NamedTuple):
    """A value a person writes in, where there is nothing to pick from: a
    number and how far it goes, or any text. With ``is_id`` it is the id of a
    child entity: a whole number of at least so many ``digits``, or a name,
    with ``before`` in front of it in the answer."""

    is_number: bool = False
    low: float | None = None
    high: float | None = None
    before: str = ""
    is_id: bool = False
    digits: int = 0

    def read(self, text: str) -> float | str | None:
        """The value some text is, None for one it cannot be."""
        if not self.is_number:
            return text if text and (not self.is_id or _AN_ID.fullmatch(text)) else None
        value = usable_number(text)
        return value if value is not None and self._goes_to(value) and not (self.is_id and value % 1) else None

    def _goes_to(self, value: float) -> bool:
        return (self.low is None or value >= self.low) and (self.high is None or value <= self.high)

    def answer(self, text: str) -> str | None:
        """The answer some text is, None for one it cannot be."""
        written = text.removeprefix(self.before)
        value = self.read(written)
        if value is None:
            return None
        return self.before + (str(int(value)).zfill(self.digits) if self.is_id and self.is_number else written)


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
    #: In a list of every one there is, which nobody chooses.
    listed: bool = False
    #: The controls, macros and scripts it is for.
    used_by: list[str] = field(default_factory=list)
    #: The parts of the project that wait for it, by kind and id, for what is not connected.
    waits_in: set[tuple[str, str]] = field(default_factory=set)
    #: Written in, and not picked from ``options``.
    typed: Typed | None = None

    def as_answer(self, answer: str) -> str | None:
        """An answer as it is kept, None for one it cannot have. The one worked
        out is one, also where there is no list to pick from yet."""
        if answer in {"", self.chosen, *(option.id for option in self.options)}:
            return answer
        return self.typed.answer(answer) if self.typed else None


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


#: What can be done about a :class:`Check` for a person: list all its device has,
#: in place of examples, or once the device has more than is listed.
LIST, LIST_MORE = "list", "list_more"
#: Or wait for its device to say that it has one, ``about`` being the key of the child entity (:func:`child_key`).
THERE = "there"


class Check(NamedTuple):
    """Something for a person to look at, and why: ``kind`` and ``id`` are the
    control, macro or script it is in, as the project calls it, ``about``
    marks what is said there (:func:`trace`): once that is no more, neither is
    this; ``function`` is the one it is in, of a script; and ``fix`` is what
    can be done about it for them (:data:`LIST`, :data:`THERE`)."""

    name: str
    note: str
    kind: str = ""
    id: str = ""
    about: str = ""
    function: str = ""
    fix: str = ""

    @property
    def part(self) -> Part:
        return Part(self.kind, f"{self.id}:{self.function}" if self.function else self.id)


def trace(*held: Any) -> str:
    """A short mark of something a control, a macro or a script does."""
    return hashlib.sha256(json.dumps(held, default=str).encode()).hexdigest()[:12]
