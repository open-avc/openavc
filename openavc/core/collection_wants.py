"""Everything a collection asks of each device it uses: what it has it do, what
it reads of it and what it compares that with, each once, with the controls,
macros and scripts that ask. What stands for each on another make of device is
worked out from this (``core/collection_stand_in``), and so is how much of it a
device can do.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection_names import CHILD, READING, Ref, Shape
from openavc.core.collection_refs import References
from openavc.core.collection_told import Said, Shown, Told, Use, as_text, uses_of


@dataclass
class Want:
    """What is asked of one device, each with what asks it."""

    does: dict[Use, list[str]] = field(default_factory=dict)
    reads: dict[str, list[str]] = field(default_factory=dict)
    #: By the reading and the value as text.
    shown: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    #: The readings looked at for whether they are on, or not, by the same.
    any: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    #: The child entities named, by their type and id.
    children: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    #: The commands that stay as they are written, whatever the device.
    kept: set[str] = field(default_factory=set)

    @property
    def commands(self) -> set[str]:
        return {use.command for use in self.does} | self.kept


class Wants:
    """The visitor of a walk that gathers them, by device."""

    def __init__(self, shape: Callable[[str], Shape]) -> None:
        self._shape = shape
        self.by: dict[str, Want] = {}

    def references(self, visit: Callable[[Ref, str], str], **more: Any) -> References:
        """A walk that gathers them, and hands every name to ``visit`` as well."""
        def both(ref: Ref, where: str) -> str:
            return visit(ref._replace(name=self.visit(ref, where)), where)

        return References(both, self._shape, tell=self.tell, shown=self.shown, **more)

    def of(self, device: str) -> Want:
        return self.by.setdefault(device, Want())

    def visit(self, ref: Ref, where: str) -> str:
        if ref.kind == READING:
            _note(self.of(ref.device).reads, ref.name, where)
        elif ref.kind == CHILD:
            _note(self.of(ref.device).children, (ref.child_type, ref.name), where)
        return ref.name

    def tell(self, told: Told, where: str) -> Said:
        self.asked(told, self._shape(told.device).child_params, where)
        return Said.same(told)

    def asked(self, told: Told, children: Mapping[str, Mapping[str, str]], where: str) -> None:
        """``children`` are the settings of each command that name a child entity, with its type."""
        want = self.of(told.device)
        if told.kept:
            want.kept.add(told.command)
        for use in () if told.kept else uses_of(told, children.get(told.command, {})):
            _note(want.does, use, where)

    def shown(self, shown: Shown, where: str) -> Any:
        want = self.of(shown.device)
        _note(want.any if shown.is_any else want.shown, (shown.reading, as_text(shown.value)), where)
        return shown.value


def _note(held: dict[Any, list[str]], what: Any, where: str) -> None:
    by = held.setdefault(what, [])
    if where and where not in by:
        by.append(where)
