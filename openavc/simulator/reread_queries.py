"""The queries a driver sends besides its poll and start-up, for the simulator to answer.

A response rule's ``then_query:`` and a command's ``read_back:`` send queries
of their own. The runtime sends them (``openavc.drivers.rereads``); the
auto-generated simulator (``yaml_auto``) needs a reply handler for each, and
the validator (``validate``) checks that it has one. ``follow_up_queries`` and
``read_back_queries`` list them in the shapes a poll entry takes, leaving out
a line the poll, the start-up or an earlier entry already answers, so each reply
gets one handler. Which lines those are, and every entry that sends each, is
the driver model's reading (``openavc.drivers.driver_model.query_lines``),
compared by the line sent however each entry is written.
``every_query_entry`` puts the poll and the start-up in front of them, the
list the simulator's per-child and list reads are answered from.

The filter these state over the model's lines: a ``then_query`` on a rule
that is not a text rule is never sent (the runtime runs it on a text rule
only), and an OSC bring-up message is not a line the simulator answers here.
A query line's placeholders are read through ``send_templates``, the token
the command templates are read with.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import partial
from typing import Any

from openavc.drivers.driver_model import (
    POLL,
    READ_BACK,
    START_UP,
    THEN_QUERY,
    DriverModel,
    QueryLine,
    SentLine,
    query_lines,
    read_driver,
    runs_as_command,
)
from openavc.drivers.query_entry import OSC_MESSAGE
from openavc.drivers.spec import placeholder_names
from openavc.simulator.send_templates import declared_placeholders, rename_placeholder



def _poll_and_start_up(model: DriverModel) -> list[Any]:
    """The entries a driver's poll and its start-up send, as authored."""
    return [line.written for line in model.wire.queries if line.origin in (POLL, START_UP)]


def _rules(definition: dict[str, Any]) -> list[Any]:
    responses = definition.get("responses")
    return responses if isinstance(responses, list) else []


def _answers_a_line(rules: list[Any], line: QueryLine) -> bool:
    """A line the simulator answers here: not an OSC bring-up message, and a
    follow-up only on a text rule (the only rule the runtime sends one for)."""
    if line.entry.form == OSC_MESSAGE:
        return False
    return line.origin != THEN_QUERY or _is_text_rule(rules[line.source])


def _sent_before_the_read_backs(definition: dict[str, Any], model: DriverModel) -> tuple[SentLine, ...]:
    """Each line the poll, the start-up and the follow-ups send, once."""
    return query_lines(model, (POLL, START_UP, THEN_QUERY), where=partial(_answers_a_line, _rules(definition)))


def _names_its_variable(line: QueryLine) -> bool:
    return isinstance(line.entry.query_for, str) and bool(line.entry.query_for)


def _answered_from(sent: SentLine) -> QueryLine:
    """The entry the simulator answers a line from, of all that send it: the
    first that names the variable it reads, else the first."""
    return next((line for line in sent.lines if _names_its_variable(line)), sent.lines[0])


def _first_of_each(items: Iterable[Any]) -> list[Any]:
    """Each item once, in the order first seen (compared whole, as ``==``
    compares them)."""
    kept: list[Any] = []
    for item in items:
        if item not in kept:
            kept.append(item)
    return kept


def _is_text_rule(resp: Any) -> bool:
    """A regex rule: neither a JSON-body nor an OSC address rule."""
    if not isinstance(resp, dict):
        return False
    return not (resp.get("json") or "address" in resp)


def _single_child_type(resp: dict[str, Any]) -> str | None:
    """The one child type a rule's ``child_set`` writes, or None when it
    names none or several."""
    routes = resp.get("child_set")
    types = {
        str(e.get("type")) for e in routes if isinstance(e, dict)
    } if isinstance(routes, list) else set()
    return next(iter(types)) if len(types) == 1 else None


def _names_the_child(send: Any) -> bool:
    """A query text carrying a ``{child_id}`` placeholder."""
    return isinstance(send, str) and "child_id" in placeholder_names(send)


def _routed_follow_up(entry: Any, child_type: str | None) -> Any:
    """A follow-up as the simulator answers it: an entry sent once whose
    ``{child_id}`` names the child the rule writes, for every child of that
    type (``each_child``); any other entry as written."""
    if isinstance(entry, dict) and "each_child" in entry:
        return entry
    send = entry.get("send") if isinstance(entry, dict) else entry
    if child_type is None or not _names_the_child(send):
        return entry
    routed = dict(entry) if isinstance(entry, dict) else {"send": send}
    routed["each_child"] = child_type
    return routed


def _rules_follow_ups(definition: dict[str, Any], model: DriverModel) -> Iterator[Any]:
    """Each follow-up a line is answered from, routed, in rule order."""
    rules = _rules(definition)
    answering = {
        line.place
        for sent in _sent_before_the_read_backs(definition, model)
        if (line := _answered_from(sent)).origin == THEN_QUERY
    }
    for line in model.wire.queries:
        if line.place in answering:
            yield _routed_follow_up(line.written, _single_child_type(rules[line.source]))


def follow_up_queries(definition: dict[str, Any]) -> list[Any]:
    """Every regex rule's ``then_query`` entries, in the shapes a poll entry
    takes: the queries a driver sends besides its poll and its start-up, for
    the simulator to answer and its checks to cover.

    An entry sent once whose ``{child_id}`` names the child the rule writes
    comes back as ``{each_child: <that child type>, ...}``: which child a
    report will name is not known ahead, so the simulator answers for every
    child of the type. An entry whose rule names no single child type is
    left as written (the validator refuses it).

    A line the poll, the start-up or an earlier rule already sends is left
    out, compared by the line sent (``{send: VOL?, query_for: volume}`` and
    ``VOL?`` are one line): a driver that reads again what its poll reads
    (every tie, on a front panel notice) would otherwise get each reply's
    handler twice. A follow-up is kept for a line already sent only when it
    is the entry that line is answered from: it names the variable the line
    reads and no earlier entry does."""
    return list(_rules_follow_ups(definition, read_driver(definition)))


def _dict_or_empty(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


@dataclass
class _ReadBackScope:
    """What one driver's read-back queries are built against."""

    commands: dict[str, Any]
    child_types: dict[str, Any]
    #: The driver's own state variables.
    declared: dict[str, Any]


@dataclass
class _ReadBackCommand:
    """What one command's read-back queries are answered from."""

    params: dict[str, Any]
    #: The variables the command ``sets``, in order.
    set_vars: list[Any]


def _read_back_lines(cmd_def: dict[str, Any]) -> list[Any]:
    """A command's ``read_back``, one query or a list of them, as a list."""
    raw = cmd_def.get("read_back")
    return [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []


def _is_query_line(line: Any, commands: dict[str, Any]) -> bool:
    """A read-back entry that is a query of its own: text, not a command's
    name (the simulator answers that command already)."""
    if not isinstance(line, str) or not line:
        return False
    return not runs_as_command(commands, line)


def read_back_query_lines(cmd_def: dict[str, Any], commands: dict[str, Any]) -> Iterator[str]:
    """A command's ``read_back`` entries that are queries of their own, as
    written, in order: text, not the name of one of ``commands`` (``true``
    and a command's name send what the simulator answers already)."""
    for line in _read_back_lines(cmd_def):
        if _is_query_line(line, commands):
            yield line


def _fills_one_child_id(used: list[str], pdef: Any) -> bool:
    """A line whose every placeholder is the same ``child_id`` parameter."""
    return len(set(used)) == 1 and isinstance(pdef, dict) and pdef.get("type") == "child_id"


def _sets_one_child_variable(command: _ReadBackCommand, cvars: Any) -> bool:
    """A command that sets exactly one variable, which the child type declares."""
    return (
        isinstance(cvars, dict)
        and len(command.set_vars) == 1
        and command.set_vars[0] in cvars
    )


def _each_child_read_back(
    line: str, used: list[str], command: _ReadBackCommand, scope: _ReadBackScope
) -> dict[str, Any] | None:
    """A query filled from the command's child_id parameter, answered for
    every child of its type with the value the command set; None when the
    line cannot be enumerated ahead."""
    name = used[0]
    pdef = command.params.get(name)
    ctype = pdef.get("child_type") if isinstance(pdef, dict) else None
    tdef = scope.child_types.get(ctype) if isinstance(ctype, str) else None
    cvars = tdef.get("state_variables") if isinstance(tdef, dict) else None
    if not (_fills_one_child_id(used, pdef) and _sets_one_child_variable(command, cvars)):
        return None
    template = rename_placeholder(line, name, "child_id")
    return {"each_child": ctype, "send": template, "query_for": command.set_vars[0]}


def _plain_read_back(line: str, command: _ReadBackCommand, scope: _ReadBackScope) -> Any:
    """A query with no parameter in it: answered with the value the command
    set when it sets exactly one declared variable, else as written."""
    set_vars = command.set_vars
    if len(set_vars) == 1 and set_vars[0] in scope.declared:
        return {"send": line, "query_for": set_vars[0]}
    return line


def _read_back_entry(line: str, command: _ReadBackCommand, scope: _ReadBackScope) -> Any:
    """One read-back query as the simulator answers it, or None when it is
    left out."""
    used = declared_placeholders(line, command.params)
    if used:
        return _each_child_read_back(line, used, command, scope)
    return _plain_read_back(line, command, scope)


def _read_back_command(cmd_def: dict[str, Any]) -> _ReadBackCommand:
    sets = cmd_def.get("sets")
    return _ReadBackCommand(
        params=_dict_or_empty(cmd_def.get("params")),
        set_vars=list(sets) if isinstance(sets, dict) else [],
    )


@dataclass
class _ReadBack:
    """One command's read-back query."""

    #: As the simulator answers it.
    entry: Any
    #: The only line its command reads back.
    alone: bool

    @property
    def line(self) -> str:
        return self.entry["send"] if isinstance(self.entry, dict) else self.entry

    @property
    def variable(self) -> str | None:
        return self.entry["query_for"] if isinstance(self.entry, dict) else None


def _driver_read_backs(scope: _ReadBackScope, model: DriverModel) -> Iterator[_ReadBack]:
    """Every command's read-back queries that can be enumerated ahead, in
    order: the model's read-back lines that are queries of their own."""
    for line in model.wire.queries:
        if line.origin == READ_BACK and _is_query_line(line.written, scope.commands):
            cmd_def = scope.commands[line.source]
            entry = _read_back_entry(line.written, _read_back_command(cmd_def), scope)
            if entry is not None:
                yield _ReadBack(entry, alone=len(_read_back_lines(cmd_def)) == 1)


def _variables_read_back(read_backs: list[_ReadBack]) -> dict[str, set[str]]:
    """The variables ``read_backs`` name for each line they send."""
    named: dict[str, set[str]] = {}
    for one in read_backs:
        if one.variable is not None:
            named.setdefault(one.line, set()).add(one.variable)
    return named


def _says_what_its_line_reads(one: _ReadBack, named: dict[str, set[str]]) -> bool:
    """A command's only read-back, naming the one variable any command names
    for that line."""
    return one.alone and named.get(one.line) == {one.variable}


def _still_unanswered(
    read_backs: list[_ReadBack], sent: tuple[SentLine, ...],
) -> Iterator[_ReadBack]:
    """``read_backs`` without the lines already ``sent``, unless the entry a
    sent line is answered from names no variable and the read-back says which
    one the line reads."""
    names_its_own = {line.text: _names_its_variable(_answered_from(line)) for line in sent}
    named = _variables_read_back(read_backs)
    for one in read_backs:
        if one.line not in names_its_own:
            yield one
        elif not names_its_own[one.line] and _says_what_its_line_reads(one, named):
            yield one


def read_back_queries(definition: dict[str, Any]) -> list[Any]:
    """Every command's ``read_back`` queries, in the shapes a poll entry
    takes: what a driver sends after a command, for the simulator to answer
    and its checks to cover.

    A query that reads what the command ``sets`` (exactly one variable)
    carries that variable as its ``query_for``, so the simulator answers it
    with the value the command has just set. One filled from the command's
    child_id parameter is answered for every child of that type
    (``each_child``), the parameter's placeholder written as ``{child_id}``;
    one filled from any other parameter of the command cannot be enumerated
    ahead and is left out. A query naming a command, and ``true``, are left
    out too: the simulator answers the command, and an OSC or HTTP command's
    own address or path, already.

    A query the poll, the start-up or a response rule's follow-ups already
    send is left out, compared by the line sent, as ``follow_up_queries``
    compares (after a child parameter's placeholder is written as
    ``{child_id}``). Like a follow-up, it is kept for a line already sent when
    it names the variable the line reads and no earlier entry does. When its
    command reads back several lines, or the commands that read it back set
    different variables, what the line reads is not known, and it is left
    out."""
    commands = definition.get("commands")
    if not isinstance(commands, dict):
        return []
    model = read_driver(definition)
    scope = _ReadBackScope(
        commands=commands,
        child_types=_dict_or_empty(definition.get("child_entity_types")),
        declared=_dict_or_empty(definition.get("state_variables")),
    )
    kept = _still_unanswered(
        list(_driver_read_backs(scope, model)), _sent_before_the_read_backs(definition, model)
    )
    return _first_of_each(one.entry for one in kept)


def every_query_entry(definition: dict[str, Any]) -> list[Any]:
    """Every entry the driver sends to read values, as authored: its poll,
    its start-up, the response rules' follow-up queries and the commands'
    read-back queries, in that order."""
    return (
        _poll_and_start_up(read_driver(definition))
        + follow_up_queries(definition)
        + read_back_queries(definition)
    )

