"""How the collection routes answer: what the Programmer draws, lists and asks."""

from __future__ import annotations

from typing import Any

from openavc.core.collection_add import Added
from openavc.core.collection_calls import runs_of
from openavc.core.collection_children import child_words
from openavc.core.collection_choice import Choice
from openavc.core.collection_file import Collection
from openavc.core.collection_library import Kept
from openavc.core.collection_place import spans
from openavc.core.collection_record import Part, words
from openavc.core.collection_refs import CHILD, CONTROL, DEVICE, GROUP, IMAGE, MACRO, PAGE, SCRIPT, VARIABLE, in_words
from openavc.core.collection_room import Room
from openavc.core.collection_save import Saved
from openavc.core.collection_take_out import TakeOut
from openavc.core.collection_whereabouts import pages_of, uses_of
from openavc.core.project_loader import AddedCollection


def summary(kept: Kept) -> dict[str, Any]:
    """One collection in a list."""
    held = kept.collection
    return {
        "id": held.id, "name": held.name, "description": held.description,
        "version": kept.version, "changed": kept.changed, "unread": kept.unread and bool(held.scripts),
        **_holds(held),
    }


def _holds(held: Collection) -> dict[str, Any]:
    """What is in it, counted, the devices it uses and the size it lands at."""
    return {
        "counts": {
            CONTROL: len(held.controls.elements) if held.controls else 0, PAGE: len(held.pages),
            MACRO: len(held.macros), SCRIPT: len(held.scripts), VARIABLE: len(held.variables), IMAGE: len(held.images),
        },
        "devices": [
            {"id": id_, "name": role.name, "driver": role.driver, "driver_name": role.driver_name,
             "children": [{"type": t, "names": [child_words(t, i, n) for i, n in uses.used.items()], "fixed": uses.fixed}
                          for t, uses in role.children.items()]}
            for id_, role in held.devices.items()
        ],
        "spans": spans(held.controls) if held.controls else {},
    }


def drawn(held: Collection) -> dict[str, Any]:
    """What draws it: its pages, the selection first, and its images."""
    return {"pages": [page.model_dump(mode="json") for page in held.all_pages()], "images": held.images}


def kept_answer(kept: Kept) -> dict[str, Any]:
    return {
        **summary(kept), **drawn(kept.collection),
        "scripts": {id_: script.source for id_, script in kept.collection.scripts.items()},
        "runs": runs_of(kept.collection),
    }


def preview_answer(saved: Saved, room: Room, page: str) -> dict[str, Any]:
    """What would be saved. A line about something left behind names the
    control it is on, when it is on the page being saved."""
    found = next((p for p in room.project.ui.pages if p.id == page), None)
    on_page = {in_words(e.model_dump()): e.id for e in reversed(found.elements)} if found else {}
    return {
        **_holds(saved.collection), **drawn(saved.collection),
        "contents": [
            {"kind": kind, "id": id_, "name": _name(room, kind, id_), "used_by": uses}
            for (kind, id_), uses in saved.used_by.items() if kind not in (DEVICE, CHILD, GROUP) and _is_in(saved.collection, kind, id_)
        ],
        "left_out": [{**left._asdict(), "control": on_page.get(left.where, "")} for left in saved.left_out],
        "offers": [offer._asdict() for offer in saved.offers],
        "to_check": [one._asdict() for one in saved.to_check],
    }


def _is_in(held: Collection, kind: str, id_: str) -> bool:
    return id_ in {
        MACRO: {macro.id for macro in held.macros}, VARIABLE: {variable.id for variable in held.variables},
        PAGE: {page.id for page in held.pages}, SCRIPT: set(held.scripts), IMAGE: set(held.images),
    }.get(kind, ())


def _name(room: Room, kind: str, id_: str) -> str:
    return words(room, Part(kind, id_))


def choice_answer(choice: Choice) -> dict[str, Any]:
    kind = choice.key.partition(":")[0]
    return {
        "key": choice.key, "kind": kind, "name": choice.name, "chosen": choice.chosen, "ask": choice.ask,
        "note": choice.note, "options": [option._asdict() for option in choice.options],
    }


def _came(record: AddedCollection, waiting: list[Choice]) -> dict[str, Any]:
    """What an add brought, by kind, and what is still not connected."""
    return {
        "id": record.id, "name": record.name,
        "parts": {kind: list(ids) for kind, ids in record.parts.items()},
        "waiting": [choice_answer(choice) for choice in waiting],
    }


def added_answer(record: AddedCollection, waiting: list[Choice], added: Added) -> dict[str, Any]:
    """The same of one just made, with what everything was connected to, which
    makes the very same add again, and what to check."""
    return {
        **_came(record, waiting), "connected": added.connected,
        "to_check": [*({"name": choice.name, "note": choice.note} for choice in added.unsure), *(one._asdict() for one in added.to_check)],
    }


def added_before_answer(record: AddedCollection, waiting: list[Choice]) -> dict[str, Any]:
    """The same of one made before the project last changed, when what it was
    connected to is not known any more."""
    return {**_came(record, waiting), "connected": None, "to_check": []}


def listed_answer(room: Room, record: AddedCollection, waiting: list[Choice]) -> dict[str, Any]:
    """One that has been added, as the list of them tells it from another of the same name."""
    return {**_came(record, waiting), "pages": pages_of(room, record), "uses": uses_of(room, record)}


def take_out_answer(done: TakeOut) -> dict[str, Any]:
    return {"goes": done.names, "stays": [stays._asdict() for stays in done.stays]}
