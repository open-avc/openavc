"""What a control lists for a person to pick from, while the names in it are
changed: a dropdown's choices, a matrix's sources and outputs.

A row goes to every command that sends it, so it is what all of them have it
as. Where two need it to be different things it is what the first child entity
it stands for is now, which is said (``References.apart``), else as it was, and
a command that has it another way is left as it is. A row that is only shown,
lit by something a device reports, is what that reports.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from openavc.core.collection_names import CHILD, PICK, Ref, actions_in, commands_in, mapping
from openavc.core.collection_row import Now, Row, Sent, Taken
from openavc.core.collection_told import Said, Shown, Told, as_text, is_written
from openavc.core.ui_events import DESTINATION_ROUTE, VALUE_MAP_ENTRIES

if TYPE_CHECKING:
    from openavc.core.collection_refs import References

_VALUE, _OUTPUT, _INPUT = "$value", "$output", "$input"
#: What an action sends that the control itself lists, and where it lists it.
_LISTED = {
    _VALUE: (("options",), ("items",)),
    _OUTPUT: (("matrix_config", "destinations"),),
    _INPUT: (("matrix_config", "sources"),),
}


class Lists:
    """The rows of one control. ``walk`` is what reads the rest of it."""

    def __init__(self, walk: References, element: Mapping[str, Any], where: str) -> None:
        self.walk, self.element, self.where = walk, element, where
        self._lists = {token: rows for token in _LISTED if (rows := list(_rows(element, token)))}
        self._sent = list(self._senders()) if self._lists else []

    def _senders(self) -> Iterator[Sent]:
        """Each command that sends what is listed. An output with a route of
        its own runs that one, and not the control's."""
        bindings, own = mapping(self.element.get("bindings")), self._own_outputs()
        for node in commands_in((bindings, self.element.get("matrix_config"))):
            lists = self._lists | ({_OUTPUT: own[id(node)]} if id(node) in own else {})
            given = {name: value for name, value in mapping(node.get("params")).items() if isinstance(value, str)}
            rows = {name: lists[value] for name, value in given.items() if value in lists}
            if rows:
                yield Sent(node, rows, self.walk.shape(node["device"]).child_params.get(node["command"], {}))

    def _own_outputs(self) -> dict[int, list[Row]]:
        """The outputs that each route is for, by the place of its command."""
        outputs, do = self._lists.get(_OUTPUT, []), mapping(mapping(self.element.get("bindings")).get("do"))
        others = [row for row in outputs if not row.get(DESTINATION_ROUTE)]
        own = {id(node): [row] for row in outputs for node in commands_in(row.get(DESTINATION_ROUTE))}
        return own | {id(node): others for node in commands_in(do.get("route"))}

    # --- What they are of ---

    def children(self) -> Iterator[tuple[Ref, Any]]:
        """Each child entity that is listed, whose it is and its value."""
        for one in self._sent:
            for name, rows in one.rows.items():
                if name in one.children:
                    yield from ((_child(one, name), row["value"]) for row in rows)

    @property
    def lit(self) -> Shown | None:
        """What a device reports that says which of its choices is on."""
        show = mapping(mapping(self.element.get("bindings")).get("show"))
        return self.walk.reading_of(mapping(show.get("value")).get("key"))

    # --- Changing them ---

    def write(self) -> dict[int, Said | None]:
        """Write what each row is now. Answers what is to be written for each
        command that sends them, by its place, None for one that is left."""
        said = {id(one.node): self.walk.tell(self._told(one), self.where) for one in self._sent}
        rows = self._taken(said)
        self._show([row for row in self._lists.get(_VALUE, ()) if id(row) not in rows])
        return said | dict.fromkeys(self._write_rows(list(rows.values())))

    def _write_rows(self, rows: list[Taken]) -> set[int]:
        """Answers the places of the commands that have to stay as they are."""
        left = {id(one.sent.node) for taken in rows for one in taken.left()}
        for first, other in [(taken.child, one) for taken in rows for one in taken.apart()]:
            self.walk.apart(first.sent.node["device"], other.sent.node["device"], self.where)
        for row, value in [(taken.row, taken.now(left)) for taken in rows]:
            row["value"] = value
        return left

    def _told(self, sent: Sent) -> Told:
        """A command with the rows it can send, a child entity's apart."""
        rows = {name: tuple(row["value"] for row in held) for name, held in sent.rows.items() if name not in sent.children}
        return Told(sent.node["device"], sent.node["command"], sent.node["params"], rows)

    def _taken(self, said: Mapping[int, Said | None]) -> dict[int, Taken]:
        """Every row that is sent, by its place."""
        found: dict[int, Taken] = {}
        for sent in self._sent:
            for name, rows in sent.rows.items():
                for row, value in zip(rows, self._now(sent, name, said[id(sent.node)])):
                    found.setdefault(id(row), Taken(row)).each.append(Now(sent, value, name in sent.children))
        return found

    def _now(self, sent: Sent, name: str, said: Said | None) -> Iterable[Any]:
        """What the rows of one setting are for one command."""
        as_is = [row["value"] for row in sent.rows[name]]
        if name in sent.children:
            return [self.walk.child(_child(sent, name), value, self.where) for value in as_is]
        return said.rows.get(name, as_is) if said else as_is

    def _show(self, rows: list[Row]) -> None:
        """The rows that nothing sends, lit by what a device reports, and what
        the control does for each. One that something else is given stays."""
        do, lit = mapping(self.element.get("bindings")).get("do"), self.lit
        if lit is None or _gives(do, _VALUE):
            return
        now = {as_text(row["value"]): self.walk.shown(lit._replace(value=row["value"]), self.where) for row in rows if is_written(row["value"])}
        for row in rows:
            row["value"] = now.get(as_text(row["value"]), row["value"])
        for action in actions_in(do, "value_map"):
            held = mapping(action.get(VALUE_MAP_ENTRIES))
            action[VALUE_MAP_ENTRIES] = {as_text(now.get(value, value)): entry for value, entry in held.items()}


def _gives(node: Any, token: str) -> bool:
    """Whether something in a control's actions is given what it lists."""
    if isinstance(node, (dict, list)):
        return any(_gives(inner, token) for inner in (node.values() if isinstance(node, dict) else node))
    return node == token


def _child(sent: Sent, name: str) -> Ref:
    return Ref(CHILD, "", PICK, sent.node["device"], sent.children[name])


def _rows(element: Any, token: str) -> Iterator[Row]:
    """The rows a control lists for one thing its actions send, each with a value."""
    for path in _LISTED[token]:
        held = element
        for name in path:
            held = mapping(held).get(name)
        yield from (row for row in held if "value" in mapping(row)) if isinstance(held, list) else ()
