"""What runs each script in a collection, in words: a control or a macro's step
that calls one of its functions, and each function that runs by itself.

Shown beside the script of a collection that came in a file, before it is
added (``api/collection_answers``).
"""

from __future__ import annotations

from openavc.core.collection.file import Collection
from openavc.core.collection.names import SCRIPT, Ref
from openavc.core.collection.refs import References
from openavc.core.collection.script_part import handlers_in

_WHEN = {"on_state_change": "when {} changes", "on_event": "on the event {}"}


def runs_of(held: Collection) -> dict[str, list[str]]:
    """Each script by its id, with a line for each thing that runs it."""
    found: dict[str, dict[str, None]] = {id_: dict.fromkeys(_by_itself(script.source)) for id_, script in held.scripts.items()}

    def visit(ref: Ref, where: str) -> str:
        if ref.kind == SCRIPT and ref.name in found:
            found[ref.name][f"{where} runs {ref.child_type}."] = None
        return ref.name

    walk = References(visit)
    for page in held.all_pages():
        walk.page(page.model_dump(mode="json"))
    for macro in held.macros:
        walk.macro(macro.model_dump(mode="json"))
    return {id_: list(lines) for id_, lines in found.items()}


def _by_itself(source: str) -> list[str]:
    return [f"{h.name} runs by itself {_WHEN[kind].format(name)}." for h in handlers_in(source) for kind, name in h.listens]
