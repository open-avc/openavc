"""One of a collection's devices and the one that is in its place, while what
stands for what is worked out (``core/collection/stand_in``)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cached_property

from openavc.core.collection.choice import Choice, key_of
from openavc.core.collection.file import DeviceRole
from openavc.core.collection.likely import Likely
from openavc.core.collection.there import Setting, There

#: The kinds of question about what a device does and reports: the command, the
#: setting something goes to, a value a command there needs besides, the status,
#: and the value it is compared with.
DOES, GIVES, NEEDS, REPORTS, VALUE = "do", "setting", "with", "reading", "value"


@dataclass
class Between:
    """``role`` is the device the collection was saved with, known in it as
    ``id``, and ``there`` the one that is used. ``add`` takes each choice and
    gives it back with the programmer's answer in it."""

    id: str
    role: DeviceRole
    there: There
    is_same_driver: bool
    add: Callable[[Choice], Choice]
    #: The child entities there of one type, by their id, each with its name.
    children: Callable[[str], Mapping[str, str]] = lambda type_: {}
    #: Whether the likeliest is picked for a person to look at, or only what is sure.
    suggests: bool = True
    #: The type there that stands for each type of child entity the collection uses, those known already to begin with.
    types: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.is_same_driver:
            self.types = {type_: type_ for type_ in self.there.child_types}

    def key(self, kind: str, rest: str) -> str:
        return key_of(kind, self.id, rest)

    def was(self, reading: str) -> Setting:
        """A reading as the driver the collection was saved with has it."""
        return Setting.of(self.role, reading)

    @cached_property
    def likely(self) -> Likely:
        return Likely(self.there, self.was)

    def is_of_its_type(self, setting: Setting, there: Setting) -> bool:
        """Whether a child entity stays the type the rest has it as."""
        return not setting.child_type or self.types.get(setting.child_type, there.child_type) == there.child_type
