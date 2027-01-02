"""A matrix that lists every encoder, output or zone its device has lists every
one of the device it is added for, each by the name that device gives it.

Saving notes such a list beside what the collection uses of the device
(``Children.every``): one whose rows are alike but for the one each is of, as
the set-up of a matrix writes them, with no name or action somebody gave one.
Adding makes the rows again from the device that is there (:func:`list_every`),
and nobody is asked about them (:func:`chosen_in`). While that device has not
said which it has, or there is none yet, the rows stay as they were saved, with
a line to look at that lists the device's own once it can (:func:`list_all`).
Nothing is added to a list by itself later: a device that has more by then has
such a line too. The other list of the matrix, one that somebody chose, is
never touched or spoken of.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Set
from typing import Any, NamedTuple

from openavc.core.collection.add import Added
from openavc.core.collection.children import children_of
from openavc.core.collection.choice import LIST, LIST_MORE, Check, child_key, device_key, trace
from openavc.core.collection.file import Children, Collection
from openavc.core.collection.lists import Lists
from openavc.core.collection.match import Match, match
from openavc.core.collection.names import CONTROL, Shape, in_words, mapping
from openavc.core.collection.needs import needs_of, shapes
from openavc.core.collection.record import DONE, as_kept
from openavc.core.collection.refs import References
from openavc.core.collection.room import Room
from openavc.core.project_loader import AddedCollection, UIElement
from openavc.ui.matrix_inference import entry_label

_AXES = ("sources", "destinations")
#: What a row may say besides its value and its name, each a status of the one it is of.
_KEYS = {"label_key", "route_key", "audio_route_key"}

#: Each way to write the id of a child entity in a row, by its text in a state key.
_FORMS: tuple[Callable[[str], Any], ...] = (
    lambda text: int(text) if text.isdecimal() else None, lambda text: text, lambda text: str(int(text)) if text.isdecimal() else None,
)

_NOTES = {
    LIST: (
        "These rows are the ones it was made with, as examples. "
        "Once its device is connected, List them all puts in every one that device has."
    ),
    LIST_MORE: "Its device has more now than these rows list. List them all puts in every one it has.",
}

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
    ids, form, keys = [text for text, _ in of], _form_of(of), _keys_of(of, start)
    if None in (form, keys) or len(set(ids)) != len(ids):
        return None
    return ids, [str(row.get("label") or "") for _, row in of], form, keys, _of_none(rows, texts)


def _form_of(of: list[tuple[str, Row]]) -> Callable[[str], Any] | None:
    """How each row writes its id, None where they do not all write it one way."""
    return next((form for form in _FORMS if all(_is_written(form(text), row["value"]) for text, row in of)), None)


def _keys_of(of: list[tuple[str, Row]], start: str) -> tuple[tuple[str, str], ...] | None:
    """The statuses each row reads of its own, None where they do not all read the same."""
    keys = {_keys(row, f"{start}{text}.") for text, row in of}
    return keys.pop() if len(keys) == 1 else None


def _of_none(rows: list[Row], texts: list[str | None]) -> tuple[list[Row], list[Row]]:
    """The rows of no child entity, those before the first one and the rest."""
    first = next(n for n, text in enumerate(texts) if text)
    return rows[:first], [row for row, text in zip(rows[first:], texts[first:]) if not text]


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
    return not (uses.fixed or uses.examples) and one.mark in uses.every.get(one.control, ())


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


def chosen_in(room: Room, collection: Collection, answers: Mapping[str, str] | None = None) -> Match:
    """What a collection connects to in this project, with nobody asked about
    what only a list of every one there is has in it."""
    found = match(collection, room, needs_of(collection), answers=answers)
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
    is_known: dict[str, dict[str, bool]] = {}
    for one, device in _every_here(room, collection, found):
        there = children_of(room, device, one.child_type) if device else {}
        _list(room, added.names.get((CONTROL, one.control), one.control), one._replace(device=device), there)
        is_known.setdefault(one.control, {})[one.axis] = bool(there)
    for was, known in is_known.items():
        control = added.names.get((CONTROL, was), was)
        # As they were saved where there is no device here to read them by, which is the same.
        lists = _listed_by(_element(room, control), room) or [one for one in _alike(collection) if one.control == was]
        added.to_check.append(_line(called[was], control, [one for one in lists if one.axis in known], all(known.values())))


def _every_here(room: Room, collection: Collection, found: Match) -> Iterator[tuple[_Alike, str]]:
    """Each list of every one that is one here too, and its device here, blank while there is none."""
    for one in _alike(collection):
        device = found.chosen(device_key(one.device))
        is_here = not device or _is_same_driver(room, collection, found, one)
        if is_here and _is_every(collection, one):
            yield one, device


def _line(name: str, control: str, lists: list[_Alike], is_known: bool) -> Check:
    """What to say of a matrix that lists examples, or is of a device that ``is_known`` and may have more later."""
    fix = LIST_MORE if is_known else LIST
    return Check(name, _NOTES[fix], CONTROL, control, _mark(lists), fix=fix)


def _mark(lists: list[_Alike]) -> str:
    return trace([one.mark for one in lists])


def _spoken_of(lists: list[_Alike], about: str) -> list[_Alike]:
    """Those of a matrix's ``lists`` that a line is about, none once they are others."""
    return next((some for some in (lists, *([one] for one in lists)) if some and _mark(some) == about), [])


# --- In the project ---


def _list(room: Room, control: str, one: _Alike, there: Has) -> None:
    """Make the list again from what is ``there``, and leave it as it is where nothing is."""
    element = _element(room, control)
    if there and element is not None:
        element.matrix_config = {**(element.matrix_config or {}), one.axis: one.rows(there, _schema(room, *one.type))}


def _schema(room: Room, device: str, child_type: str) -> Mapping[str, Any]:
    return room.shape(device).child_types.get(child_type) or {}


def still_to_list(room: Room, line: Check) -> Check | None:
    """A line about a list as it is now, ``fix`` being :data:`LIST` when there
    is something to list. None once somebody made it another list, and while
    it is what the device has."""
    lists = _spoken_of(_listed_by(_element(room, line.id), room), line.about)
    if not lists:
        return None
    both = [(set(one.ids), children_of(room, *one.type).keys()) for one in lists]
    if line.fix == LIST_MORE:
        return line._replace(fix=LIST) if any(there - listed for listed, there in both) else None
    return _still_examples(line, [there for listed, there in both if there != listed])


def _still_examples(line: Check, others: list[Set[str]]) -> Check | None:
    """The line of a matrix that lists examples, by what the devices of the lists that are not theirs have."""
    if not others:
        return None
    return line if any(others) else line._replace(fix="")


class NothingToList(LookupError):
    """A matrix that lists no examples any more, or whose device has not said which it has."""


def list_all(room: Room, record: AddedCollection, control: str) -> None:
    """List every child entity its device has in a matrix the add brought,
    with a line for when that has more."""
    lines = _lines_of(record, control)
    about = next((one["about"] for one in lines if _can_list(room, one)), None)
    if about is None:
        raise NothingToList("There is nothing more to list in this control yet.")
    is_known = {}
    for one in _spoken_of(_listed_by(_element(room, control), room), about):
        there = children_of(room, *one.type)
        _list(room, control, one, there)
        is_known[one.axis] = bool(there)
    lists = [one for one in _listed_by(_element(room, control), room) if one.axis in is_known]
    line = _line(lines[0]["name"], control, lists, all(is_known.values()))
    record.to_check = [*(one for one in record.to_check if one not in lines), *as_kept([line])]


def _lines_of(record: AddedCollection, control: str) -> list[dict[str, Any]]:
    return [one for one in record.to_check if one.get("id") == control and one.get("fix") in _NOTES]


def _can_list(room: Room, line: Mapping[str, Any]) -> bool:
    """Whether a line the add keeps is one that List them all is on."""
    still = None if DONE in line else still_to_list(room, Check(**line))
    return still is not None and bool(still.fix)


def _element(room: Room, control: str) -> UIElement | None:
    return next((element for page in room.project.ui.pages for element in page.elements if element.id == control), None)


def _listed_by(element: UIElement | None, room: Room) -> list[_Alike]:
    if element is None:
        return []
    return list(_alike_on(element.model_dump(mode="json"), room.walk(lambda ref, where: ref.name), room.shape))
