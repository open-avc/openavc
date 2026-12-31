"""One row of what a control lists, with what it is now for each command it
goes to. Where two need it to be different things it is what the first child
entity it stands for is, else as it was."""

from __future__ import annotations

from collections.abc import Mapping, Set
from dataclasses import dataclass, field
from typing import Any, NamedTuple

Row = dict[str, Any]


class Sent(NamedTuple):
    """One command that sends what the control lists: the rows each of its
    settings can be given, and the type of child entity it takes there."""

    node: dict[str, Any]
    rows: Mapping[str, list[Row]]
    children: Mapping[str, str]


class Now(NamedTuple):
    """What a row is for one command that sends it."""

    sent: Sent
    value: Any
    is_child: bool


@dataclass
class Taken:
    """One row, and what it is now for each command it goes to."""

    row: Row
    each: list[Now] = field(default_factory=list)

    @property
    def child(self) -> Now | None:
        return next((one for one in self.each if one.is_child), None)

    def apart(self) -> list[Now]:
        """Those that need another value than the first child entity it stands for."""
        return [one for one in self.each if self.child and one.value != self.child.value]

    def left(self) -> list[Now]:
        """Those that have it another way, where no two are the same."""
        is_one = self.child or all(one.value == self.each[0].value for one in self.each)
        return [] if is_one else [one for one in self.each if one.value != self.row["value"]]

    def now(self, left: Set[int]) -> Any:
        """Its value, with the commands in ``left`` staying as they are."""
        if self.child:
            return self.child.value
        kept = [one.value for one in self.each if id(one.sent.node) not in left]
        return kept[0] if kept else self.row["value"]
