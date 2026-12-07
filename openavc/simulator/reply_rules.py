"""Reading a driver's response rules into a generated simulator's reply tables.

The tables are ``state_replies``' (how a value goes back on the wire); this
module is what fills them: a flat variable's ``StateResponse`` from the flat
mappings each text rule writes, read as the runtime reads them
(``reply_rule``: its ``mappings:`` and its ``set:``, both kept), a child
variable's ``ChildStateResponse`` from each ``child_set:``, and a
``ChildListAnswer`` from each ``child_list:``. A rule is read backwards: its
pattern becomes the reply, with the value's capture as the ``{value}`` slot
(and the child id's as ``{child_id}``), a mapped capture as one reply per
value, and a fixed value as a whole reply. Every other variable the rule reads
from a capture is a ``Sibling`` slot of that reply (``_siblings``), filled from
state when it is sent; one the walk cannot place on the line is left off it.

Which rule wins when several write one variable is part of the reply, and
differs by table, as the pins hold it:

- flat: the templates in rule order (the first is the template, the rest are
  alternates the reply falls back on); a fixed-text reply is the LAST rule's,
  a map reversal's the FIRST's among rules reading one variable, else the
  first's, so a mapped value is not reported with a broad line that reports
  the rule's other variables too.
- child: rules whose ``child_set`` names one variable bind before broader
  ones, then rule order; a value's reply and the id map are the first's.
- list: the first rule for a variable.

A table is created for each variable a rule writes (what the runtime reads
from it, ``reply_rule``), before the rule's value is judged, so a variable
whose rules give no usable reply has an empty table; one a rule names only
with a reference that names no capture has none, as the runtime writes none.

Every capture reference is read as the runtime reads it (``capture_ref``), so
a ``mappings:`` entry that names no group is the whole match, as it is on the
equipment, and has no reply to model; a ``child_list:``'s list, item id and
start are read by the runtime's own readers (``child_routes``), so a list the
runtime refuses is not modelled. A reply slot is a numbered capture; a flat
value read from the whole match (``$0``) is answered with the bare value, when
its rule reads that back, after every template.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

from openavc.core.condition_eval import value_words
from openavc.drivers.capture_ref import capture_group, names_a_capture
from openavc.drivers.child_routes import list_capture, list_id, list_start
from openavc.drivers.compiled_protocol import conversion_of
from openavc.drivers.reply_rule import REGEX, read_reply_rule
from openavc.simulator.reply_templates import (
    emit_literal,
    emit_template,
    emit_template_multi,
    fill_template,
)
from openavc.simulator.state_replies import (
    ChildListAnswer,
    ChildStateResponse,
    Sibling,
    StateResponse,
    first_read_back,
    rule_pattern,
    value_text,
)

ChildVars = Callable[[str], dict]


def reversed_ids(raw_map: Any) -> dict[str, str] | None:
    """An id ``map:`` turned round, as text both ways: a child's local id ->
    the device's id (a reply), or the device's -> the local one (a command
    reading its capture). None without a map."""
    if isinstance(raw_map, dict) and raw_map:
        return {str(v): str(k) for k, v in raw_map.items()}
    return None


def mappings_to_set(mappings: list[dict]) -> dict[str, Any]:
    """Convert canonical response mappings to the simulator's ``set`` shorthand.

    The flat reader understands ``match`` + ``set`` (state → a literal value
    or a ``$N`` capture), so an inline response (which normalizes to ``match``
    + ``mappings``) is remapped here: a fixed ``value`` becomes the literal, a
    ``group`` becomes ``$<n>`` (``$0``, the whole match, when it names none).
    """
    out: dict[str, Any] = {}
    for m in mappings:
        if not isinstance(m, dict):
            continue
        state = m.get("state")
        if not state:
            continue
        out[str(state)] = m["value"] if "value" in m else _as_ref(m.get("group", 0))
    return out


def _as_ref(group: Any) -> str:
    """A ``mappings:`` group as the ``set:`` shorthand's ``$N``: a reference
    already written that way is kept, a number gains its ``$``, so one that
    names no capture still reads as none."""
    return group if names_a_capture(group) else f"${group}"


def _slot(ref: Any) -> int | None:
    """The capture a reply's ``{value}`` slot takes: the one ``ref`` names
    (``capture_ref``), when it is a numbered capture (1 or more)."""
    group = capture_group(ref, default=None)
    return group if group else None


#: A variable a rule reads from a numbered capture: its group and the rule's
#: map for it (wire token -> value), if any.
Captured = dict[str, tuple[int, Any]]


def _siblings(
    captured: Captured, var: str, taken: set[int | None], conversion: Callable[[str], dict | None]
) -> tuple[Sibling, ...]:
    """The other variables ``var``'s reply carries: each one ``captured``
    names but ``var``, at a group no slot of the reply already holds
    (``taken``), the first named for a group."""
    out: list[Sibling] = []
    for other, (group, value_map) in captured.items():
        if other == var or group in taken:
            continue
        taken = taken | {group}
        out.append(Sibling(f"s{group}", group, other, _words(value_map), conversion(other)))
    return tuple(out)


def _words(value_map: Any) -> dict[str, str] | None:
    """A rule's map (wire token -> value) turned round: each value, spelled
    ``value_words``, to the first token written for it."""
    if not isinstance(value_map, dict) or not value_map:
        return None
    words: dict[str, str] = {}
    for token, value in value_map.items():
        words.setdefault(value_words(value), str(token))
    return words


def _emitted(
    pattern: str, slots: dict[int, str], siblings: tuple[Sibling, ...]
) -> tuple[str | None, tuple[Sibling, ...]]:
    """The reply ``pattern`` gives with ``slots`` and a slot for each
    sibling, and the siblings it carries: one the walk cannot place on the
    line (an optional part it leaves out) is left off, so the line does not
    carry it at all."""
    placed = tuple(
        sibling for sibling in siblings
        if emit_template_multi(pattern, {**slots, sibling.group: "{%s}" % sibling.slot})
    )
    with_siblings = {**slots, **{s.group: "{%s}" % s.slot for s in placed}}
    template = emit_template_multi(pattern, with_siblings)
    if template is None and placed:
        return emit_template_multi(pattern, slots), ()
    return template, placed


# ── flat variables ──


def flat_replies(
    responses: Any, var_def_for: Callable[[str], dict]
) -> dict[str, StateResponse]:
    """Each flat variable's StateResponse, from every text rule that sets it.
    A JSON-body rule fills state from a parsed object, not a regex template,
    so there is no literal to rebuild a reply from; an OSC address rule is
    read elsewhere (``osc_addresses``)."""
    tables: dict[str, StateResponse] = {}
    rules = list(_text_rules(responses))
    for rule in rules:
        rule.read_values(tables, var_def_for)
    for rule in sorted(rules, key=lambda rule: not rule.reads_one_variable):
        rule.reverse_maps(tables)
    return tables


def _text_rules(responses: Any) -> Iterator[_FlatRule]:
    """Each text rule, in file order, read for the flat variables it sets."""
    for resp_def in responses:
        if isinstance(resp_def, dict):
            rule = read_reply_rule(resp_def)
            if rule.form == REGEX:
                yield _FlatRule(resp_def, rule.mappings)


def _reversible(mapping: Any) -> bool:
    """A mapping whose ``map:`` turns a capture into the value it stores."""
    if not isinstance(mapping, dict) or "value" in mapping:
        return False
    return bool(mapping.get("state")) and isinstance(mapping.get("map"), dict)


class _FlatRule:
    """One text rule read for the flat variables it sets: the flat mappings
    it writes (``reply_rule``), read as a ``set:``, with the mappings whose
    ``map:`` must be reversed.

    A rule is read in two passes, so that a value a broad rule maps is not
    reported with the broad rule's line (which reports its other variables
    too) when a narrower rule maps it: in file order, its templates (the
    first is the template, the rest alternates) and fixed-text replies (the
    last rule's wins); then, a rule reading one variable before broader ones
    and otherwise in file order, its map reversals (the first's wins), as the
    child tables bind."""

    def __init__(self, resp_def: dict, mappings: tuple[Any, ...]) -> None:
        pattern = resp_def.get("match", "")
        # A pattern that is not text gives no reply (the checker names it).
        self.pattern = pattern if isinstance(pattern, str) else ""
        self.set_dict = mappings_to_set(list(mappings))
        self.map_reversals = [m for m in mappings if _reversible(m)]
        self.has_captures = bool(re.search(r"\(.*\)", self.pattern))
        maps = {str(m["state"]): m["map"] for m in self.map_reversals}
        self.captured: Captured = {}
        for key, set_value in self.set_dict.items():
            group = _slot(set_value) if names_a_capture(set_value) else None
            if group:
                self.captured[key] = (group, maps.get(key))
        self._conversion: Callable[[str], dict | None] = lambda key: None

    def _template(self, key: str, group: int) -> tuple[str | None, tuple[Sibling, ...]]:
        """``key``'s reply with its value at ``group``, and the rule's other
        variables it carries."""
        siblings = _siblings(self.captured, key, {group}, self._conversion)
        return _emitted(self.pattern, {group: "{value}"}, siblings)

    @property
    def reads_one_variable(self) -> bool:
        return len(self.set_dict) == 1

    def read_values(
        self, tables: dict[str, StateResponse], var_def_for: Callable[[str], dict]
    ) -> None:
        """A table for each variable the rule writes, and its value: ``$0`` is
        the whole match, so the rule reads a bare value; a ``$N`` on a pattern
        with captures is the template with that capture as the value (a
        reference that is no number gives none); any other value is the
        pattern's literal text, filed under the value."""
        self._conversion = lambda key: conversion_of(var_def_for(key))
        for state_key, set_value in self.set_dict.items():
            if state_key not in tables:
                tables[state_key] = StateResponse(
                    state_key, conversion_of(var_def_for(state_key))
                )
            self._read_value(tables[state_key], value_words(set_value))

    def reverse_maps(self, tables: dict[str, StateResponse]) -> None:
        for mapping in self.map_reversals:
            self._reverse_map(tables, mapping)

    def _read_value(self, sr: StateResponse, set_value: str) -> None:
        if names_a_capture(set_value) and capture_group(set_value) == 0:
            sr.whole_match_rules.append(rule_pattern(self.pattern, 0))
            return
        if self._is_template(set_value):
            self._add_template(sr, set_value)
            return
        literal = emit_literal(self.pattern)
        if literal:
            sr.file_reply(set_value, literal, replace=True)

    def _is_template(self, set_value: str) -> bool:
        return self.has_captures and names_a_capture(set_value)

    def _add_template(self, sr: StateResponse, set_value: str) -> None:
        group = _slot(set_value)
        template, siblings = self._template(sr.state_key, group) if group else (None, ())
        if template:
            sr.add_template(template, rule_pattern(self.pattern, group, siblings))

    def _reverse_map(self, tables: dict[str, StateResponse], mapping: dict) -> None:
        """A mapping's ``map:`` stores the friendly value in state (the wire
        token -> the friendly word), so the template would put the friendly
        word on the wire: file each friendly value under the reply with its
        wire token in the mapping's capture instead, when the rule reads that
        token back (a token its capture cannot take gives no reply)."""
        group = _slot(capture_group(mapping.get("group")))
        template = emit_template(self.pattern, group) if group else None
        sr = tables.get(str(mapping["state"])) if template else None
        if sr is None:
            return
        rule = rule_pattern(self.pattern, group)
        full, siblings = self._template(sr.state_key, group)
        full_rule = rule_pattern(self.pattern, group, siblings)
        for raw, friendly in mapping["map"].items():
            # read back on the line without the other variables, which are
            # filled (and read back) when it is sent
            reply = first_read_back([(
                fill_template(template, {"value": raw}),
                {group: value_text(template, raw)},
                None if rule is None else rule.pattern,
            )])
            if reply is not None:
                if full is not None and siblings:
                    reply = fill_template(full, {"value": raw})
                sr.file_reply(value_words(friendly), reply, full_rule)


# ── child variables ──


def child_replies(
    responses: Any, child_types: dict, child_vars: ChildVars
) -> dict[tuple[str, str], ChildStateResponse]:
    """Each (child type, variable)'s ChildStateResponse, from every
    ``child_set:`` entry that names it with a capture for the child id; a
    literal id serves one hardwired child and has no reply of its own."""
    tables: dict[tuple[str, str], ChildStateResponse] = {}
    if not child_types or not isinstance(responses, list):
        return tables
    entries = list(_child_set_entries(responses, child_types))
    for exact_only in (True, False):
        for pattern, entry in entries:
            if exact_only == (len(entry["state"]) == 1):
                _read_child_entry(tables, pattern, entry, child_vars)
    return tables


def _child_set_entries(responses: list, child_types: dict):
    """Each ``child_set`` entry naming a known child type's state, with its
    rule's pattern."""
    for resp in responses:
        rule = _child_set_rule(resp)
        if rule is not None:
            pattern, raw = rule
            yield from ((pattern, e) for e in raw if _names_child_state(e, child_types))


def _child_set_rule(resp: Any) -> tuple[str, list] | None:
    if not isinstance(resp, dict):
        return None
    raw = resp.get("child_set")
    pattern = resp.get("match", "")
    if not isinstance(raw, list) or not pattern:
        return None
    return pattern, raw


def _names_child_state(entry: Any, child_types: dict) -> bool:
    if not isinstance(entry, dict):
        return False
    return entry.get("type") in child_types and isinstance(entry.get("state"), dict)


def _read_child_entry(
    tables: dict[tuple[str, str], ChildStateResponse],
    pattern: str, entry: dict, child_vars: ChildVars,
) -> None:
    id_group, wire_id_map = _child_set_id_group(entry)
    if id_group is None:
        return
    ctype = entry["type"]
    reader = _ChildValue(pattern, id_group, wire_id_map, _child_captured(entry["state"]),
                         lambda prop: conversion_of(child_vars(ctype).get(prop)))
    for prop, expr in entry["state"].items():
        key = (ctype, prop)
        if key not in tables:
            tables[key] = ChildStateResponse(
                ctype, prop, conversion_of(child_vars(ctype).get(prop))
            )
        reader.read_into(tables[key], expr)


def _child_captured(state: dict) -> Captured:
    """Each property a ``child_set`` entry reads from a numbered capture,
    read as ``_ChildValue.read_into`` reads it: its group and its map."""
    captured: Captured = {}
    for prop, expr in state.items():
        if names_a_capture(expr):
            group, value_map = _slot(expr), None
        elif isinstance(expr, dict) and "group" in expr:
            group, value_map = _slot(capture_group(expr["group"], default=None)), expr.get("map")
        else:
            continue
        if group:
            captured[prop] = (group, value_map)
    return captured


def _child_set_id_group(entry: dict) -> tuple[int | None, dict[str, str] | None]:
    """The capture group holding a child_set rule's child id (``$N``, or
    ``{group: N | $N, map}``), plus the local-id -> wire-id map (the reverse
    of the rule's wire -> local ``map:``) a reply must apply to put the
    device's own id form back on the wire."""
    cid = entry.get("id")
    if isinstance(cid, dict):
        group = capture_group(cid.get("group"), default=None)
        return (None, None) if group is None else (group, reversed_ids(cid.get("map")))
    if names_a_capture(cid):
        return capture_group(cid), None
    return None, None


class _ChildValue:
    """One child_set property expression read into its table: a capture ref
    is the ``{value}`` template, a mapped capture one reply per mapped value,
    a static value (bare or ``{value: ...}``) a whole reply carrying only the
    child id."""

    def __init__(
        self, pattern: str, id_group: int, wire_id_map: dict[str, str] | None,
        captured: Captured, conversion: Callable[[str], dict | None],
    ):
        self.pattern = pattern
        self.id_group = id_group
        self.wire_id_map = wire_id_map
        self.captured = captured
        self.conversion = conversion

    def read_into(self, sr: ChildStateResponse, expr: Any) -> None:
        if names_a_capture(expr):
            group = capture_group(expr)
            if group is not None:
                self._template(sr, group)
        elif isinstance(expr, dict):
            self._read_long_form(sr, expr)
        else:
            self._reply(sr, expr, {self.id_group: "{child_id}"})

    def _read_long_form(self, sr: ChildStateResponse, expr: dict) -> None:
        if "group" in expr:
            group = capture_group(expr["group"], default=None)
            if group is not None:
                self._capture(sr, group, expr.get("map"))
        elif "value" in expr:
            self._reply(sr, expr["value"], {self.id_group: "{child_id}"})

    def _capture(self, sr: ChildStateResponse, group: int, value_map: Any) -> None:
        if not (isinstance(value_map, dict) and value_map):
            self._template(sr, group)
            return
        for wire_tok, value in value_map.items():
            self._reply(sr, value, {self.id_group: "{child_id}", group: str(wire_tok)})

    def _with_siblings(
        self, sr: ChildStateResponse, slots: dict[int, str], group: int | None
    ) -> tuple[str | None, tuple[Sibling, ...]]:
        """The reply with ``slots``, and the entry's other captured
        properties it carries."""
        siblings = _siblings(self.captured, sr.var, {self.id_group, group}, self.conversion)
        return _emitted(self.pattern, slots, siblings)

    def _template(self, sr: ChildStateResponse, group: int) -> None:
        template, siblings = self._with_siblings(
            sr, {self.id_group: "{child_id}", group: "{value}"}, group
        )
        if template:
            sr.add_template(
                template, rule_pattern(self.pattern, group, siblings), self.wire_id_map
            )

    def _reply(self, sr: ChildStateResponse, value: Any, slots: dict[int, str]) -> None:
        """File ``value``'s whole reply, unless an earlier rule did; the id
        map comes with the first reply."""
        vkey = value_words(value)
        if vkey in sr.value_map:
            return
        value_group = next((group for group in slots if group != self.id_group), None)
        reply, siblings = self._with_siblings(sr, slots, value_group)
        if reply:
            sr.file_reply(vkey, reply, rule_pattern(self.pattern, value_group or 0, siblings))
            if sr.id_wire_map is None:
                sr.id_wire_map = self.wire_id_map


# ── child lists ──


def list_answers(
    responses: Any, child_types: dict, child_vars: ChildVars
) -> dict[tuple[str, str], ChildListAnswer]:
    """Each ``child_list`` rule read back into how the device writes the
    list, per child variable it fills: the reply with the list (and the
    page's start) as slots, one item with the value (and its child id) as
    slots. A variable a rule fills from a static, or a rule whose patterns
    the emitter cannot model (a lookaround), gets nothing."""
    answers: dict[tuple[str, str], ChildListAnswer] = {}
    for resp in responses or []:
        frame = _read_list_frame(resp, child_types)
        if frame is not None:
            frame.answer_into(answers, child_vars)
    return answers


def _list_rule(resp: Any, child_types: dict) -> tuple[dict, str] | None:
    """A ``child_list`` rule's spec and reply pattern; None for one the
    reader cannot use."""
    if not isinstance(resp, dict):
        return None
    spec = resp.get("child_list")
    pattern = resp.get("match")
    if not isinstance(spec, dict) or not isinstance(pattern, str):
        return None
    if spec.get("type") not in child_types or not isinstance(spec.get("element"), str):
        return None
    return (spec, pattern) if isinstance(spec.get("state"), dict) else None


def _list_place(spec: dict) -> tuple[int, int | None, dict[str, str] | None, int, int | None] | None:
    """How a list rule places its items, read by the runtime's readers: the
    reply's list capture, the item's id capture (None by place), the
    local-id -> wire-id map, and the start (its capture, else its number);
    None when the runtime refuses the list, its id or its start."""
    list_group = list_capture(spec.get("group", 1))
    cid = spec.get("id")
    read_id = list_id(cid)
    start = list_start(spec.get("start", 1))
    if None in (list_group, read_id, start):
        return None
    id_wire_map = reversed_ids(cid.get("map")) if isinstance(cid, dict) else None
    kind, value = start
    start_group = value if kind == "group" else None
    return list_group, read_id[0], id_wire_map, (1 if kind == "group" else value), start_group


def _read_list_frame(resp: Any, child_types: dict) -> _ListFrame | None:
    """What one ``child_list`` rule says about the whole list; None when the
    runtime refuses its list, id or start, or its reply cannot be modelled."""
    rule = _list_rule(resp, child_types)
    if rule is None:
        return None
    spec, pattern = rule
    place = _list_place(spec)
    if place is None:
        return None
    list_group, id_group, id_wire_map, start, start_group = place
    cid = spec.get("id")
    outer_slots = {list_group: "{list}"}
    if cid is None and start_group is not None:
        outer_slots[start_group] = "{start}"
    outer = emit_template_multi(pattern, outer_slots)
    if outer is None:
        return None
    return _ListFrame(
        spec["type"], spec["element"], spec["state"], spec.get("separator") or "",
        cid is None, outer, id_group, id_wire_map, start,
    )


def _list_value(expr: Any) -> tuple[int | None, dict[str, str] | None] | None:
    """A list variable's item capture and its device words (value -> word,
    the first word for a value winning); None for a static value."""
    if names_a_capture(expr):
        return _slot(expr), None
    if not (isinstance(expr, dict) and "group" in expr):
        return None
    raw_map = expr.get("map")
    if not (isinstance(raw_map, dict) and raw_map):
        return _slot(expr.get("group")), None
    words: dict[str, str] = {}
    for word, value in raw_map.items():
        words.setdefault(value_words(value), str(word))
    return _slot(expr.get("group")), words


@dataclass
class _ListFrame:
    """What one ``child_list`` rule says about the whole list: the reply
    around it, how an item names its child (by its id capture, through the
    id map, or by place from ``start``), the text between items."""

    ctype: str
    element: str
    state_map: dict
    separator: str
    by_place: bool
    outer: str
    id_group: int | None
    id_wire_map: dict[str, str] | None
    start: int

    def answer_into(
        self, answers: dict[tuple[str, str], ChildListAnswer], child_vars: ChildVars
    ) -> None:
        """Each variable this rule fills that no earlier rule answered."""
        for var, expr in self.state_map.items():
            key = (self.ctype, var)
            if key in answers:
                continue
            answer = self._answer(var, expr, child_vars)
            if answer is not None:
                answers[key] = answer

    def _answer(self, var: str, expr: Any, child_vars: ChildVars) -> ChildListAnswer | None:
        read = _list_value(expr)
        if read is None:
            return None
        group, value_words = read
        if group is None or group == self.id_group:
            return None
        item_slots = {group: "{value}"}
        if self.id_group is not None:
            item_slots[self.id_group] = "{child_id}"
        item = emit_template_multi(self.element, item_slots)
        if item is None:
            return None
        return ChildListAnswer(
            self.ctype, var, self.outer, item, rule_pattern(self.element, group),
            self.separator, self.by_place, self.start, value_words, self.id_wire_map,
            conversion_of(child_vars(self.ctype).get(var)),
        )
