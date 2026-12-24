"""The query entries' load-time checks: what a poll, a start-up and a then_query send.

A query entry is one line of ``polling.queries``, of ``on_connect`` or of a
text rule's ``then_query``: a bare string, ``{send}`` with an optional
``when:`` / ``when_state:`` gate and ``query_for:``, a per-child
``{each_child, send}`` with an optional ``page_size:``, or, on ``on_connect``
only, an OSC ``{address, args}``. Which of those an entry is, is
``query_entry.read_query_entry``'s to say; a ``{send}`` written with no
reason to be a mapping is said at the author's doors through the driver
model's problems (``driver_model``). ``validate_driver_definition`` walks each
list and tags what comes back with the entry's place; the order the lists are
reported in is the walk's.

What an entry may name is read from the definition once, into
``QueryEntries``: the config fields a ``when:`` gate names, the device's own
state variables (what ``when_state:`` and a plain ``query_for:`` name), the
child types and their variables (``declared_names.child_variables``, so a
property every child has, such as ``online``, is one), and ``ListReads``,
what the ``child_list:`` rules fill. A query sent once reports a child
variable only through one of those rules, and a paged per-child query only
through a rule that can place each page. The runtime reads a page with the first rule that matches it, so
that rule comes before one counting from a fixed start (``page_order_errors``,
which only the author's doors refuse).

A then_query entry is checked in two passes over the rule's list: first
against the rule it follows (``FollowUp``: ``{child_id}`` is the child the
rule's ``child_set:`` wrote, and reading again what the rule has just written
asks the device what it has just said), then as any entry is. The runtime's
twins are ``query_entries.py`` (the gates) and ``rereads.py`` (a then_query
round); the simulator answers the same entries through
``simulator/reread_queries.py``, and the Driver Builder edits them through
``driver-builder/queryEntryHelpers.ts``. A new template position in an entry is also
an edit to ``substitution_checks``, which checks every entry's
placeholders.

Purity contract, as for ``avcdriver_semantic``: standard library and the
sibling contract modules only. The module is vendored with the rest of the
driver contract (openavc-drivers' catalog CI, openavc-sdk).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, NamedTuple

from openavc.drivers.capture_ref import names_a_capture
from openavc.drivers.declared_names import (
    DeclaredSections,
    child_variables,
    config_field_names,
    declared_enum_values,
)
from openavc.drivers.driver_model import THEN_QUERY, QueryLine, read_driver
from openavc.drivers.query_entry import EACH_CHILD, QueryEntry, read_query_entry
from openavc.drivers.reply_rule import rule_name
from openavc.drivers.spec import placeholder_names
from openavc.drivers.usable_number import is_number_value

# The shapes a mapping entry may take, for the message that names them.
_ENTRY_SHAPES = (
    "{each_child, send} or {send, when} or {send, when_state} or "
    "{send, query_for}"
)

_FIXED_START = "Take the start from the reply (start: $2) or name each item (id: $1)"


def _names_a_child(send: Any) -> bool:
    """Whether a line's template has ``{child_id}`` in it."""
    return isinstance(send, str) and "child_id" in placeholder_names(send)


def then_query_errors(index: int, rule: dict[str, Any]) -> list[str]:
    """Whether a response rule may carry a ``then_query:`` list at all.

    Empty when its entries are to be checked: a text rule's non-empty list.
    """
    if rule.get("json") or "address" in rule:
        return [f"{rule_name(index)}: then_query works on text rules (match:) only"]
    follow = rule.get("then_query")
    if not isinstance(follow, list) or not follow:
        return [f"{rule_name(index)}: then_query must list at least one query"]
    return []


class FollowUp:
    """What a text rule writes, for the then_query entries that follow it.

    ``child_of`` is the one child type its ``child_set:`` entries route to
    (None when they route to none or to more than one), which is the child
    ``{child_id}`` names in an entry sent once.
    """

    def __init__(self, rule: dict[str, Any]) -> None:
        routes = rule.get("child_set")
        routes = [e for e in routes if isinstance(e, dict)] if isinstance(routes, list) else []
        self._routed_types = sorted({str(e.get("type")) for e in routes})
        self.child_of = self._routed_types[0] if len(self._routed_types) == 1 else None
        written = rule.get("set")
        self._written = set(written) if isinstance(written, dict) else set()
        mappings = rule.get("mappings")
        self._written |= {
            m["state"]
            for m in (mappings if isinstance(mappings, list) else ())
            if isinstance(m, dict) and isinstance(m.get("state"), str)
        }
        self._written_child = {
            prop for e in routes if isinstance(e.get("state"), dict) for prop in e["state"]
        }

    def reread_errors(self, where: str, entry: Any) -> list[str]:
        """An entry against the rule: whom ``{child_id}`` names, and whether
        it reads again what the rule has just written."""
        if isinstance(entry, dict) and "each_child" in entry:
            return []
        send = entry.get("send") if isinstance(entry, dict) else entry
        read = entry.get("query_for") if isinstance(entry, dict) else None
        if _names_a_child(send):
            return self._routed_errors(where, read)
        if isinstance(read, str) and read in self._written:
            return [
                f"{where}: reads '{read}', which this rule has just written. "
                f"then_query reads what the report did not say"
            ]
        return []

    def _routed_errors(self, where: str, read: Any) -> list[str]:
        if not self._routed_types:
            return [
                f"{where}: {{child_id}} names the child this rule writes, and the "
                f"rule has no child_set. Route the report to its child with "
                f"child_set, or send the query to every child with each_child"
            ]
        if self.child_of is None:
            return [
                f"{where}: {{child_id}} names the child this rule writes, and the "
                f"rule writes children of more than one type "
                f"({', '.join(self._routed_types)}). Send the query to every "
                f"child of one type with each_child"
            ]
        if isinstance(read, str) and read in self._written_child:
            return [
                f"{where}: reads '{read}', which this rule has just written for "
                f"that child. then_query reads what the report did not say"
            ]
        return []


class ListReads:
    """What the definition's ``child_list:`` rules fill.

    ``filled`` holds each (child type, variable) a rule writes from a list,
    ``paged`` the ones some rule can place a page of: it names each item
    (``id``) or takes its start from the reply (``start: $N``). A rule
    counting from a fixed start writes every page onto the same first
    children. A rule whose ``child_list`` or its ``state`` is not a mapping
    fills nothing (the response rule's own check reports it).
    ``ahead_of_its_pages`` says when a rule counting from a fixed start comes
    before the first that can place a page.
    """

    def __init__(self, responses: list[Any]) -> None:
        self.filled: set[tuple[Any, Any]] = set()
        self.paged: set[tuple[Any, Any]] = set()
        self._first: dict[tuple[Any, Any], int] = {}
        self._first_paged: dict[tuple[Any, Any], int] = {}
        self._type_paged: dict[Any, bool] = {}
        for index, rule in enumerate(responses):
            spec = rule.get("child_list") if isinstance(rule, dict) else None
            if isinstance(spec, dict) and isinstance(spec.get("state"), dict):
                self._add(index, spec)

    def _add(self, index: int, spec: dict[str, Any]) -> None:
        start = spec.get("start")
        places_a_page = "id" in spec or names_a_capture(start)
        child_type = spec.get("type")
        self._type_paged[child_type] = (
            self._type_paged.get(child_type, False) or places_a_page
        )
        for prop in spec["state"]:
            self.filled.add((child_type, prop))
            self._first.setdefault((child_type, prop), index)
            if places_a_page:
                self.paged.add((child_type, prop))
                self._first_paged.setdefault((child_type, prop), index)

    def ahead_of_its_pages(self, child_type: Any, prop: str) -> tuple[int, int] | None:
        """The places in ``responses`` of the first rule that fills the
        variable and of the first that can place a page of it, when the
        first of all cannot; None when it can, or no rule can."""
        paged = self._first_paged.get((child_type, prop))
        if paged is None:
            return None
        first = self._first[(child_type, prop)]
        return (first, paged) if first != paged else None

    def type_paged(self, child_type: Any) -> bool | None:
        """Whether some rule filling this type can place a page; None when
        no rule fills the type at all."""
        return self._type_paged.get(child_type)


class ChildRead(NamedTuple):
    """A query entry whose reply reports a child's variable: where the entry
    sits, the child type (as written; None when a follow-up's rule writes no
    one type) and the variable."""

    place: str
    child_type: Any
    variable: str


def child_reads(driver_def: dict[str, Any]) -> Iterator[ChildRead]:
    """Each entry whose ``query_for:`` names a child's variable, in the
    model's order: one sent per child, a list read (``<type>.<variable>``)
    and a follow-up about the child its rule writes."""
    rules = DeclaredSections(driver_def).responses
    for line in read_driver(driver_def).wire.queries:
        if isinstance(line.entry.query_for, str):
            yield from _child_read(line, rules)


def _child_read(line: QueryLine, rules: list[Any]) -> Iterator[ChildRead]:
    read = line.entry.query_for
    if line.entry.form == EACH_CHILD:
        yield ChildRead(line.place, line.entry.each_child, read)
    elif line.origin == THEN_QUERY and _names_a_child(line.entry.send):
        yield ChildRead(line.place, FollowUp(rules[line.source]).child_of, read)
    elif "." in read:
        child_type, _, variable = read.partition(".")
        yield ChildRead(line.place, child_type, variable)


class QueryEntries:
    """The checks of one query entry, against what the definition declares:
    its config fields, and the rules, the device's state variables and the
    child types as ``declared`` read them."""

    def __init__(self, driver_def: dict[str, Any], declared: DeclaredSections) -> None:
        self._config_fields = config_field_names(driver_def)
        self._device_vars = declared.state_variables
        self._child_types = declared.child_types
        self._lists = ListReads(declared.responses)

    # --- what the definition declares ---------------------------------------

    def _has(self, child_type: Any, var: Any) -> bool:
        """Whether the driver declares the type and its children have the
        variable: one it declares, or a property every child has."""
        type_def = self._child_types.get(child_type) if isinstance(child_type, str) else None
        return isinstance(type_def, dict) and var in child_variables(type_def)

    def _types_with(self, var: Any) -> list[Any]:
        """Every child type whose children have a variable of this name, sorted
        as text (a file may write a type's name as a number)."""
        return sorted(
            (t for t, d in self._child_types.items() if isinstance(d, dict) and var in child_variables(d)),
            key=str,
        )

    def _names_a_child_variable(self, var: Any) -> bool:
        """A child type has it, or it is written ``<type>.<variable>``."""
        return bool(self._types_with(var)) or (isinstance(var, str) and "." in var)

    # --- one entry ----------------------------------------------------------

    def entry_errors(
        self, where: str, entry: Any, *, osc_form: bool = False,
        follow_up: FollowUp | None = None,
    ) -> list[str]:
        """Every error in one entry, in the order the author reads them.

        ``osc_form``: the list takes an OSC ``{address, args}`` entry too
        (``on_connect``). ``follow_up``: the rule a then_query entry follows;
        ``{child_id}`` in an entry sent once is the child it writes. An entry
        that is not a mapping (a bare string) has nothing to check here.
        """
        if not isinstance(entry, dict):
            return []
        routed = (
            follow_up is not None
            and "each_child" not in entry
            and _names_a_child(entry.get("send"))
        )
        return [
            *self._when_errors(where, entry),
            *self._gate_errors(where, entry),
            *self._query_for_errors(
                where, entry, follow_up.child_of if routed and follow_up else None, routed
            ),
            *self._page_size_errors(where, entry),
            *self._shape_errors(where, entry, osc_form),
        ]

    def _when_errors(self, where: str, entry: dict[str, Any]) -> list[str]:
        # `when: <config_field>` gates the entry on a truthy config value; a
        # field name that doesn't exist would disable the entry forever.
        if "when" not in entry:
            return []
        when = entry.get("when")
        if not isinstance(when, str) or not when:
            return [f"{where}: 'when' must name a config field"]
        if when not in self._config_fields:
            return [
                f"{where}: 'when' field '{when}' is not a declared config field "
                f"(config_schema / default_config / config_derived)"
            ]
        return []

    def _gate_errors(self, where: str, entry: dict[str, Any]) -> list[str]:
        if "when_state" not in entry:
            return []
        return self.when_state_errors(where, entry.get("when_state"))

    # --- query_for: which variable the reply reports ------------------------

    def _query_for_errors(
        self, where: str, entry: dict[str, Any], child_of: Any, routed: bool,
    ) -> list[str]:
        """``query_for:`` names the variable the reply reports (the
        auto-generated simulator answers it): a device variable on an entry
        sent once, ``<child type>.<variable>`` for a list read, one of the
        child type's variables on a per-child entry, or of the child
        ``{child_id}`` names on a then_query entry. A dangling name would
        silently declare nothing."""
        if "query_for" not in entry:
            return []
        read = entry.get("query_for")
        if "address" in entry:
            return [
                f"{where}: 'query_for' is only valid on a plain {{send}} or "
                f"each_child query entry"
            ]
        if not isinstance(read, str) or not read:
            return [f"{where}: 'query_for' must name a state variable"]
        if routed:
            return self._routed_read_errors(where, read, child_of)
        if "each_child" in entry:
            return self._per_child_read_errors(where, entry, read)
        if "." in read:
            return self._list_read_errors(where, read)
        return self._device_read_errors(where, read)

    def _routed_read_errors(self, where: str, read: str, child_of: Any) -> list[str]:
        # No single child type to name: the then_query checks report that.
        if child_of and not self._has(child_of, read):
            return [
                f"{where}: query_for '{read}' is not a state variable of child "
                f"type {child_of!r}, the child {{child_id}} names here"
            ]
        return []

    def _per_child_read_errors(
        self, where: str, entry: dict[str, Any], read: str,
    ) -> list[str]:
        child_type = entry.get("each_child")
        if not self._has(child_type, read):
            return [
                f"{where}: query_for '{read}' is not a state variable of child "
                f"type {child_type!r}"
            ]
        if "page_size" not in entry:
            return []
        if (child_type, read) not in self._lists.filled:
            return [
                f"{where}: a paged query reads a list, and no child_list rule "
                f"fills '{read}' on {child_type!r}"
            ]
        if (child_type, read) not in self._lists.paged:
            return [
                f"{where}: every page of this paged query would land on the same "
                f"children of {child_type!r}: the child_list rule that fills "
                f"'{read}' counts from a fixed start. {_FIXED_START}"
            ]
        return []

    def page_order_errors(self, where: str, entry: Any) -> list[str]:
        """A paged per-child query whose list a rule counting from a fixed
        start reads before the rule that places each page.

        The first rule that matches a reply reads it, and the simulator
        answers in the first rule's shape. A door that loads the driver only
        names this: the two patterns may never match one reply."""
        if not isinstance(entry, dict) or "page_size" not in entry:
            return []
        child_type, read = entry.get("each_child"), entry.get("query_for")
        if not isinstance(read, str) or not self._has(child_type, read):
            return []
        out_of_order = self._lists.ahead_of_its_pages(child_type, read)
        if out_of_order is None:
            return []
        first, paged = out_of_order
        return [
            f"{where}: every page of this paged query would land on the same "
            f"children of {child_type!r}: responses[{first}], the first child_list "
            f"rule that fills '{read}', counts from a fixed start. Move "
            f"responses[{paged}], which places each page, above it"
        ]

    def _list_read_errors(self, where: str, read: str) -> list[str]:
        # <child type>.<variable>: a list read sent once, whose reply a
        # child_list rule spreads across every child.
        child_type, _, var = read.partition(".")
        if not isinstance(self._child_types.get(child_type), dict):
            return [
                f"{where}: query_for '{read}': '{child_type}' is not a declared "
                f"child_entity_type"
            ]
        if not self._has(child_type, var):
            return [
                f"{where}: query_for '{read}': '{var}' is not a state variable "
                f"of child type '{child_type}'"
            ]
        if (child_type, var) not in self._lists.filled:
            return [
                f"{where}: query_for '{read}' names a child variable, and no "
                f"child_list rule fills it; a query sent once reports a child "
                f"only through a list"
            ]
        return []

    def _device_read_errors(self, where: str, read: str) -> list[str]:
        if read in self._device_vars:
            return []
        # Two child types can share a variable name, so a bare child variable
        # on a query sent once says nothing about which children it reports.
        owners = self._types_with(read)
        if owners:
            return [
                f"{where}: query_for '{read}' is a child variable; on a query "
                f"sent once, name its child type too: '{owners[0]}.{read}'"
            ]
        return [f"{where}: query_for '{read}' is not a declared state variable"]

    # --- page_size: and the entry's shape ------------------------------------

    def _page_size_errors(self, where: str, entry: dict[str, Any]) -> list[str]:
        # `page_size: N` sends a per-child query once per N children.
        if "page_size" not in entry:
            return []
        page = entry.get("page_size")
        if "each_child" not in entry:
            return [f"{where}: page_size applies to a per-child query (each_child)"]
        if not (_whole(page) and page >= 2):
            return [
                f"{where}: page_size must be a whole number, 2 or more (how "
                f"many children one reply covers)"
            ]
        child_type = entry.get("each_child")
        if "query_for" not in entry and self._lists.type_paged(child_type) is False:
            return [
                f"{where}: every page of this paged query would land on the same "
                f"children of {child_type!r}: its child_list rules count from a "
                f"fixed start. {_FIXED_START}"
            ]
        return []

    def _shape_errors(
        self, where: str, entry: dict[str, Any], osc_form: bool,
    ) -> list[str]:
        read = read_query_entry(entry, osc_form=osc_form)
        if read.form == EACH_CHILD:
            return self._per_child_errors(where, read)
        if read.form is not None:
            return []
        return [
            f"{where}: mapping entries must be {_ENTRY_SHAPES}"
            + (" or {address, args}" if osc_form else "")
        ]

    def _per_child_errors(self, where: str, entry: QueryEntry) -> list[str]:
        errors: list[str] = []
        child_type = entry.each_child
        type_def = self._child_types.get(child_type) if isinstance(child_type, str) else None
        if not isinstance(child_type, str) or child_type not in self._child_types:
            errors.append(
                f"{where}: each_child type {child_type!r} is not a declared "
                f"child_entity_type"
            )
        elif not isinstance(
            type_def.get("instances") if isinstance(type_def, dict) else None, dict
        ):
            errors.append(
                f"{where}: each_child type '{child_type}' declares no instances: "
                f"block, so nothing would ever be polled"
            )
        send = entry.send
        if not isinstance(send, str) or not send:
            errors.append(f"{where}: missing 'send' template")
        elif "child_id" not in placeholder_names(send):
            errors.append(
                f"{where}: 'send' must contain {{child_id}} (a format spec like "
                f"{{child_id:02d}} works too)"
            )
        return errors

    # --- when_state: a gate on the device's own state ------------------------

    def when_state_errors(self, where: str, gate: Any) -> list[str]:
        """A ``when_state:`` gate, on an entry or on the whole poll:
        device-level state variables, each with a value (or a list of values)
        its declared type and enum allow.

        The gate reads the device's own state at runtime; a name that is not
        a device-level variable never holds a value, so the entry would run as
        if ungated forever, and a value the variable can never take shuts it
        for good. Both are refused here, where the author can see them. So is
        empty text: a condition left blank reads as none, but it shuts the
        gate whenever the device reports any text at all.
        """
        if not isinstance(gate, dict) or not gate:
            return [
                f"{where}: when_state must map a state variable to the value it "
                f"must hold, or to a list of values"
            ]
        errors: list[str] = []
        for var, wanted in gate.items():
            errors += self._gate_condition_errors(where, var, wanted)
        return errors

    def _gate_condition_errors(self, where: str, var: Any, wanted: Any) -> list[str]:
        var_def = self._device_vars.get(var)
        if not isinstance(var_def, dict):
            if self._names_a_child_variable(var):
                return [
                    f"{where}: when_state '{var}' is a child variable; the gate "
                    f"reads the device's own state variables only"
                ]
            return [f"{where}: when_state '{var}' is not a declared state variable"]
        values = wanted if isinstance(wanted, list) else [wanted]
        if not values:
            return [f"{where}: when_state.{var} lists no values"]
        vtype = var_def.get("type", "string")
        allowed = declared_enum_values(var_def) if vtype == "enum" else None
        found = (
            _gate_value_error(f"{where}: when_state.{var}", vtype, allowed, value)
            for value in values
        )
        return [error for error in found if error]


def _whole(value: Any) -> bool:
    return isinstance(value, int) and is_number_value(value)


def _number(value: Any) -> bool:
    return is_number_value(value)


# What a gate on a variable of each typed kind waits for, and how a value it
# can never hold is named. The declared type is compared with each name, never
# looked up by hash: a `type:` written as a list is reported, not raised on.
_TYPED_VALUES: tuple[tuple[str, Any, str], ...] = (
    ("boolean", lambda v: isinstance(v, bool),
     "is a boolean; write true or false without quotes, not {!r}"),
    ("integer", _whole, "is a whole number; {!r} is not one"),
    ("number", _number, "is a number; {!r} is not one"),
    ("float", _number, "is a number; {!r} is not one"),
)


def _gate_value_error(
    where: str, vtype: Any, allowed: list[str] | None, value: Any,
) -> str | None:
    """What is wrong with one value a gate waits for, or None."""
    if isinstance(value, str) and not value.strip():
        return (
            f"{where} has no value. Type the value the device reports, or "
            f"remove the condition"
        )
    for name, holds, problem in _TYPED_VALUES:
        if vtype == name:
            return None if holds(value) else f"{where} {problem.format(value)}"
    return _gate_text_error(where, allowed, value)


def _gate_text_error(where: str, allowed: list[str] | None, value: Any) -> str | None:
    if isinstance(value, bool):
        return (
            f"{where} value {value!r} is not text; YAML reads a bare true, false, "
            f"on, off, yes or no as a boolean. Put it in quotes."
        )
    if not isinstance(value, str):
        return f"{where} holds text; put {value!r} in quotes"
    if allowed is not None and value not in allowed:
        return f"{where} value '{value}' is not one of its values ({', '.join(allowed)})"
    return None
