"""What does not start by itself: the triggers and the listeners of a
collection that is open to be changed (``core/collection_edit``). What it was
saved from may be in the same project, and would then do everything twice.
A control still runs its macros and calls its scripts, to try them."""

from __future__ import annotations

from openavc.core.collection_names import MACRO, SCRIPT
from openavc.core.project_loader import ProjectConfig

__all__ = ["MACRO", "SCRIPT", "at_rest"]


def at_rest(project: ProjectConfig, kind: str) -> set[str]:
    """The macros, or the scripts, of the collections that are open."""
    return {id_ for record in project.added_collections if record.editing for id_ in record.parts.get(kind, ())}
