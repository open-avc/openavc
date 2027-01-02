"""What a collection needs of the project it is added to: everything it asks of
each device (``core/collection/wants``), and each page and control it names and
does not hold.

:func:`walked` is the walk of a collection's own content, which adding it goes
through too.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from openavc.core.collection.file import Collection, DeviceRole
from openavc.core.collection.names import CONTROL, PAGE, Ref, Shape
from openavc.core.collection.refs import CallRoles, References
from openavc.core.collection.runs import Held, Runs
from openavc.core.collection.script import ScriptNames, call_roles
from openavc.core.collection.wants import Want, Wants


@dataclass
class Needs:
    by: dict[str, Want] = field(default_factory=dict)
    outside: list[Ref] = field(default_factory=list)


def needs_of(collection: Collection) -> Needs:
    names: dict[str, set[str]] = {PAGE: set(), CONTROL: set()}

    def visit(ref: Ref, where: str) -> str:
        if ref.kind in names:
            names[ref.kind].add(ref.name)
        return ref.name

    wants, runs = Wants(shapes(collection)), runs_in(collection)
    walked(collection, wants.references(visit, call_roles=roles_in(collection)))
    for id_, script in collection.scripts.items():
        ScriptNames(script.source, wants.references(visit), collection.devices.__contains__, runs.called(id_)).rewritten()
    held = {PAGE: {page.id for page in collection.pages}, CONTROL: controls_in(collection)}
    return Needs(wants.by, [Ref(kind, name) for kind, used in names.items() for name in sorted(used - held[kind])])


def controls_in(collection: Collection) -> set[str]:
    return {element.id for page in collection.all_pages() for element in page.elements}


def runs_in(collection: Collection) -> Runs:
    return Runs(Held(
        [page.model_dump(mode="json") for page in collection.all_pages()],
        [macro.model_dump(mode="json") for macro in collection.macros],
        {id_: script.source for id_, script in collection.scripts.items()},
    ))


def shapes(collection: Collection) -> Callable[[str], Shape]:
    """What each device a collection uses takes, from the collection itself."""
    held = {id_: shape_of(role) for id_, role in collection.devices.items()}
    return lambda device: held.get(device) or Shape()


def shape_of(role: DeviceRole) -> Shape:
    types = {type_: {"id_format": held.id_format} for type_, held in role.children.items()}
    return Shape(types, role.child_params, role.child_readings)


def roles_in(collection: Collection) -> CallRoles:
    """What each argument of a script call names, by the collection's own scripts."""
    def roles(call: Mapping[str, Any], references: References) -> Mapping[str, Ref]:
        script = collection.scripts.get(str(call.get("script")))
        return call_roles(script.source, call, references, collection.devices.__contains__) if script else {}

    return roles


def walked(collection: Collection, references: References) -> dict[str, Any]:
    """The collection's pages, macros and variables as plain JSON, each name in
    them given to ``references``."""
    content = {
        "controls": collection.controls.model_dump(mode="json") if collection.controls else None,
        "pages": [page.model_dump(mode="json") for page in collection.pages],
        "macros": [macro.model_dump(mode="json") for macro in collection.macros],
        "variables": [variable.model_dump(mode="json") for variable in collection.variables],
    }
    for page in pages_of(content):
        references.page(page)
    for macro in content["macros"]:
        references.macro(macro)
    for variable in content["variables"]:
        references.variable(variable)
    return content


def pages_of(content: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The selection, when there is one, and the whole pages."""
    return [page for page in (content["controls"], *content["pages"]) if page]
