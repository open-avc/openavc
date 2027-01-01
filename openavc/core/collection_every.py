"""A matrix that lists every encoder, output or zone its device has lists every
one of the device it is added for, each by the name that device gives it.

Saving notes such a list beside what the collection uses of the device
(``Children.every``): one whose rows are alike but for the one each is of, as
the set-up of a matrix writes them, with no name or action somebody gave one.
Adding makes the rows again from the device that is there (:func:`list_every`),
and nobody is asked about them (:func:`chosen_in`). While that device has not
said which it has, or there is none yet, the rows stay as they were saved, with
a line to look at that lists the device's own once it can (:func:`list_all`).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from typing import Any, NamedTuple

from openavc.core.collection_add import Added
from openavc.core.collection_children import children_of
from openavc.core.collection_choice import LIST, Check, child_key, device_key, trace
from openavc.core.collection_file import Children, Collection
from openavc.core.collection_lists import Lists
from openavc.core.collection_match import Match, match
from openavc.core.collection_names import CONTROL, Shape, in_words, mapping
from openavc.core.collection_needs import needs_of, shapes
from openavc.core.collection_record import DONE
from openavc.core.collection_refs import References
from openavc.core.collection_room import Room
from openavc.core.project_loader import AddedCollection, UIElement
from openavc.ui.matrix_inference import entry_label

_AXES = ("sources", "destinations")
#: What a row may say besides its value and its name, each a status of the one it is of.
_KEYS = {"label_key", "route_key", "audio_route_key"}

#: Each way to write the id of a child entity in a row, by its text in a state key.
_FORMS: tuple[Callable[[str], Any], ...] = (
    lambda text: int(text) if text.isdecimal() else None, lambda text: text, lambda text: str(int(text)) if text.isdecimal() else None,
)

_EXAMPLES = (
    "These rows are the ones it was made with, as examples. "
    "Once its device is connected, List them all puts in every one that device has."
)

Row = dict[str, Any]
#: The child entities of a type a device has, by their ids, with their names.
Has = Mapping[str, str]


class _Alike(NamedTuple):
    """One list of a matrix whose rows are alike: the control and which of its
    two lists, whose child entities, their ids, the names written in the rows,
    how a row writes an id, the statuses it reads, and the rows that are of
    none (``Off``), before the others and after."""

    control: str
    axis: str
    device: str
    child_type: str
    ids: list[str]
    names: list[str]
    form: Callable[[str], Any]
    keys: tuple[tuple[str, str], ...]
    others: tuple[list[Row], list[Row]]

    @property
    def type(self) -> tuple[str, str]:
        return self.device, self.child_type

    @property
    def mark(self) -> str:
        """Another one for any other list, whichever device it is of."""
        return trace(self.axis, self.ids, self.names)

    def is_named_by(self, has: Has, schema: Mapping[str, Any]) -> bool:
        """Whether nobody gave a row a name: it has none, or the one that the
        set-up of a matrix writes where no status is the name."""
        if not any(self.names):
            return True
        return "label_key" not in dict(self.keys) and self.names == self._names(self.ids, has, schema)

    def _names(self, ids: list[str], has: Has, schema: Mapping[str, Any]) -> list[str]:
        return [entry_label(has[text], schema, self.child_type, n, live=False) for n, text in enumerate(ids, 1)]

    def rows(self, has: Has, schema: Mapping[str, Any]) -> list[Row]:
        """The same list of what a device ``has``, in the order it is in when that is what it lists."""
        ids = self.ids if has.keys() == set(self.ids) else list(has)
        before, after = self.others
        return [*before, *(self._row(text, name) for text, name in zip(ids, self._names(ids, has, schema))), *after]

    def _row(self, text: str, name: str) -> Row:
        start = f"device.{self.device}.{self.child_type}.{text}."
        return {"value": self.form(text), **({"label": name} if any(self.names) else {}), **{key: start + reading for key, reading in self.keys}}


def _alike_on(element: Mapping[str, Any], walk: References, shape_of: Callable[[str], Shape]) -> Iterator[_Alike]:
    if element.get("type") != "matrix":
        return
    listed = list(Lists(walk, element, in_words(element)).of_children())
    for axis in _AXES:
        rows = mapping(element.get("matrix_config")).get(axis)
        of = {(ref.device, ref.child_type) for ref, held in listed if isinstance(rows, list) and list(map(id, held)) == list(map(id, rows))}
        if len(of) == 1:
            device, child_type = of.pop()
            texts = [shape_of(device).child_text(child_type, row["value"]) for row in rows]
            found = _read(rows, texts, f"device.{device}.{child_type}.")
            if found is not None:
                yield _Alike(element["id"], axis, device, child_type, *found)


def _read(rows: list[Row], texts: list[str | None], start: str) -> tuple[Any, ...] | None:
    """The ids a list is of and what its rows are, None where one says something the others do not."""
    of = [(text, row) for text, row in zip(texts, rows) if text]
    ids, first = [text for text, _ in of], next((n for n, text in enumerate(texts) if text), 0)
    forms = [form for form in _FORMS if all(_is_written(form(text), row["value"]) for text, row in of)]
    keys = {_keys(row, f"{start}{text}.") for text, row in of}
    if not forms or len(keys) != 1 or None in keys or len(set(ids)) != len(ids):
        return None
    others = [row for text, row in zip(texts[:first], rows)], [row for text, row in zip(texts[first:], rows[first:]) if not text]
    return ids, [str(row.get("label") or "") for _, row in of], forms[0], keys.pop(), others


def _is_written(form: Any, value: Any) -> bool:
    return type(form) is type(value) and form == value


def _keys(row: Row, start: str) -> tuple[tuple[str, str], ...] | None:
    said = {key: held for key, held in row.items() if held not in (None, "") and key not in ("value", "label")}
    if not said.keys() <= _KEYS or not all(str(held).startswith(start) for held in said.values()):
        return None
    return tuple(sorted((key, held.removeprefix(start)) for key, held in said.items()))


# --- In a collection ---


def _alike(collection: Collection) -> Iterator[_Alike]:
    shape_of = shapes(collection)
    walk = References(lambda ref, where: ref.name, shape_of)
    for page in collection.all_pages():
        for element in page.elements:
            yield from _alike_on(element.model_dump(mode="json"), walk, shape_of)


def _children(collection: Collection, one: _Alike) -> Children:
    return collection.devices[one.device].children[one.child_type]


def _is_every(collection: Collection, one: _Alike) -> bool:
    uses = _children(collection, one)
    return not uses.fixed and one.mark in uses.every.get(one.control, ())


def note_every(collection: Collection, room: Room) -> None:
    """Note each list of every child entity its device in ``room`` has, which
    none is for a device that has not said."""
    for one in _alike(collection):
        has = children_of(room, *one.type) if one.device in room.devices else {}
        if has.keys() == set(one.ids) and one.is_named_by(has, _schema(room, *one.type)):
            _children(collection, one).every.setdefault(one.control, []).append(one.mark)


def keep_only_every(collection: Collection) -> None:
    """Take the note off each list that is not what it was noted for any more."""
    still = {(*one.type, one.control) for one in _alike(collection) if _is_every(collection, one)}
    for id_, role in collection.devices.items():
        for type_, uses in role.children.items():
            uses.every = {control: marks for control, marks in uses.every.items() if (id_, type_, control) in still}


# --- Adding it ---


def chosen_in(room: Room, collection: Collection, first: str = "", answers: Mapping[str, str] | None = None) -> Match:
    """What a collection connects to in this project, with nobody asked about
    what only a list of every one there is has in it."""
    found = match(collection, room, needs_of(collection), first=first, answers=answers)
    lists = [one for one in _alike(collection) if _is_every(collection, one) and _is_same_driver(room, collection, found, one)]
    for key in _only_listed(collection, lists) & found.choices.keys():
        choice = found.choices[key]
        choice.chosen, choice.ask, choice.unsure, choice.listed = choice.chosen or key.rpartition(":")[2], False, False, True
    return found


def _is_same_driver(room: Room, collection: Collection, found: Match, one: _Alike) -> bool:
    device = room.devices.get(found.chosen(device_key(one.device)))
    return device is not None and device.driver == collection.devices[one.device].driver


def _only_listed(collection: Collection, lists: list[_Alike]) -> set[str]:
    """The key of each child entity that nothing but these lists names."""
    if not lists:
        return set()
    without = collection.model_copy(deep=True)
    config = {element.id: element.matrix_config for page in without.all_pages() for element in page.elements}
    for one in lists:
        config[one.control][one.axis] = []
    elsewhere = needs_of(without).by
    return {
        child_key(one.device, one.child_type, text) for one in lists for text in one.ids
        if one.device not in elsewhere or (one.child_type, text) not in elsewhere[one.device].children
    }


def list_every(room: Room, collection: Collection, found: Match, added: Added) -> None:
    """Make each list of every one in what was ``added`` from what its device
    here has, or say that it is of examples where that is not known."""
    called = {element.id: in_words(element.model_dump()) for page in collection.all_pages() for element in page.elements}
    examples: dict[str, list[_Alike]] = {}
    for one in _alike(collection):
        device = found.chosen(device_key(one.device))
        there = children_of(room, device, one.child_type) if device else {}
        if not _is_every(collection, one):
            continue
        if not there:
            examples.setdefault(one.control, []).append(one)
        elif _is_same_driver(room, collection, found, one):
            _list(room, added.names.get((CONTROL, one.control), one.control), one._replace(device=device), there)
    added.to_check += [
        Check(called[control], _EXAMPLES, CONTROL, added.names.get((CONTROL, control), control), _mark(held), fix=LIST)
        for control, held in examples.items()
    ]


def _mark(lists: list[_Alike]) -> str:
    return trace([one.mark for one in lists])


# --- In the project ---


def _list(room: Room, control: str, one: _Alike, there: Has) -> None:
    element = _element(room, control)
    if element is not None:
        element.matrix_config = {**(element.matrix_config or {}), one.axis: one.rows(there, _schema(room, *one.type))}


def _schema(room: Room, device: str, child_type: str) -> Mapping[str, Any]:
    return room.shape(device).child_types.get(child_type) or {}


def still_examples(room: Room, line: Check) -> Check | None:
    """A line about examples as it is now: with no more to do about it than to
    read it while the device has not said which it has, and none once the list
    is another one, or is what the device has."""
    lists = _listed_by(_element(room, line.id), room)
    has = [children_of(room, *one.type) for one in lists]
    if _mark(lists) != line.about or all(there.keys() == set(one.ids) for one, there in zip(lists, has)):
        return None
    return line if any(has) else line._replace(fix="")


class NothingToList(LookupError):
    """A matrix that lists no examples any more, or whose device has not said which it has."""


def list_all(room: Room, record: AddedCollection, control: str) -> None:
    """List every child entity its device has in a matrix the add brought, and
    take the line about it off the list."""
    lines = [one for one in record.to_check if (one.get("fix"), one.get("id")) == (LIST, control)]
    element = _element(room, control)
    if element is None or not any(still and still.fix for still in (still_examples(room, Check(**line)) for line in lines if DONE not in line)):
        raise NothingToList("There is nothing more to list in this control yet.")
    for one in _listed_by(element, room):
        there = children_of(room, *one.type)
        if there:
            _list(room, control, one, there)
    record.to_check = [one for one in record.to_check if one not in lines]


def _element(room: Room, control: str) -> UIElement | None:
    return next((element for page in room.project.ui.pages for element in page.elements if element.id == control), None)


def _listed_by(element: UIElement | None, room: Room) -> list[_Alike]:
    if element is None:
        return []
    return list(_alike_on(element.model_dump(mode="json"), room.walk(lambda ref, where: ref.name), room.shape))
