"""A YAML driver's text reply rules: a regex per rule over each framed line.

The rules worth knowing before changing anything here:

* A reply is offered to the JSON-body rules first (``JsonReplies``). A body
  one of them read is finished with: the json rules are the ones that
  understand this device's replies, and letting the regex table loose on the
  same text would double-write. ``after_json`` is the opt-in for a body
  carrying values AND something no json key reads (an error field beside the
  readings): then only the rules declaring it are offered the text.
* First match wins. A rule whose ``only_when:`` does not hold has not
  consumed the line, so a later rule may still take it; one whose throttle
  window is open has consumed it, and its writes are held for the window's
  end. The window is per routed child (``_text_scope``), so one rule can
  serve N children.
* A ``child_set:`` entry names its child by a capture or a literal; a
  ``child_list:`` entry spreads one reply's list across children, each item
  by its own id capture or by its place counted from ``start``. Either way
  the id is placed (``ReplyValues._place_child``, the rules in
  ``child_placement``) before anything is written.
* A line is read once a rule matches it and applies, unless the rule's only
  work was children it could place none of (``child_placement.reply_read``).
  The rule runs under its own guard (``reply_guard``), so one that fails
  reading the line has still read it. A line no rule read is counted as
  unread for the poll loop's unread-replies check; one no rule matched is
  also told to a contract observer.

Which rule reads a line is decided by module functions the runtime and the
simulator validator both call: ``first_text_rule`` (the first that matches
and whose gate is open), ``text_rules`` (the table a line is offered once the
json rules have or have not read it) and ``line_read`` (the whole order, as
``_read_text_reply`` walks it, without writing).

``TextReplies`` is a mixin ``ConfigurableDriver`` inherits, so every name
stays on the driver object. From its host it needs ``device_id``, the
compiled ``_compiled_responses``, ``_json_responses`` and
``_after_json_responses`` tables, the message counters, ``_rule_applies``,
``_throttle_hold``, ``_apply_writes``, ``_follow_up``, ``_observe``,
``_rule_guard``, what ``JsonReplies`` and what ``ReplyValues`` provide.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from openavc.drivers.child_placement import (
    NO_START,
    PLACED,
    ChildReads,
    reply_read,
    unplaceable,
)
from openavc.drivers.contract_events import UNMATCHED_RESPONSE
from openavc.drivers.json_replies import JSON_PATH_MISSING, extract_json_path, json_body_read
from openavc.drivers.reply_guard import TEXT
from openavc.utils.logger import get_logger

# These lines have always logged under the YAML driver runtime's name, which
# the IDE's log view shows as their source.
log = get_logger("openavc.drivers.configurable")

# A value a mapping names that the line does not carry.
_UNREAD = JSON_PATH_MISSING


def _group(match: re.Match[str], group: Any) -> Any:
    """A capture, or None when the rule names one the match does not have."""
    try:
        return match.group(group)
    except (IndexError, re.error):
        return None


def _named_id(cm: dict[str, Any], match: re.Match[str]) -> Any:
    """The wire id a ``child_set`` entry names: its literal, or its capture
    (None for an optional one that did not take part)."""
    id_kind, id_val = cm["id"]
    return _group(match, id_val) if id_kind == "group" else id_val


def _first_item_id(spec: dict[str, Any], match: re.Match[str]) -> Any:
    """The wire id the first item of a list that names its children by id
    carries, or None."""
    first = spec["element"].search(_group(match, spec["group"]) or "")
    return _group(first, spec["id_group"]) if first else None


def _list_items(spec: dict[str, Any], text: str) -> list[re.Match[str] | None]:
    """A list's items: split on the separator, each trimmed item matched by
    the element whole (one that does not still holds its place); without a
    separator, the element found along the list one after another."""
    element: re.Pattern[str] = spec["element"]
    if spec["separator"] is not None:
        return [element.fullmatch(part.strip()) for part in text.split(spec["separator"])]
    # An empty match places nothing and is not a place in the list.
    return [m for m in element.finditer(text) if m.end() > m.start()]


def _list_start(start_spec: tuple[str, Any], match: re.Match[str]) -> tuple[Any, Any]:
    """The id the list's first place names, and the start as the reply
    wrote it. The id is ``_UNREAD`` when the reply does not say where its
    list begins: placing it anyway could write one page over another."""
    kind, value = start_spec
    if kind != "group":
        return value, None
    raw = _group(match, value)
    try:
        return int(str(raw).strip()), raw
    except (TypeError, ValueError):
        return _UNREAD, raw


def _item_id(item: re.Match[str] | None, place: int, start: Any, id_group: Any) -> Any:
    """The wire id one list item names: its own capture, else its place.
    ``_UNREAD`` for an item that does not match the element (it holds its
    place and is read no further) and one that names no id of its own."""
    if item is None:
        return _UNREAD
    if id_group is None:
        return start + place
    raw_id = _group(item, id_group)
    return _UNREAD if raw_id is None else raw_id


def first_text_rule(
    rules: list[Any], text: str, applies: Callable[[Any], bool]
) -> tuple[Any, re.Match[str]] | None:
    """The first compiled regex rule whose pattern finds ``text`` and whose
    ``only_when:`` gate is open (``applies``), with its match; None when
    none does. A rule whose gate is shut has not taken the line, so a later
    rule may."""
    for rule in rules:
        match = rule[0].search(text)
        if match and applies(rule[4]):
            return rule, match
    return None


def text_rules(responses: list[Any], after_json: list[Any], read_by_json: bool) -> list[Any]:
    """The regex rules a line is offered: every one, or once a json rule
    has read the body, the ``after_json`` ones alone."""
    return after_json if read_by_json else responses


def line_read(text: str, tables: Any, applies: Callable[[Any], bool]) -> bool:
    """Whether a rule reads one framed line, in the order the runtime offers
    it (``_read_text_reply``): the json rules, then the first regex rule of
    the table that leaves. ``tables`` is a ``CompiledProtocol``. A rule's
    children are taken as placed."""
    read_by_json = json_body_read(text, tables.json_responses, applies)
    eligible = text_rules(tables.responses, tables.after_json_responses, read_by_json)
    return read_by_json or first_text_rule(eligible, text, applies) is not None


class TextReplies:
    """Regex reply rules, for ``ConfigurableDriver``."""

    # Supplied by BaseDriver / ConfigurableDriver / JsonReplies / ReplyValues;
    # declared here for the methods.
    device_id: str
    _compiled_responses: list[Any]
    _json_responses: list[Any]
    _after_json_responses: list[Any]
    _parsed_messages: int
    _last_unread: str
    _rule_applies: Callable[[Any], bool]
    _throttle_hold: Callable[..., bool]
    _apply_writes: Callable[..., None]
    _follow_up: Callable[..., None]
    _observe: Callable[..., None]
    _apply_json_responses: Callable[[str], bool]
    _rule_guard: Callable[..., Any]
    _place_child: Callable[..., Any]
    _child_scope: Callable[[dict[str, Any], Any], str]
    _told: Callable[..., Any]
    _convert_declared: Callable[[Any, str], Any]
    _mapped_reading: Callable[..., Any]
    _convert_value: Callable[[Any, str], Any]

    def _read_text_reply(self, text: str) -> None:
        """Offer one framed, non-empty line to the json rules, then the
        regex rules."""
        read_by_json = bool(self._json_responses) and self._apply_json_responses(text)
        if read_by_json:
            self._parsed_messages += 1
        # A body a json rule read was read, whether or not an after_json rule
        # also wanted it.
        if self._apply_first_text_rule(text, read_by_json) or read_by_json:
            return
        log.debug(f"[{self.device_id}] Unmatched response: {text!r}")
        self._last_unread = text[:80]
        self._observe(UNMATCHED_RESPONSE, text=text)

    def _apply_first_text_rule(self, text: str, read_by_json: bool) -> bool:
        """Apply the first rule that matches and applies; False when none
        does. After the json rules read the body, only the after_json rules
        are offered it."""
        eligible = text_rules(self._compiled_responses, self._after_json_responses, read_by_json)
        # Before anything is written, and before the throttle: a rule that
        # does not apply right now has not consumed this frame.
        chosen = first_text_rule(eligible, text, self._rule_applies)
        if chosen is None:
            return False
        rule, match = chosen
        # Read unless the rule says it placed nothing it could: one that
        # fails reading it has still read it (reply_guard).
        read = True
        try:
            with self._rule_guard(TEXT, rule, text=text):
                read = self._apply_text_rule(rule, match)
        finally:
            self._count_text_read(text, read, read_by_json)
        return True

    def _count_text_read(self, text: str, read: bool, read_by_json: bool) -> None:
        """Count a line a rule matched: read, or (its only children placed
        nowhere) unread, kept as the sample the unread-replies check logs. A
        body a json rule read was counted there."""
        if read_by_json:
            return
        if read:
            self._parsed_messages += 1
        else:
            self._last_unread = text[:80]

    def _apply_text_rule(self, rule: Any, match: re.Match[str]) -> bool:
        """Apply one matched rule; whether it read the line
        (``child_placement.reply_read``)."""
        pattern, mappings, child_mappings, tstate, _condition, follow_ups = rule
        flat = self._text_flat_reads(match, mappings)
        reads = (
            self._resolve_child_mappings(match, child_mappings)
            if child_mappings else ChildReads()
        )
        children = reads.writes
        scope = self._text_scope(child_mappings, match)
        if self._throttle_hold(tstate, scope, flat, children):
            log.debug(f"[{self.device_id}] Response throttled: {pattern.pattern}")
        else:
            self._apply_writes(flat, children)
            log.debug(f"[{self.device_id}] Response matched: {pattern.pattern}")
            if follow_ups:
                self._follow_up(rule, follow_ups, scope, children)
        return reply_read(reads.placements, bool(flat))

    def _text_scope(self, child_mappings: list[dict[str, Any]], match: re.Match[str]) -> str:
        """What a rule's throttle window and follow-up round are kept for:
        the children the line names, so a rule serving N children has one of
        each per child. ``""``, one for the rule, when it names none."""
        return "|".join(self._entry_scope(cm, match) for cm in child_mappings or ())

    def _entry_scope(self, cm: dict[str, Any], match: re.Match[str]) -> str:
        """One entry's part of it: its child, or its list's page. One reply
        writes a whole list, so a list is one scope; a device that answers a
        page at a time gets one per page, by where the page begins."""
        if "list" not in cm:
            return self._child_scope(cm, _named_id(cm, match))
        spec = cm["list"]
        if spec["id_group"] is not None:
            return f"list:{self._child_scope(cm, _first_item_id(spec, match))}"
        start, written = _list_start(spec["start"], match)
        return f"list:{cm['type']}:{written if start is _UNREAD else start}"

    def _text_flat_reads(
        self, match: re.Match[str], mappings: list[dict[str, Any]]
    ) -> list[tuple[str, Any]]:
        flat: list[tuple[str, Any]] = []
        for mapping in mappings:
            state_key = mapping.get("state")
            if not state_key:
                continue
            value = self._text_reading(match, mapping)
            if value is not _UNREAD:
                flat.append((state_key, value))
        return flat

    def _text_reading(self, match: re.Match[str], mapping: dict[str, Any]) -> Any:
        """One flat mapping's value: its literal ``value:``, else its capture
        (through its ``json_path`` when it has one, which benefits HTTP/TCP
        JSON replies as it does OSC's), mapped and converted. The compile
        has read the capture's number (``capture_ref``), the whole match
        where the entry names none."""
        if "value" in mapping:
            return self._convert_declared(mapping["value"], mapping.get("type", "string"))
        raw_value = _group(match, mapping["group"])
        if raw_value is None:
            return _UNREAD
        json_path = mapping.get("json_path")
        if json_path is not None:
            extracted = extract_json_path(raw_value, json_path)
            if extracted is JSON_PATH_MISSING:
                return _UNREAD
            raw_value = str(extracted)
        return self._mapped_reading(raw_value, mapping, self._convert_value)

    def _resolve_child_mappings(
        self, match: re.Match[str], child_mappings: list[dict[str, Any]]
    ) -> ChildReads:
        """Read a matched response's captures for child-entity state
        (``child_set:``, ``child_list:``): where each child went, and one
        ``(child type, local id, updates)`` per child placed, written by the
        caller with ``set_child_state_batch``."""
        reads = ChildReads()
        for cm in child_mappings:
            if "list" in cm:
                reads.extend(self._resolve_child_list(match, cm))
                continue
            raw_id = _named_id(cm, match)
            # An optional id capture that did not take part: this reply does
            # not speak of that entry's child (child_placement).
            if raw_id is not None:
                self._child_read(reads, cm, raw_id, match)
        return reads

    def _child_read(
        self, reads: ChildReads, cm: dict[str, Any], raw_id: Any, match: re.Match[str],
    ) -> None:
        """Place one child from a wire id and read its props from the match
        they read their captures from (the rule's match for ``child_set``,
        one item's for ``child_list``)."""
        placement = self._place_child(raw_id, cm)
        updates: dict[str, Any] = {}
        if placement.outcome == PLACED:
            for pm in cm["props"]:
                value = self._text_prop(pm, match, cm["type"])
                if value is not _UNREAD:
                    updates[pm["prop"]] = value
        reads.add(placement, updates)

    def _text_prop(self, pm: dict[str, Any], match: re.Match[str], child_type: str) -> Any:
        if "value" in pm:
            return self._convert_declared(pm["value"], pm.get("type", "string"))
        raw_value = _group(match, pm["group"])
        if raw_value is None:
            return _UNREAD
        return self._mapped_reading(raw_value, pm, self._convert_value, child_type)

    def _resolve_child_list(
        self, match: re.Match[str], cm: dict[str, Any]
    ) -> ChildReads:
        """Spread one reply's list across children (``child_list:``).

        With a separator the list is split on it and every item, trimmed, has
        to match the element whole; an item that does not still holds its
        place, so the items after it keep their children. Without one the
        element is found along the list one after another. An item names its
        child by its own id capture, or by its place counted from ``start``
        (a number, or the rule's capture when the reply says where its page
        begins). Each item is then placed exactly as a ``child_set`` entry
        would be; a place the roster skips is a gap, not a child the device
        named (``child_placement``)."""
        spec = cm["list"]
        reads = ChildReads()
        text = _group(match, spec["group"])
        if not text:
            return reads
        id_group = spec["id_group"]
        start, raw_start = (
            _list_start(spec["start"], match) if id_group is None else (0, None)
        )
        if start is _UNREAD:
            reads.add(self._told(unplaceable(cm["type"], NO_START, raw_start)))
            return reads
        for place, item in enumerate(_list_items(spec, text)):
            raw_id = _item_id(item, place, start, id_group)
            if raw_id is not _UNREAD:
                self._child_read(reads, cm, raw_id, item)
        return reads
