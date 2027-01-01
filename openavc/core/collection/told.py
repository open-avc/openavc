"""What a piece of a project has a device do, and what it compares with what
the device reports: one record for each, as the walk meets it
(``core/collection/refs``).

:class:`Told` is one command as something gives it to a device: a control, a
macro's step, a script's call. :class:`Use` is what it comes to, the same for
every control that does it: ``Set Mute`` with ``On`` is one, with ``Off``
another, however many buttons do each. :class:`Said` is the command to write
in its place, and :class:`Shown` a value something a device reports is
compared with.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any, NamedTuple
from urllib.parse import urlencode


class Told(NamedTuple):
    """One command given to a device. ``rows`` are the values the control
    lists for a setting it gives as it runs, and ``kept`` says it stays as it
    is written whatever the device is: a script's, given its device by a
    control."""

    device: str
    command: str
    params: Mapping[str, Any]
    rows: Mapping[str, tuple[Any, ...]] = {}
    kept: bool = False


class Said(NamedTuple):
    """The command in its place: each setting that is carried over by its name
    there, the values it is given besides, and the rows the control lists now."""

    command: str
    names: Mapping[str, str]
    values: Mapping[str, Any] = {}
    rows: Mapping[str, tuple[Any, ...]] = {}

    @classmethod
    def same(cls, told: Told) -> Said:
        return cls(told.command, {name: name for name in told.params}, {}, told.rows)


class Shown(NamedTuple):
    """A value compared with something a device reports, a child entity's as
    ``zone.*.level``. ``is_any`` says it is looked at for whether it is on or
    holds anything at all, with ``value`` the True or False that comes to."""

    device: str
    reading: str
    value: Any
    is_any: bool = False


def told_the_same(told: Told, where: str) -> Said | None:
    """What is written in the place of a command when nothing is changed."""
    return Said.same(told)


def shown_the_same(shown: Shown, where: str) -> Any:
    return shown.value


class Use(NamedTuple):
    """One thing a device is told to do: the values written for the command's
    settings, as text, the settings given one as it runs, and those that name
    a child entity, each with its type."""

    command: str
    written: tuple[tuple[str, str], ...] = ()
    running: tuple[str, ...] = ()
    children: tuple[tuple[str, str], ...] = ()

    @property
    def key(self) -> str:
        held = [*self.written, *((name, "$") for name in self.running), *((name, "") for name, _type in self.children)]
        return self.command + (f"?{urlencode(held)}" if held else "")


def as_text(value: Any) -> str:
    """A value as text, the same for ``3``, ``3.0`` and ``"3"``."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def is_written(value: Any) -> bool:
    """Whether a value is there to read, and not worked out as it runs."""
    return isinstance(value, (str, int, float)) and not str(value).startswith("$")


def uses_of(told: Told, children: Mapping[str, str]) -> Iterator[Use]:
    """What a command comes to: one use, or one for each row the control lists.
    ``children`` is the type of each of its settings that names a child entity."""
    given = {name: value for name, value in told.params.items() if value not in (None, "")}
    rows = [{name: value} for name, held in told.rows.items() for value in held]
    for row in rows or [{}]:
        yield _use(told.command, given | row, children)


def _use(command: str, given: Mapping[str, Any], children: Mapping[str, str]) -> Use:
    plain = {name: value for name, value in given.items() if name not in children}
    written = {name: as_text(value) for name, value in plain.items() if is_written(value)}
    named = sorted((name, children[name]) for name in given if name in children)
    return Use(command, tuple(sorted(written.items())), tuple(sorted(plain.keys() - written.keys())), tuple(named))


