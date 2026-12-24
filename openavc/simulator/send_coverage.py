"""Whether the simulator answers each line a text driver sends, for the validator.

The auto-generated simulator (``yaml_auto``) answers a line from its
hand-written ``command_handlers`` entries (each ``receive:`` or ``match:``),
the inline protocol's and child queries' handlers, the handlers it builds
from each command's ``send:`` template (read backwards by the same
inversion, ``send_templates.send_regex``) and its query handlers, in the
order its ``_HANDLER_CHAIN`` gives. ``SimulatorAnswers`` is the validator's
simpler model of that, once: the hand-written entries in the order the
simulator offers them a line (``section_handlers.in_answering_order``), then a
built one. The checks differ only in which built handlers may answer:

* ``check_command_coverage``: a command's sample, by a hand-written handler
  or the one built from that command.
* ``check_poll_coverage``: a query, by a hand-written handler, a command
  whose framed ``send:`` is the query as written, or the handler built from
  any command.
* ``query_answering_handlers``: the hand-written handlers that answer a
  query the driver asks, which the response check holds to a stricter rule.

The lines themselves, and which queries each check reads, are
``driver_sends``. An OSC driver's addresses are ``osc_coverage``'s.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from openavc.drivers.child_ids import text_id_params
from openavc.drivers.command_form import command_form
from openavc.drivers.driver_model import runs_as_command
from openavc.drivers.send_framing import framed_send
from openavc.drivers.transport_choice import declared_transport
from openavc.simulator.driver_sends import (
    asked_queries,
    command_sample,
    effective_config,
    entry_text,
    polled_queries,
    query_line,
    with_config,
)
from openavc.simulator.section_handlers import (
    in_answering_order,
    is_osc_script,
    line_pattern,
    whole_line,
)
from openavc.simulator.send_templates import is_passthrough_send, send_regex
from openavc.simulator.validation_result import ValidationResult


def auto_handler_pattern(
    template: str, params: dict, child_types: Any = None
) -> re.Pattern | None:
    """The regex the auto-gen simulator builds for a command's send, a child
    id of a text-id type among ``child_types`` captured as one.

    Delegates to the shared inversion so this check stays byte-for-byte in
    step with the handler patterns yaml_auto actually builds.
    """
    try:
        return re.compile(
            f"^{send_regex(template, params, text_id_params(params, child_types))}$"
        )
    except re.error:
        return None


class SimulatorAnswers:
    """Who in the simulator answers a line, as the validator models it: its
    hand-written handlers in the order it offers them the line, then the ones
    it builds from the driver's commands, each send framed as the driver
    frames it with ``config`` filled in, as the simulator fills it, and its
    child ids read by the driver's child types."""

    def __init__(self, sim_handlers: list, driver_def: dict, config: dict):
        self._handlers = _compile_handler_patterns(sim_handlers)
        self._driver_def = driver_def
        self._commands = driver_def.get("commands", {})
        self._child_types = driver_def.get("child_entity_types")
        self._config = config

    def hand_written(self, line: str) -> dict | None:
        """The first hand-written handler whose pattern matches the line."""
        for pattern, handler in self._handlers:
            if pattern.match(line):
                return handler
        return None

    def built_for(self, send_template: str, params: dict, sample: str) -> bool:
        """Whether the handler built from this command answers its sample:
        its send with the config filled in (``driver_sends.with_config``),
        read backwards."""
        filled = with_config(send_template, self._config, params)
        auto_pattern = auto_handler_pattern(filled, params, self._child_types)
        return bool(auto_pattern and auto_pattern.match(sample))

    def built_from_any_command(self, query_text: Any, sample: str) -> bool:
        """Whether a handler built from any command answers a query: one whose
        framed ``send:`` is the query as written, or whose pattern matches it."""
        for cmd_def in self._commands.values():
            send = _framed_send(cmd_def, self._driver_def, self._config)
            if not send:
                continue
            if send == query_text and not cmd_def.get("params"):
                return True
            if self.built_for(send, cmd_def.get("params", {}), sample):
                return True
        return False


def _compile_handler_patterns(handlers: list) -> list[tuple[re.Pattern, dict]]:
    """The line handlers' patterns, compiled, in the order they answer. One
    the simulator skips is left out: ``handler_checks`` reports it."""
    patterns = []
    line_handlers = [h for h in handlers if isinstance(h, dict) and not is_osc_script(h)]
    for h in in_answering_order(line_handlers):
        pattern_str = line_pattern(h)
        if not pattern_str:
            continue
        try:
            patterns.append((re.compile(whole_line(pattern_str)), h))
        except re.error:
            pass
    return patterns


# ── Commands ──


def check_command_coverage(
    result: ValidationResult,
    commands: dict,
    sim_handlers: list,
    driver_def: dict,
) -> None:
    """Check every command has a matching handler in the simulator."""
    config = effective_config(driver_def)
    answers = SimulatorAnswers(sim_handlers, driver_def, config)

    for cmd_name, cmd_def in commands.items():
        send_template = _framed_send(cmd_def, driver_def, config)
        if not send_template:
            continue
        params = cmd_def.get("params", {})

        # A raw passthrough sends whatever the caller typed; there is no
        # command shape to simulate, and the simulator builds no handler.
        if is_passthrough_send(send_template, params):
            continue

        sample = command_sample(send_template, params, driver_def)
        if sample is None:
            result.warning(
                "command_coverage",
                f"Could not generate sample for command '{cmd_name}' "
                f"(send: {send_template!r})"
            )
            continue
        if answers.hand_written(sample) or answers.built_for(send_template, params, sample):
            continue
        result.error(
            "command_coverage",
            f"No simulator handler matches command '{cmd_name}' "
            f"(sample: {sample!r})"
        )


def _framed_send(cmd_def: dict, driver_def: dict, config: dict) -> Any:
    """A command's send as it goes on the wire: framed as the driver frames
    it (``send_framing.framed_send``), with the driver's defaults for the
    settings no device has given, since the simulator's auto handlers are
    built from the framed form and a hand-written handler that expects the
    frame would otherwise never match the sample. A command sent in another
    form (``command_form``) has no line.
    """
    return framed_send(driver_def, config, cmd_def) if command_form(cmd_def) == "raw" else ""


# ── Queries ──


def check_poll_coverage(
    result: ValidationResult,
    sim_handlers: list,
    driver_def: dict,
) -> None:
    """Check every polling query, then_query entry and read_back query
    (``driver_sends.polled_queries``) has a matching simulator handler."""
    commands = driver_def.get("commands", {})
    config = effective_config(driver_def)
    answers = SimulatorAnswers(sim_handlers, driver_def, config)
    transport = declared_transport(driver_def)

    for label, query in _each_query(polled_queries(driver_def)):
        query_text = _checked_query(query, commands)
        if query_text is None:
            continue
        # Substitute config variables in query text; each_child queries get a
        # sample child id (the runtime expands them per registered child).
        # Shared with the round-trip check, which has to normalize a query the
        # same way to tell a query's answer from a write's acknowledgement.
        sample = query_line(query_text, config, transport)
        # The simulator builds a handler for every command's send template,
        # so any query matching one of those patterns is answered too.
        if answers.hand_written(sample) or answers.built_from_any_command(query_text, sample):
            continue
        result.error(
            "poll_coverage",
            f"No simulator handler matches {label}: {sample!r}"
        )


def _each_query(query_sets: Iterator[tuple[str, Any]]) -> Iterator[tuple[str, Any]]:
    """Each entry of each set with its set's name, a set read only once the
    one before it has been checked."""
    for label, entries in query_sets:
        for query in entries:
            yield label, query


def _checked_query(query: Any, commands: dict) -> Any:
    """The line poll coverage checks for an entry, or None for one it passes
    over.

    A declared ``query_for`` pairing is covered by declaration: the
    auto-generated simulator builds a query handler that answers it with the
    named state variable's value. A query naming a declared command runs as
    that command on every transport, not just HTTP and UDP — which is the
    reason the guides tell an author to poll a framed command by name rather
    than retype its wire string: named that way it picks up command_prefix /
    command_suffix, and its reply is matched. Command coverage checks those,
    so checking the bare name here only ever false-fails.
    """
    if isinstance(query, dict):
        qf = query.get("query_for")
        if isinstance(qf, str) and qf:
            return None
    query_text = entry_text(query)
    if not query_text or runs_as_command(commands, query_text):
        return None
    return query_text


def query_answering_handlers(sim_handlers: list, driver_def: dict) -> set[int]:
    """Handlers (by identity) that answer a question the driver asks, one of
    ``driver_sends.asked_queries``. Hand-written handlers only: they are the
    ones the response check reads replies from."""
    config = effective_config(driver_def)
    answers = SimulatorAnswers(sim_handlers, driver_def, config)

    answering: set[int] = set()
    for entry in asked_queries(driver_def):
        line = _asked_line(entry, driver_def, config)
        handler = answers.hand_written(line) if line else None
        if handler is not None:
            answering.add(id(handler))
    return answering


def _asked_line(entry: Any, driver_def: dict, config: dict) -> str | None:
    """The line an asked entry puts on the wire, or None for none: an OSC
    bring-up message (an entry with an ``address``) is the OSC path's to
    check, and one naming a command sends that command's line."""
    if isinstance(entry, dict) and "address" in entry:
        return None
    text = entry_text(entry)
    commands = driver_def.get("commands")
    if runs_as_command(commands, text):
        return _named_command_line(commands[text], driver_def, config)
    return query_line(text, config, declared_transport(driver_def)) if text else None


def _named_command_line(cmd_def: Any, driver_def: dict, config: dict) -> str | None:
    """The line a query naming a command puts on the wire: that command's own
    sample, or None when it sends none."""
    if not isinstance(cmd_def, dict):
        return None
    send = _framed_send(cmd_def, driver_def, config)
    return command_sample(send, cmd_def.get("params") or {}, driver_def) if send else None
