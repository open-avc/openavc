"""What a control lists for a person to pick from, while the names in it are
changed: a dropdown's choices, a matrix's sources and outputs.

A row goes to every command that sends it, so it can only be one thing for all
of them. Where two commands need it to be different things the list has those
of one, the one it can stay as it was for when there is one, and the other is
written as not set: it sends nothing, and never the wrong thing. A row that is
only shown, lit by something a device reports, is what that reports.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

from openavc.core.collection.names import CHILD, PICK, Ref, actions_in, commands_in, mapping
from openavc.core.collection.told import Said, Shown, Told, as_text, is_written
from openavc.core.ui_events import DESTINATION_ROUTE, VALUE_MAP_ENTRIES

if TYPE_CHECKING:
    from openavc.core.collection.refs import References

_VALUE, _OUTPUT, _INPUT = "$value", "$output", "$input"
#: What an action sends that the control itself lists, and where it lists it.
_LISTED = {
    _VALUE: (("options",), ("items",)),
    _OUTPUT: (("matrix_config", "destinations"),),
    _INPUT: (("matrix_config", "sources"),),
}


Row = dict[str, Any]


class Sent(NamedTuple):
    """One command that sends what the control lists: the rows each of its
    settings can be given, and the type of child entity it takes there."""

    node: dict[str, Any]
    rows: Mapping[str, list[Row]]
    children: Mapping[str, str]


#: What an output of a matrix is showing.
_ROUTE_KEYS = ("route_key", "audio_route_key")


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

    def of_children(self) -> Iterator[tuple[Ref, list[Row]]]:
        """Each list of child entities a command is given, and whose they are."""
        for one in self._sent:
            yield from ((_child(one, name), rows) for name, rows in one.rows.items() if name in one.children)

    def children(self) -> Iterator[tuple[Ref, Any]]:
        """Each child entity that is listed, whose it is and its value."""
        for ref, rows in self.of_children():
            yield from ((ref, row["value"]) for row in rows)

    @property
    def lit(self) -> Shown | None:
        """What a device reports that says which of its choices is on."""
        return self.walk.shown_by(self.element)

    def lights(self) -> Iterator[tuple[Shown, list[Row]]]:
        """Each thing a device reports that says which of some rows is on: one
        for a list, and one for each output of a matrix, which is a source."""
        if self.lit:
            yield self.lit, self._lists.get(_VALUE, [])
        for row in self._lists.get(_OUTPUT, ()):
            for name in _ROUTE_KEYS:
                if lit := self.walk.reading_of(row.get(name)):
                    yield lit, self._lists.get(_INPUT, [])

    # --- Changing them ---

    def write(self) -> dict[int, Said | None]:
        """Write what each row is now. Answers what is to be written for each
        command that sends them, by its place, None for one that is not set."""
        said = {id(one.node): self.walk.tell(self._told(one), self.where) for one in self._sent}
        now = {id(one.node): self._now(one, said[id(one.node)]) for one in self._sent}
        rows = self._rows_sent()
        in_order = sorted(now, key=lambda node: any(rows[row]["value"] != value for row, value in now[node]))
        taken, clash = _taken({node: now[node] for node in in_order})
        for row, value in taken.items():
            rows[row]["value"] = value
        self._show([row for row in self._lists.get(_VALUE, ()) if id(row) not in rows])
        return said | dict.fromkeys(clash)

    def _rows_sent(self) -> dict[int, Row]:
        """Each row that something sends, by its place."""
        return {id(row): row for one in self._sent for held in one.rows.values() for row in held}

    def _told(self, sent: Sent) -> Told:
        """A command with the rows it can send, a child entity's apart."""
        rows = {name: tuple(row["value"] for row in held) for name, held in sent.rows.items() if name not in sent.children}
        return Told(sent.node["device"], sent.node["command"], sent.node["params"], rows)

    def _now(self, sent: Sent, said: Said | None) -> list[tuple[int, Any]]:
        """What one command needs each row to be, by the row's place."""
        if said is None:
            return []
        return [one for name, rows in sent.rows.items() for one in zip(map(id, rows), self._values(sent, said, name))]

    def _values(self, sent: Sent, said: Said, name: str) -> Iterable[Any]:
        """What the rows of one setting are now."""
        as_is = [row["value"] for row in sent.rows[name]]
        if name in sent.children:
            return [self.walk.child(_child(sent, name), value, self.where) for value in as_is]
        return said.rows.get(name, as_is)

    def _show(self, rows: list[Row]) -> None:
        """The rows that nothing sends, lit by what a device reports, and what
        the control does for each. One that something else is given stays."""
        do, lit = mapping(self.element.get("bindings")).get("do"), self.lit
        if lit is None or _gives(do, _VALUE):
            return
        now = {as_text(row["value"]): self.walk.compared(lit._replace(value=row["value"]), self.where) for row in rows if is_written(row["value"])}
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


def _taken(now: Mapping[int, list[tuple[int, Any]]]) -> tuple[dict[int, Any], list[int]]:
    """What each row is, the commands having them in turn, and the commands
    that need one of them to be something else."""
    taken: dict[int, Any] = {}
    clash: list[int] = []
    for node, needs in now.items():
        fits = _fitting(needs, taken)
        clash += [node] if fits is None else []
        taken |= fits or {}
    return taken, clash


def _fitting(now: Iterable[tuple[int, Any]], taken: Mapping[int, Any]) -> dict[int, Any] | None:
    """What a command needs of its rows, None where one of them is something else already."""
    found: dict[int, Any] = {}
    for row, value in now:
        if (taken | found).get(row, value) != value:
            return None
        found[row] = value
    return found


def _child(sent: Sent, name: str) -> Ref:
    return Ref(CHILD, "", PICK, sent.node["device"], sent.children[name])


def _rows(element: Any, token: str) -> Iterator[Row]:
    """The rows a control lists for one thing its actions send, each with a value."""
    for path in _LISTED[token]:
        held = element
        for name in path:
            held = mapping(held).get(name)
        yield from (row for row in held if "value" in mapping(row)) if isinstance(held, list) else ()
