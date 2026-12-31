"""One of a collection's devices and the one that is in its place, while what
stands for what is worked out (``core/collection_stand_in``)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from openavc.core.collection_choice import Choice, key_of
from openavc.core.collection_file import DeviceRole
from openavc.core.collection_there import There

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
    #: The type there that stands for each type of child entity the collection uses, those known already to begin with.
    types: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.is_same_driver:
            self.types = {type_: type_ for type_ in self.there.child_types}
        else:
            self.types = dict(self.types)

    def key(self, kind: str, rest: str) -> str:
        return key_of(kind, self.id, rest)
