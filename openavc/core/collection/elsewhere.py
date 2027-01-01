"""What a project has beside its pages, macros, variables and scripts that can
name one of them: its master elements, its settings, its page groups, its
monitors, its plugins, what it shares with other systems, and the code of its
custom controls.

Asked by both ends of an add: a name one of these uses is never given to
something new (``core/collection/add``), and a part one of them uses stays when
the rest is taken out (``core/collection/take_out``).

Read broadly, so anything it might use is found. A plugin's settings and a
custom control's code are read as words: nothing here says which of them is a
macro, so one that is the same as an id is taken for it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, NamedTuple

from openavc.core.collection.names import in_words
from openavc.core.collection.refs import References
from openavc.core.collection.room import Room
from openavc.ui.custom_file_uses import custom_file_places, holder_phrase

_WORD = re.compile(r"[\w-]+")

#: The sections read a part at a time below, or by whoever asks here.
_READ_APART = frozenset({
    "openavc_version", "project", "ui", "macros", "variables", "scripts", "monitors", "plugins", "added_collections",
})


class Elsewhere(NamedTuple):
    """One of them in a person's words, its content, the pages it lists, and
    the words in it that may be an id."""

    name: str
    held: dict[str, Any] = {}
    pages: frozenset[str] = frozenset()
    words: frozenset[str] = frozenset()

    def read(self, walk: References) -> None:
        walk.control({"id": "", **self.held})


def elsewhere(room: Room) -> Iterator[Elsewhere]:
    project, ui = room.project, room.project.ui
    for master in ui.master_elements:
        held = master.model_dump(mode="json")
        yield Elsewhere(in_words(held), held, frozenset(master.pages if isinstance(master.pages, list) else ()))
    yield Elsewhere("Panel Settings", ui.settings.model_dump(mode="json"), frozenset({ui.settings.idle_page}))
    for group in ui.page_groups:
        yield Elsewhere(f"Page group {group.name}", pages=frozenset(group.pages))
    for monitor in project.monitors:
        yield Elsewhere(f"Monitor {monitor.label or monitor.key}", monitor.model_dump(mode="json"))
    for id_, plugin in project.plugins.items():
        held = plugin.model_dump(mode="json")
        yield Elsewhere(f"Plugin {id_}", held, words=frozenset(_texts(held["config"])))
    for section in type(project).model_fields.keys() - _READ_APART:
        yield Elsewhere(_SECTIONS.get(section, "The project"), {"held": project.model_dump(mode="json", include={section})})
    for page, use in custom_file_places(project):
        yield Elsewhere(f"The code of {holder_phrase(page, use)}", words=frozenset(_WORD.findall(room.files.code(use.file))))


_SECTIONS = {"settings": "Settings", "devices": "A device", "device_groups": "A device group", "isc": "Inter-System"}


def _texts(held: Any) -> Iterator[str]:
    """Every text in some settings."""
    if isinstance(held, str):
        yield held
    for inner in held.values() if isinstance(held, dict) else held if isinstance(held, list) else ():
        yield from _texts(inner)
