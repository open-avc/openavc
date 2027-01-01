"""How the collection routes answer: what the Programmer draws, lists and asks."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NamedTuple

from openavc.core.collection.calls import runs_of
from openavc.core.collection.children import child_words
from openavc.core.collection.choice import LIST, Check, Choice
from openavc.core.collection.controls import Controls
from openavc.core.collection.file import Collection
from openavc.core.collection.in_use import in_use
from openavc.core.collection.place import spans
from openavc.core.collection.problems import Left
from openavc.core.collection.record import Part, words
from openavc.core.collection.names import CHILD, CONTROL, DEVICE, GROUP, IMAGE, MACRO, PAGE, SCRIPT, THEME, VARIABLE, in_words
from openavc.core.collection.room import Room
from openavc.core.collection.save import Saved
from openavc.core.collection.shelf import Kept
from openavc.core.collection.script_part import left_out_of
from openavc.core.collection.take_out import TakeOut
from openavc.core.collection.whereabouts import connected_to, pages_of, uses_of
from openavc.core.project_loader import AddedCollection


def summary(kept: Kept) -> dict[str, Any]:
    """One collection in a list. ``misfits`` is what the driver it is in does
    not have any more."""
    held = kept.collection
    return {
        "id": held.id, "name": held.name, "description": held.description,
        "version": kept.version, "changed": kept.changed, "unread": kept.unread and bool(held.scripts),
        "misfits": places(kept.misfits), "changed_here": False,
        **_holds(held),
    }


def places(checks: Iterable[Check]) -> list[dict[str, str]]:
    """Each place in a collection with what there is to say of it."""
    return [{"name": one.name, "note": one.note} for one in checks]


def _holds(held: Collection) -> dict[str, Any]:
    """What is in it, counted, the devices it uses and the size it lands at."""
    return {
        "counts": {
            CONTROL: len(held.controls.elements) if held.controls else 0, PAGE: len(held.pages),
            MACRO: len(held.macros), SCRIPT: len(held.scripts), VARIABLE: len(held.variables), IMAGE: len(held.images), THEME: len(held.themes),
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
    """What draws it: its pages, the selection first, its images, the themes
    its pages have for their own, and what its controls show in use."""
    pages = [page.model_dump(mode="json") for page in held.all_pages()]
    return {"pages": pages, "images": held.images, "themes": held.themes, "state": in_use(held)}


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
            {**_named(room, kind, id_, uses), "without": _without(saved.collection, room, kind, id_)}
            for (kind, id_), uses in saved.used_by.items() if kind not in (DEVICE, CHILD, GROUP) and _is_in(saved.collection, kind, id_)
        ],
        "left_out": [{**left._asdict(), "control": on_page.get(left.where, "")} for left in saved.left_out],
        "offers": [offer._asdict() for offer in saved.offers],
        "to_check": [one._asdict() for one in saved.to_check],
    }


def _named(room: Room, kind: str, id_: str, uses: list[str]) -> dict[str, Any]:
    """One thing that is saved too, with what uses it: a control with the very name it has is said to be one."""
    name = _name(room, kind, id_)
    return {"kind": kind, "id": id_, "name": name, "used_by": [f"the control {one}" if one == name else one for one in uses]}


def _without(held: Collection, room: Room, kind: str, id_: str) -> list[str]:
    """The functions of a script that nothing here runs, which stay behind."""
    return left_out_of(room.source(id_), held.scripts[id_].source) if kind == SCRIPT else []


def _is_in(held: Collection, kind: str, id_: str) -> bool:
    return id_ in {
        MACRO: {macro.id for macro in held.macros}, VARIABLE: {variable.id for variable in held.variables},
        PAGE: {page.id for page in held.pages}, SCRIPT: set(held.scripts), IMAGE: set(held.images), THEME: set(held.themes),
    }.get(kind, ())


def _name(room: Room, kind: str, id_: str) -> str:
    return words(room, Part(kind, id_))


def choice_answer(choice: Choice) -> dict[str, Any]:
    kind = choice.key.partition(":")[0]
    return {
        "key": choice.key, "kind": kind, "name": choice.name, "chosen": choice.chosen, "ask": choice.ask, "settled": choice.settled,
        "note": choice.note, "unsure": choice.unsure, "used_by": choice.used_by, "options": [option._asdict() for option in choice.options],
        "typed": choice.typed._asdict() if choice.typed else None,
    }


class Stands(NamedTuple):
    """How one add stands: its record, what is still not connected, what is
    left to do on the devices it is on, and the controls each is on."""

    record: AddedCollection
    waiting: list[Choice]
    left: Left
    controls: Controls

    def answer(self) -> dict[str, Any]:
        """That, with what it brought, by kind, and what a person has to look
        at. ``controls`` are those that something left to do is on, by way of
        a macro or a script too."""
        return {
            "id": self.record.id, "name": self.record.name,
            "parts": {kind: list(ids) for kind, ids in self.record.parts.items()},
            "waiting": [{**choice_answer(choice), "controls": self.controls.of(choice.waits_in)} for choice in self.waiting],
            "problems": self._each_once(self.left.problems), "to_check": self._each_once(self.left.to_check),
            "can_connect": bool(self.waiting or self.left.to_choose),
        }

    def _each_once(self, checks: list[Check]) -> list[dict[str, Any]]:
        """Each as it is said, one said of two things in the same place once.
        ``choose`` is on what is put right by choosing where it is connected,
        and ``list`` on a matrix that can list all its device has."""
        said: dict[Check, set[Part]] = {}
        for one in checks:
            said.setdefault(one._replace(about=""), set()).update(self.left.parts(one))
        return [
            {"name": one.name, "note": one.note, "kind": one.kind, "id": one.id,
             "choose": one in self.left.to_choose, "list": one.fix == LIST, "controls": self.controls.of(parts)}
            for one, parts in said.items()
        ]


def listed_answer(room: Room, stands: Stands, driver: str) -> dict[str, Any]:
    """One that has been added, as the list of them tells it from another of
    the same name: where it is, what it is on, the collection it was added from
    and the name of the ``driver`` that one is in."""
    record = stands.record
    return {
        **stands.answer(), "pages": pages_of(room, record), "uses": uses_of(room, record),
        "devices": list(connected_to(room, record)), "collection": record.collection, "driver": driver,
    }


def take_out_answer(done: TakeOut) -> dict[str, Any]:
    goes = [{"kind": part.kind, "name": name} for part, name in done.names.items()]
    return {"goes": goes, "stays": [stays._asdict() for stays in done.stays], "changed": done.changed, "undo": done.undo}
