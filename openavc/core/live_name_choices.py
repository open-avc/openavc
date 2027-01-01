"""Whose name a control can show as its live name (``ui/live_names``): the child
entities its own actions and values name, the likeliest first, and what the one
it has is called.

The Builder lists these above every other value, so the source a button routes
is there to pick by name. On a control that is its words, as a source button
is, what it picks comes first, and on any other what it works: a Dropdown of
sources is called what the output it feeds is. Each of that Dropdown's choices
has one of its own, the source it sends, whether one command sends them all or
each has an action of its own (``row_names``). A control that works none yet,
as one just put on the page, is offered every one there is.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from typing import Any, NamedTuple

from openavc.core.collection_children import child_words, children_of
from openavc.core.collection_lists import Lists
from openavc.core.collection_names import CHILD, PICK, Ref, mapping
from openavc.core.collection_room import Room
from openavc.core.condition_eval import match_key
from openavc.core.ui_events import VALUE_MAP_ENTRIES, action_slots
from openavc.ui.live_names import ROWS, SLOT, NameKey, key_of, name_key, plain

#: The controls whose words are the control.
_WORDS_ARE_IT = frozenset({"button", "page_nav", "camera_preset"})


class NameChoice(NamedTuple):
    """A child entity's name: its key, what it is called with its type and
    number, and the device it is in."""

    key: str
    words: str
    device: str


def _sent(one: NameChoice | None) -> dict[str, str] | None:
    return one and one._asdict()


class NameChoices(NamedTuple):
    """All a control being edited is offered: its own, each of its rows', every
    one there is where it or its rows have none, and whose each name it has is,
    None for a key that is no child entity's name."""

    own: list[NameChoice]
    rows: list[NameChoice | None]
    every: list[NameChoice]
    chosen: dict[str, NameChoice | None]

    def as_sent(self) -> dict[str, Any]:
        """As the editor is answered."""
        return {
            "choices": [_sent(one) for one in self.own],
            "rows": [_sent(one) for one in self.rows],
            "every": [_sent(one) for one in self.every],
            "chosen": {key: _sent(one) for key, one in self.chosen.items()},
        }


def choices_for(room: Room, element: Mapping[str, Any], chosen: Iterable[str]) -> NameChoices:
    """What a control being edited is offered, ``chosen`` being the keys of the names it has."""
    own, rows = name_choices(room, element), row_names(room, element)
    finds_all = own and (not rows or any(rows))
    return NameChoices(own, rows, [] if finds_all else every_name(room), {key: chosen_name(room, key) for key in chosen})


def name_choices(room: Room, element: Mapping[str, Any]) -> list[NameChoice]:
    """One for each child entity the control's own actions and values name."""
    found = _named_by(room, element)
    picks_first = element.get("type") in _WORDS_ARE_IT
    ordered = sorted(found, key=lambda of: found[of] != picks_first)
    return [choice for of in ordered if (choice := _choice(room, of)) is not None]


def chosen_name(room: Room, key: str) -> NameChoice | None:
    """The one whose name ``key`` is, None for any other key."""
    of = name_key(key, lambda device: room.shape(device).child_types)
    return _choice(room, of) if of else None


def every_name(room: Room) -> list[NameChoice]:
    """Each child entity in the project, device by device: of a type whose
    names its device gives, or with a name typed for it."""
    return [
        _called(room, NameKey(device, child_type, child), definition, name)
        for device in room.devices
        for child_type, definition in room.shape(device).child_types.items()
        for child, name in children_of(room, device, child_type).items()
        if name or definition.get("label_field")
    ]


def row_names(room: Room, element: Mapping[str, Any]) -> list[NameChoice | None]:
    """Whose name each choice of a Dropdown or typed row of a List stands for:
    one for each row, None for a row that is no child entity. It is what the
    control's commands send for the row, or what the row's own action works."""
    rows = next((held for name in ROWS if isinstance(held := element.get(name), list) and held), [])
    found = _by_what_is_sent(room, element)
    own = _by_own_action(room, element)
    for row in rows:
        key = match_key(own, mapping(row).get("value"))
        if key is not None:
            found.setdefault(id(row), own[key])
    return [_choice(room, found[id(row)]) if id(row) in found else None for row in rows]


def _by_what_is_sent(room: Room, element: Mapping[str, Any]) -> dict[int, NameKey]:
    """The child entity each row's value is to a command given it, by the row's place."""
    found: dict[int, NameKey] = {}
    for ref, sent in Lists(room.walk(lambda ref, where: ref.name), element, "").of_children():
        for row in sent:
            child = room.shape(ref.device).child_text(ref.child_type, row["value"])
            if child is not None:
                found.setdefault(id(row), NameKey(ref.device, ref.child_type, child))
    return found


def _by_own_action(room: Room, element: Mapping[str, Any]) -> dict[Any, NameKey]:
    """The child entity each value's own action is about, where a control has
    one for each: one the others do not all work, as they do the output they
    all feed, and one it picks before any other."""
    worked = {
        slot.key: _named_by(room, {"bindings": {"do": {"press": slot.actions}}})
        for slot in action_slots(element) if slot.kind == VALUE_MAP_ENTRIES and slot.actions
    }
    by_all = set.intersection(*map(set, worked.values())) if len(worked) > 1 else set()
    apart = {value: {of: picks for of, picks in found.items() if of not in by_all} for value, found in worked.items()}
    return {value: max(found, key=lambda of: found[of]) for value, found in apart.items() if found}


def _named_by(room: Room, element: Mapping[str, Any]) -> dict[NameKey, bool]:
    """Each one it names, in its order, with whether it only picks it, as a route's source."""
    found: dict[NameKey, bool] = {}

    def visit(ref: Ref, where: str) -> str:
        if ref.kind == CHILD:
            of = NameKey(ref.device, ref.child_type, ref.name)
            found[of] = found.get(of, True) and ref.use == PICK
        return ref.name

    room.walk(visit).control({"id": "", **_without_its_name(element)})
    return found


def _without_its_name(element: Mapping[str, Any]) -> dict[str, Any]:
    """The control as the walk may write in it, without the live name it has:
    that is the choice, and nothing the control works."""
    held = deepcopy(dict(element))
    show = mapping(held.get("bindings")).get("show")
    if isinstance(show, dict):
        show.pop(SLOT, None)
    return held


def _choice(room: Room, of: NameKey) -> NameChoice | None:
    definition = room.shape(of.device).child_types.get(of.child_type)
    if of.device not in room.devices or definition is None:
        return None
    return _called(room, of, definition, children_of(room, of.device, of.child_type).get(of.child, ""))


def _called(room: Room, of: NameKey, definition: Mapping[str, Any], name: str) -> NameChoice:
    words = child_words(_type_words(of.child_type, definition), of.child, name)
    return NameChoice(key_of(of, definition), words, room.devices[of.device].name)


def _type_words(child_type: str, definition: Mapping[str, Any]) -> str:
    """What the driver calls the type on screen, where that is another word than its own id for it."""
    label = str(definition.get("label") or "")
    return label if plain(label) not in ("", plain(child_type.replace("_", " "))) else child_type
