"""What a project has beside its pages, macros, variables and scripts that can
name one of them: its master elements, its settings, its page groups, its
monitors, its plugins and what it shares with other systems.

Asked by both ends of an add: a name one of these uses is never given to
something new (``core/collection_add``), and a part one of them uses stays when
the rest is taken out (``core/collection_take_out``).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, NamedTuple

from openavc.core.collection_refs import References, in_words
from openavc.core.project_loader import ProjectConfig


class Elsewhere(NamedTuple):
    """One of them in a person's words, its content, and the pages it lists.
    The content is read broadly, so anything it might use is found."""

    name: str
    held: dict[str, Any]
    pages: frozenset[str] = frozenset()

    def read(self, walk: References) -> None:
        walk.control({"id": "", **self.held})


def elsewhere(project: ProjectConfig) -> Iterator[Elsewhere]:
    ui = project.ui
    for master in ui.master_elements:
        held = master.model_dump(mode="json")
        yield Elsewhere(in_words(held), held, frozenset(master.pages if isinstance(master.pages, list) else ()))
    yield Elsewhere("Panel Settings", ui.settings.model_dump(mode="json"), frozenset({ui.settings.idle_page}))
    for group in ui.page_groups:
        yield Elsewhere(f"Page group {group.name}", {}, frozenset(group.pages))
    for monitor in project.monitors:
        yield Elsewhere(f"Monitor {monitor.label or monitor.key}", monitor.model_dump(mode="json"))
    for id_, plugin in project.plugins.items():
        yield Elsewhere(f"Plugin {id_}", plugin.model_dump(mode="json"))
    yield Elsewhere("Inter-System", project.isc.model_dump(mode="json"))
