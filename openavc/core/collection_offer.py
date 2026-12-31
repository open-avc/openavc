"""One thing a collection does to a device, and one way to do it on another.

What a command does with each value it lists is a thing of its own here:
``Set Mute: On`` can be ``Mute On`` on another device, and the other way about.
Which ways there are is ``core/collection_ways``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any
from urllib.parse import urlencode

from openavc.core.collection_file import CommandInfo, DeviceRole
from openavc.core.collection_there import Command, Listed, Setting
from openavc.core.collection_told import Use


@dataclass(frozen=True)
class Doing:
    """One use, with what the collection kept of the driver it was saved with."""

    use: Use
    command: Command

    @classmethod
    def of(cls, use: Use, role: DeviceRole) -> Doing:
        info = role.command_info.get(use.command) or CommandInfo()
        given = [*(name for name, _value in use.written), *use.running, *(name for name, _type in use.children)]
        return cls(use, Command.saved(use.command, info, dict(use.children), given))

    @cached_property
    def written(self) -> list[tuple[Setting, Listed]]:
        return [(self.setting(name), self.setting(name).value(value)) for name, value in self.use.written]

    def given(self, setting: Setting) -> Listed | None:
        """The value written for a setting, None for one worked out as it runs."""
        return next((value for one, value in self.written if one is setting), None)

    def setting(self, name: str) -> Setting:
        return self.command.settings[name]

    @property
    def called(self) -> str:
        """``Set Mute: On``, as a person knows it."""
        return in_words(self.command, [(setting, value.called) for setting, value in self.written])

    @property
    def family(self) -> tuple[Any, ...]:
        """The same for one that only has another number in it: what is used
        for the one is likely used for the other. A number that stands for one
        of a list is no such number."""
        words = [(setting.id, value.text) for setting, value in self.written if setting.is_listed or not value.is_plain_number]
        return (self.use.command, *words, *(name for name, _value in self.use.written), self.use.running, self.use.children)


@dataclass(frozen=True)
class Offer:
    """One way to do it: a command there, the values it is given for the
    settings that list theirs, and which of its settings takes each that is
    carried over."""

    command: Command
    fixed: Mapping[str, Listed] = field(default_factory=dict)
    names: Mapping[str, str] = field(default_factory=dict)

    @cached_property
    def id(self) -> str:
        held = sorted((name, value.text) for name, value in self.fixed.items())
        return self.command.id + (f"?{urlencode(held)}" if held else "")

    def called(self, doing: Doing) -> str:
        """The command with everything it would be sent."""
        carried = [(self.command.settings[self.names[s.id]], value.called) for s, value in doing.written if s.id in self.names]
        return in_words(self.command, [*((self.command.settings[name], one.called) for name, one in self.fixed.items()), *carried])

    @property
    def empty(self) -> list[Setting]:
        """The settings it is given nothing for."""
        filled = {*self.fixed, *self.names.values()}
        return [one for one in self.command.settings.values() if one.id not in filled]

    @property
    def missing(self) -> list[Setting]:
        """Those it has to be given."""
        return [one for one in self.empty if one.is_required]

    def without(self, doing: Doing) -> list[Setting]:
        """The settings whose value has no place in it: one that is written is
        not among them, once another was picked for what it does."""
        written = {name for name, _value in doing.use.written} if self.fixed else set()
        return [one for name, one in doing.command.settings.items() if name not in self.names and name not in written]


def in_words(command: Command, given: list[tuple[Setting, str]]) -> str:
    if len(given) == 1:
        return f"{command.called}: {_short(given[0][1])}"
    return command.called + (": " if given else "") + ", ".join(_said(setting.called, _short(value)) for setting, value in given)


def _said(setting: str, value: str) -> str:
    """``Priority High``, or the value alone where that says what it is of (``Priority 2``)."""
    return value if value.casefold().startswith(setting.casefold()) else f"{setting} {value}"


_WORDS = 40


def _short(text: str) -> str:
    return text if len(text) <= _WORDS else text[:_WORDS].rstrip() + "…"
