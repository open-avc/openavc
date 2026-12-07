"""How a generated simulator writes a state value back on the wire.

``yaml_auto`` reads the driver's response rules into one table per variable: a
flat variable's ``StateResponse``, one child variable's ``ChildStateResponse``,
and a ``ChildListAnswer`` for a variable a ``child_list`` rule spreads across
children. This module is what those tables do with a value: the value map
first, filed under each value the driver's map writes and read under the value
the simulator holds, both spelled ``condition_eval.value_words`` (so a YAML
``true`` and a boolean state value meet, and a value mapped to null is found
for an empty one). It is the reverse of a reply's map, a value the variable
holds against values the map writes, so the reading is exact; a reading off
the wire is picked by ``compiled_protocol.map_entry``. Then the
templates of every rule that writes the variable, each rendered in each form
the value can take (``wire_forms``), and the first rendering whose own rule
reads the value back is the one sent (``first_read_back``). When no rendering
reads back, or the variable has no template, there is no reply: the simulator
sends nothing rather than a line its own driver ignores. A reply carries the
device's own number: the variable's scale / offset / unknown is applied on the
way out.

Several rules can write one variable because a driver puts a rule for the
device's special codes ahead of the general one, and the driver takes the first
rule that matches; rendering from the first rule alone sent values the general
rule rejects. Flat, child and list replies all render through ``render_first``.

A rule can read several variables off one line (a channel's gain, level and
mute in one notice). Whichever of them is reported, the line carries the
others too (``Sibling``): each read from the device's current state through
``read`` (the child's own, for a child's line), put in its own wire form (the
rule's map turned round, else its conversion), and held to its own group like
the value. A line one of them holds no value for is not sent: a blank or a
stand-in in its place would be read by the driver as that variable's value.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple

from openavc.core.condition_eval import value_words
from openavc.drivers.compiled_protocol import value_to_wire
from openavc.simulator.reply_templates import fill_template, reads_back, slot_text

#: What a line's other variables are read from: a variable's current value, or
#: None when it holds none.
Read = Callable[[str], Any]


@dataclass(frozen=True)
class Sibling:
    """Another variable a rule reads off the same line as the one reported:
    the template slot it fills, its capture group, the variable, and how its
    value goes on the wire, as its own reply would put it: the device's word
    from the rule's map turned round (``words``, keyed by ``value_words``),
    else the value itself through the variable's conversion."""

    slot: str
    group: int
    var: str
    words: dict[str, str] | None = None
    conversion: dict | None = None

    def forms(self, value: Any) -> list[Any]:
        """The wire forms ``value`` can take on this line; none for no
        value. Each is held to the sibling's group when the line is read
        back."""
        if value is None:
            return []
        word = (self.words or {}).get(value_words(value))
        return [word] if word is not None else wire_forms(value, self.conversion)


class Rule(NamedTuple):
    """A response rule's ``match:`` compiled the way the driver reads it
    (``search``), the capture group the value is read from, and the other
    variables it reads off the same line."""

    pattern: re.Pattern
    group: int
    siblings: tuple[Sibling, ...] = ()


#: A rule, or None when its pattern does not compile as written.
ReadBack = Rule | None


def rule_pattern(pattern: str, group: int, siblings: tuple[Sibling, ...] = ()) -> ReadBack:
    """A response rule's pattern, the group its value is read from and the
    other variables its line carries."""
    try:
        return Rule(re.compile(pattern), group, siblings)
    except re.error:
        return None


def sibling_fills(
    siblings: tuple[Sibling, ...], read: Read | None
) -> Iterator[tuple[tuple[Sibling, Any], ...]]:
    """Each way a line's other variables can go out together, one wire form
    each; none at all when one of them holds no value it can be written as
    (or there is nothing to read them from)."""
    if not siblings:
        yield ()
        return
    if read is None:
        return
    choices = []
    for sibling in siblings:
        forms = sibling.forms(read(sibling.var))
        if not forms:
            return
        choices.append([(sibling, form) for form in forms])
    yield from itertools.product(*choices)


def _filled_line(
    template: str, slots: dict[str, Any], fill: tuple[tuple[Sibling, Any], ...]
) -> tuple[str, dict[int, str]]:
    """``template`` with ``slots`` and a sibling fill in, and the text each
    sibling's group must capture."""
    line = fill_template(template, {**slots, **{s.slot: form for s, form in fill}})
    return line, {s.group: _slot_text(template, s.slot, form) for s, form in fill}


def wire_forms(value: Any, conversion: dict | None) -> list[Any]:
    """The ways a value can go out, the simulator's own rendering first.

    A boolean has three: Python's ``True``, the ``true`` most devices send,
    and ``1``. A rule written for the device's lowercase ``(true|false)``
    never reads back ``True``, so a change pushed from the Simulator UI was
    dropped by the driver. A whole number held as a float (a ``number``
    variable's 5.0) has two: ``5.0``, then the ``5`` a rule reading digits
    takes. first_read_back takes the first form the rule reads back."""
    wire = value_to_wire(value, conversion)
    if isinstance(wire, float) and wire.is_integer():
        return [wire, int(wire)]
    if not isinstance(value, bool):
        return [wire]
    forms = [wire, str(value).lower(), "1" if value else "0"]
    return [form for index, form in enumerate(forms)
            if str(form) not in {str(f) for f in forms[:index]}]


def value_text(template: str, wire: Any) -> str:
    """The text a template's value slot renders, padding included."""
    return _slot_text(template, "value", wire)


def _slot_text(template: str, slot: str, wire: Any) -> str:
    text = slot_text(template, slot, wire)
    return str(wire) if text is None else text


def first_read_back(lines: list[tuple[str, dict[int, str], re.Pattern | None]]) -> str | None:
    """The first rendering its rule reads back, else None: each line with
    the text each of its groups must capture and the rule's pattern.

    A rule that matches the line but captures something other than exactly
    the rendered text in a group is not enough: it would hand the driver a
    different value from the one the simulator holds
    (``reply_templates.reads_back``). A rendering with no rule (its pattern
    does not compile) reads nothing back."""
    for line, captures, pattern in lines:
        if pattern is not None and reads_back(pattern, line, captures):
            return line
    return None


def render_first(
    templates: list[tuple[str, ReadBack, dict[str, Any]]],
    value: Any,
    conversion: dict | None,
    read: Read | None = None,
) -> str | None:
    """``value`` rendered through each ``(template, rule, other slots)`` in
    each of its wire forms, with the rule's other variables read through
    ``read``, the first rendering its rule reads back; None when none
    does."""
    forms = wire_forms(value, conversion)
    return first_read_back([
        line
        for entry in templates if entry[1] is not None
        for line in _renderings(entry, forms, read)
    ])


def _renderings(
    entry: tuple[str, Rule, dict[str, Any]], forms: list[Any], read: Read | None
) -> Iterator[tuple[str, dict[int, str], re.Pattern]]:
    """A ``(template, rule, other slots)`` filled with each sibling fill and
    each of the value's wire ``forms``, with the text each group must
    capture."""
    template, rule, slots = entry
    for fill, wire in itertools.product(sibling_fills(rule.siblings, read), forms):
        line, captures = _filled_line(template, {**slots, "value": wire}, fill)
        yield line, {**captures, rule.group: value_text(template, wire)}, rule.pattern


def completed_reply(
    reply: str, rule: ReadBack, slots: dict[str, Any], read: Read | None
) -> str | None:
    """A reply filed whole for one value (a mapped capture's word, a fixed
    value) with ``slots`` filled in and, when its rule reads other variables
    off the line, the first fill of theirs the rule reads back; None when
    there is none."""
    if rule is None or not rule.siblings:
        return fill_template(reply, slots)
    return first_read_back([
        (*_filled_line(reply, slots, fill), rule.pattern)
        for fill in sibling_fills(rule.siblings, read)
    ])


def _wire_id(child_id: Any, id_map: dict[str, str] | None) -> Any:
    """A child's id as the device writes it, through a rule's id map."""
    return child_id if id_map is None else id_map.get(str(child_id), str(child_id))


class _RuleTemplates:
    """The templates of every rule that writes one variable: the first is
    ``template`` (with the rule it came from), the rest are alternates, in
    the order the rules were read. A table sets the three attributes in its
    own constructor, in the order it always held them."""

    template: str | None
    template_rule: ReadBack
    alternates: list[tuple]
    value_map: dict[str, str]
    #: A ``value_map`` reply whose rule reads other variables off its line:
    #: the rule, which completes it when it is sent (``completed_reply``).
    value_rules: dict[str, Rule]

    def file_reply(self, key: str, reply: str, rule: ReadBack = None, *, replace: bool = False) -> bool:
        """File ``reply`` for the value spelled ``key``, with the rule that
        completes it when it carries other variables; an earlier reply for
        the value is kept unless ``replace``. True when filed."""
        if key in self.value_map and not replace:
            return False
        self.value_map[key] = reply
        if rule is not None and rule.siblings:
            self.value_rules[key] = rule
        else:
            self.value_rules.pop(key, None)
        return True

    def _keep(self, template: str, rule: ReadBack, *more: Any) -> bool:
        """Keep a rule's template, an alternate carrying ``more`` after its
        rule; True when it is the first."""
        if self.template is not None:
            self.alternates.append((template, rule, *more))
            return False
        self.template = template
        self.template_rule = rule
        return True


class StateResponse(_RuleTemplates):
    """How the device writes one flat state variable."""

    def __init__(self, state_key: str, conversion: dict | None = None):
        self.state_key = state_key
        # The variable's scale / offset / unknown: the reply carries the
        # device's own number, not the real value the simulator holds.
        self.conversion = conversion
        self.template = None
        self.value_map: dict[str, str] = {}  # e.g., {"true": "Amt1", "false": "Amt0"}
        self.value_rules: dict[str, Rule] = {}
        self.template_rule = None
        self.alternates = []
        # Rules reading the value from the whole match ($0): the bare value
        # is their reply, tried after every template.
        self.whole_match_rules: list[ReadBack] = []

    def add_template(self, template: str, rule: ReadBack) -> None:
        """Keep a rule's template (e.g. "In{value} All"); alternates are
        (template, rule)."""
        self._keep(template, rule)

    def format(self, value: Any, read: Read | None = None) -> str | None:
        """The reply text for ``value``: its value map entry, else the first
        rendering read back, its templates' before the bare value a rule
        reading the whole match takes; None when none reads back. ``read``
        gives the device's other variables a line also carries."""
        key = value_words(value)
        reply = self.value_map.get(key)
        if reply is not None:
            return completed_reply(reply, self.value_rules.get(key), {}, read)
        templates = [] if self.template is None else [
            (template, rule, {})
            for template, rule in ((self.template, self.template_rule), *self.alternates)
        ]
        templates += [("{value}", rule, {}) for rule in self.whole_match_rules]
        return render_first(templates, value, self.conversion, read) if templates else None


class ChildStateResponse(_RuleTemplates):
    """How the device writes one (child type, state variable) pair, from the
    driver's child_set: response rules. The template carries a {child_id}
    slot alongside {value}; value_map entries carry {child_id} inside each
    mapped reply."""

    def __init__(self, child_type: str, var: str, conversion: dict | None = None):
        self.child_type = child_type
        self.var = var
        self.conversion = conversion
        self.template = None
        self.value_map: dict[str, str] = {}  # e.g. {"true": "Vmt{child_id}*1"}
        self.value_rules: dict[str, Rule] = {}
        # local id -> wire id, from the child_set rule's id map: reversed —
        # a device that reports 0-based ids must answer with them too.
        self.id_wire_map: dict[str, str] | None = None
        self.template_rule = None
        self.alternates = []

    def add_template(
        self, template: str, rule: ReadBack, id_wire_map: dict[str, str] | None
    ) -> None:
        """Keep a rule's template (e.g. "Out{child_id} In{value} Vid") with
        its id map; alternates are (template, rule, id map)."""
        if self._keep(template, rule, id_wire_map):
            self.id_wire_map = id_wire_map

    def format(self, child_id: str, value: Any, read: Read | None = None) -> str | None:
        """Reply text for this child/value, or None when nothing derivable
        represents the value or no rendering reads back. ``read`` gives the
        child's other variables a line also carries."""
        key = value_words(value)
        reply = self.value_map.get(key)
        if reply is not None:
            return completed_reply(
                reply, self.value_rules.get(key),
                {"child_id": _wire_id(child_id, self.id_wire_map)}, read,
            )
        if self.template:
            return render_first([
                (template, rule, {"child_id": _wire_id(child_id, id_map)})
                for template, rule, id_map in (
                    (self.template, self.template_rule, self.id_wire_map),
                    *self.alternates,
                )
            ], value, self.conversion, read)
        return None


@dataclass(eq=False)
class ChildListAnswer:
    """How the device writes one child variable as a list, read back from a
    ``child_list`` response rule: the reply around the list, one item, the
    text between items, and how an item names its child."""

    child_type: str
    var: str
    outer: str                          # e.g. "Vgp0*Out{start} {list}Vid"
    item: str                           # e.g. "{value:02d}" or "{value}>{child_id}"
    item_rule: ReadBack                 # the element, compiled, and the value's group
    separator: str
    by_place: bool                      # items named by place, from start
    start: int                          # the first place when the reply says nothing
    value_words: dict[str, str] | None  # value -> the device's word, from a map
    id_wire_map: dict[str, str] | None  # local id -> wire id
    conversion: dict | None

    def render_list(self, start: int | str, children: list[tuple[str, Any]]) -> str | None:
        """The list reply for ``(child id, value)`` pairs, without the
        delimiter. An item no rule reads back is left out of a list whose
        items name their child; a list read by place has no reply then (a
        hole would move every later child up a place), nor does a list left
        with no items."""
        items = [self.render_item(child_id, value) for child_id, value in children]
        if self.by_place and None in items:
            return None
        kept = [item for item in items if item is not None]
        return self.render(start, kept) if kept else None

    def render_item(self, child_id: str, value: Any) -> str | None:
        """One child's item, or None when its rendering does not read back."""
        wire_id = _wire_id(child_id, self.id_wire_map)
        if self.value_words is not None:
            word = self.value_words.get(value_words(value))
            if word is not None:
                return fill_template(self.item, {"value": word, "child_id": wire_id})
        return render_first(
            [(self.item, self.item_rule, {"child_id": wire_id})], value, self.conversion
        )

    def render(self, start: int | str, items: list[str]) -> str:
        return fill_template(
            self.outer, {"list": self.separator.join(items), "start": start}
        )
