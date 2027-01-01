"""What an add has not set yet on a device that is another make than the one it
was saved with, read from the project as it is.

What has no answer when a collection is added, or connected, is written under
a name nothing has (``core/not_connected``), with everything in it as the
collection had it: ``not_connected_set_mute`` with its own ``state``, the
reading ``device.amp.not_connected_input``, a value ``not_connected_1``, the
child entity types of the old driver (``not_connected_area``). Everything else
is the new device's already. :class:`Unset` tells the two apart and reads the
first kind back in the collection's words, so that it can be asked again
(``core/collection/connect``) and said in them (``core/collection/problems``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property

from openavc.core.collection.between import REPORTS
from openavc.core.collection.choice import with_role
from openavc.core.collection.file import DeviceRole
from openavc.core.collection.names import READING, Ref
from openavc.core.collection.needs import shape_of
from openavc.core.collection.offer import Doing
from openavc.core.collection.room import Room
from openavc.core.collection.there import Setting
from openavc.core.collection.told import Shown, Told, Use, as_text, uses_of
from openavc.core.not_connected import closed_name, is_open
from openavc.core.project_loader import AddedCollection, MadeFor


@dataclass(frozen=True)
class Unset:
    """One such device, by its ``id``. ``made`` is what the record keeps of it."""

    id: str
    made: MadeFor

    @cached_property
    def role(self) -> DeviceRole:
        """The device the collection was saved with."""
        return DeviceRole.model_validate(self.made.role)

    @property
    def answers(self) -> dict[str, str]:
        """What is answered already, by the choice's key."""
        return {with_role(key, self.id): chosen for key, chosen in self.made.answers.items()}

    @property
    def begun(self) -> dict[str, str]:
        """What was picked, and has still a value to be given, by the choice's key."""
        return {with_role(key, self.id): chosen for key, chosen in self.made.begun.items()}

    # --- In the collection's words, None or nothing for what is set ---

    def told(self, told: Told) -> Told | None:
        return told._replace(command=closed_name(told.command)) if is_open(told.command) else None

    def uses(self, told: Told) -> list[Use]:
        """What a command that is not set does, one for each thing it has no answer for."""
        uses = uses_of(told, self.role.child_params.get(told.command, {}))
        return [use for use in uses if f"do:{use.key}" not in self.made.answers]

    def chosen(self, told: Told) -> list[str]:
        """The commands picked for what one that is not set does."""
        uses = uses_of(told, self.role.child_params.get(told.command, {}))
        return [self.made.answers[key].partition("?")[0] for use in uses if (key := f"do:{use.key}") in self.made.answers]

    def called(self, use: Use) -> str:
        return Doing.of(use, self.role).called

    def ref(self, ref: Ref) -> Ref | None:
        """A reading, or a child entity something is to be done with."""
        if ref.kind == READING:
            return ref._replace(name=closed_name(ref.name)) if is_open(ref.name) else None
        if is_open(ref.child_type):
            return ref._replace(name=closed_name(ref.name), child_type=closed_name(ref.child_type))
        types = [old for old, new in self.made.types.items() if new == ref.child_type] if is_open(ref.name) else []
        name = closed_name(ref.name)
        known = [old for old in types if old in self.role.children and name in self.role.children[old].used]
        return ref._replace(name=name, child_type=(known or types)[0]) if types else None

    def shown(self, shown: Shown) -> list[Shown]:
        """What a value is compared with: under a reading that is not set, or
        itself not set, for each reading of the collection's it may be of."""
        if is_open(shown.reading):
            return [shown._replace(reading=closed_name(shown.reading))]
        if not is_open(shown.value):
            return []
        value = closed_name(shown.value)
        was = [key.partition(":")[2] for key, new in self.made.answers.items() if key.startswith(f"{REPORTS}:") and new == shown.reading]
        return sorted((shown._replace(reading=one, value=value) for one in was), key=lambda one: not self.reading(one.reading).lists(value))

    def reading(self, reading: str) -> Setting:
        return Setting.of(self.role, reading)

    def value(self, shown: Shown) -> str:
        """A value that is not set, as a person knows it."""
        return self.reading(shown.reading).value(as_text(shown.value)).called


def unset_in(room: Room, record: AddedCollection) -> dict[str, Unset]:
    """The devices an add is on that are not what it was saved with and are
    still here, their drivers too."""
    return {id_: Unset(id_, made) for id_, made in record.made_for.items() if id_ in room.devices and room.info(id_)}


def knowing(room: Room, others: Mapping[str, Unset], waited: Mapping[str, DeviceRole] | None = None) -> Room:
    """The same project, with what each device that is not in it yet takes
    (``waited``), and what the old makes of ``others`` took."""
    shapes = {name: shape_of(role) for name, role in (waited or {}).items()}
    return Room(room.project, room.installed, room.files, waited={
        **shapes, **{id_: room.shape(id_).beside(shape_of(one.role)) for id_, one in others.items()},
    })
