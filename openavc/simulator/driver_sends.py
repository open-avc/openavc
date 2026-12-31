"""What a YAML driver sends, as the simulator's dispatcher receives it, for the validator.

The config a device's templates are filled from is read once, for the
simulated device and the validator alike (``effective_config``, the
placeholder fill's reading in ``drivers/pattern_fill``, re-exported here): the
driver's defaults, the device's own settings over them, then the
``config_derived`` values, as the running driver holds its config. The
auto-generated simulator (``yaml_auto``) fills a command's send with it
(``with_config``, which leaves a placeholder a command's parameter is named
for to the parameter, as the driver's send does) and its response rules'
patterns and OSC addresses (``filled_rules``), and fills its query lines,
setting writes, pushes, rosters and line ending from it; the validator's
readers below fill from the driver's defaults alone.

The validator (``validate``) asks whether the auto-generated simulator
answers each line a driver puts on the wire, and whether the driver reads
what comes back. Both questions start from the same lines, built here: a
template filled with the config the runtime fills in (``effective_config``),
a command's parameters given sample values (``command_sample``), a query's
``{child_id}`` given a sample child, and the result read the way the
simulator reads a line before matching it (``_as_dispatched``: a typed escape
as the byte the driver sends, the line trimmed), so a check compares what the
simulator will actually see.

Three checks read a driver's queries: poll coverage (``polled_queries``), the
query-answer list the response check leans on (``asked_queries``) and the
framing probes (``probed_lines``), side by side below. All three read the
poll (``poll_queries``), the response rules' ``then_query`` and the commands'
``read_back``; they differ in the start-up's entries, which only the
query-answer list reads, and only one that declares ``query_for``. For a text
driver a new kind of query is a decision for each of the three, made here; an
OSC driver's checks each read their own source. Where
each entry sits is the driver model's reading (``drivers/driver_model``),
and the follow-ups and read-backs are those no earlier entry already sends
(``reread_queries``).

An OSC driver's addresses are read by ``osc_coverage``, which takes its
samples and config from here: a poll query's child as ``query_line`` samples
a text driver's, the first child (``SAMPLE_CHILD_ID``) through the runtime's
own child line fill (``child_sample``, over ``query_entry.fill_child_line``),
so ``{child_id:02d}`` is checked as the ``01`` the driver sends; a command
and its read-back with the command's parameters (``command_sample``, and
``parameter_sample`` for a read-back, a placeholder naming no parameter given 1).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from openavc.drivers.command_form import command_form
from openavc.drivers.driver_model import POLL, READ_BACK, START_UP, read_driver, runs_as_command
from openavc.drivers.param_wire import param_to_wire
from openavc.drivers.pattern_fill import effective_config as effective_config
from openavc.drivers.pattern_fill import fill_address, fill_pattern, safe_substitute
from openavc.drivers.query_entry import fill_child_line
from openavc.drivers.spec import placeholder_names
from openavc.drivers.send_framing import framed_send
from openavc.drivers.transport_choice import declared_transport
from openavc.simulator.http_request_line import sent_text_line
from openavc.simulator.reread_queries import follow_up_queries, read_back_queries
from openavc.simulator.send_templates import as_it_arrives


def with_config(template: Any, config: dict, params: Any = None) -> Any:
    """A command's template with the config fields it names filled in, as
    the driver fills them (``safe_substitute``), before its parameters.

    A placeholder that names one of the command's own ``params`` is left
    for the parameter: the driver fills ``{**config, **push params,
    **params}``, so a parameter named like a config field (``{port}``) puts
    its own value on the wire. A template that is not text is as written.
    """
    if not isinstance(template, str) or "{" not in template:
        return template
    taken = params if isinstance(params, dict) else {}
    return safe_substitute(
        template, {name: value for name, value in config.items() if name not in taken}
    )


def filled_rules(responses: Any, config: dict) -> Any:
    """The response rules as the driver compiles them: each rule's
    ``match:`` pattern with the config filled in as literal text
    (``fill_pattern``) and its OSC ``address:`` the same way
    (``fill_address``), as ``compiled_protocol``'s regex and OSC rules
    fill them, so the simulator answers with the text the driver's rule reads
    and at the address it listens on. Each filled rule is a copy; a rule that
    is not a mapping, and a section that is not a list, are as written."""
    if not isinstance(responses, list):
        return responses
    return [_filled_rule(rule, config) for rule in responses]


def _filled_rule(rule: Any, config: dict) -> Any:
    if not isinstance(rule, dict):
        return rule
    filled = {
        key: fill(rule[key], config)
        for key, fill in (("match", fill_pattern), ("address", fill_address))
        if isinstance(rule.get(key), str) and "{" in rule[key]
    }
    return {**rule, **filled} if filled else rule


def entry_text(entry: Any) -> Any:
    """A query entry's line: a mapping's ``send:``, else the entry as text."""
    return entry.get("send", "") if isinstance(entry, dict) else str(entry)


def _as_dispatched(text: str) -> str:
    """A line as the simulator's dispatcher matches it: its escapes read as
    the bytes the driver sends for them arrive
    (``send_templates.as_it_arrives``), then stripped, which takes the line
    ending with it, as the dispatch strips each incoming line."""
    return as_it_arrives(text).strip()


#: A line ending typed as an escape at the end of an HTTP text line: ``\\r``,
#: ``\\n``, or either in hex (``\\x0D``, ``\\x0a``, any case).
_TYPED_LINE_ENDINGS = ("\\r", "\\n", "\\x0a", "\\x0A", "\\x0d", "\\x0D")


def _http_text_line(text: str) -> str:
    """An HTTP text line without the line endings a file may type after it.
    The rest is as written: a body holds escapes of its own (JSON's).

    The end is walked back in place, so a line's length sets the time it takes."""
    text = text.strip()
    end = len(text)
    while text.endswith(_TYPED_LINE_ENDINGS, 0, end):
        end = text.rindex("\\", 0, end)
        while end and text[end - 1].isspace():
            end -= 1
    return text[:end]


#: The child a query's ``{child_id}`` is sampled with: the first.
SAMPLE_CHILD_ID = 1


def child_sample(text: str) -> str:
    """A query line with its ``{child_id}`` given the sample child as the
    runtime fills a child's line (``query_entry.fill_child_line``: through
    its format spec), every other placeholder left as it is."""
    return fill_child_line(text, SAMPLE_CHILD_ID)


def query_line(query_text: str, config: dict, transport: str) -> str:
    """A query string as it reaches the simulator's dispatcher.

    Config substituted, an each_child template given a sample child id, the
    line terminator stripped (the simulator frames by lines), and on HTTP the
    line the request the runtime sends for it arrives as
    (``http_request_line.sent_text_line``, which the generated simulator's
    query handlers are built from too) — without that last one every
    raw-path poll looks unanswered.
    """
    filled = child_sample(safe_substitute(query_text, config))
    if transport != "http":
        return _as_dispatched(filled)
    sample = _http_text_line(filled)
    # A line the client will not build is checked as written: nothing answers it.
    return sent_text_line(sample) or sample


def command_sample(template: str, params: dict, driver_def: dict) -> str | None:
    """A command's send (or OSC address) with sample values, or None when a
    config field it names has no value.

    The config goes in first (``with_config``: a field a parameter is named
    for is left for the parameter), then each parameter's sample value
    as the driver sends it (``_sample_on_the_wire``) through the shared
    substitution, which applies any ``{name:spec}`` format spec exactly the
    way the runtime send path does (numeric strings coerce before formatting).
    """
    sample = parameter_sample(template, params, driver_def)
    return None if _left_unfilled(template, sample) else sample


def parameter_sample(template: str, params: dict, driver_def: dict) -> str:
    """``command_sample``'s line before its last question: the config and
    each parameter's sample value filled in, a placeholder naming neither
    left as typed."""
    filled = with_config(template, effective_config(driver_def), params)
    test_values = {name: _sample_on_the_wire(param_def) for name, param_def in params.items()}
    return _as_dispatched(safe_substitute(filled, test_values))


def _sample_on_the_wire(param_def: dict) -> str:
    """A parameter's sample value as the driver sends it: through its
    ``map:`` or its ``scale`` / ``offset`` (``param_to_wire``).

    A boolean no map translates is "1", not "true": it is commonly written
    with a numeric format spec ({flag:02d}) so a fixed-width protocol gets its
    01/00 flag byte, and the word cannot be formatted that way — it would be
    left as a literal placeholder and reported as a command no handler
    matches."""
    wire = param_to_wire(_test_value(param_def), param_def)
    return "1" if wire is True and param_def.get("type") == "boolean" else str(wire)


def _test_value(param_def: dict) -> Any:
    """The value a parameter is sampled with, by its type, as a call would
    pass it."""
    param_type = param_def.get("type", "string")
    if param_type in ("integer", "child_id"):
        return param_def.get("default", param_def.get("min", 1))
    if param_type == "number":
        return param_def.get("default", param_def.get("min", 1.0))
    if param_type == "boolean":
        return True
    if param_type == "enum":
        return _first_choice(param_def)
    return param_def.get("default", "test")


def _first_choice(param_def: dict) -> Any:
    """An enum's first value. An entry is a plain value or a ``{value,
    label}`` pair; the label only names it in the picker."""
    first = (param_def.get("values") or ["test"])[0]
    return first.get("value", "") if isinstance(first, dict) else first


def _left_unfilled(template: str, sample: str) -> bool:
    """Whether a placeholder of the template is still one in the sample (a
    config field with no default). The protocol's own braces around a
    substituted value (``{{name}}`` sends ``{test}``) are not one."""
    left = set(placeholder_names(sample))
    return any(name in left for name in placeholder_names(template))


# ── The queries each check reads ──


def poll_queries(driver_def: dict) -> list:
    """The poll's entries, as the file wrote them; none when it has no poll."""
    return [line.written for line in read_driver(driver_def).wire.queries if line.origin == POLL]


def polled_queries(driver_def: dict) -> Iterator[tuple[str, Any]]:
    """The queries poll coverage checks, each set with the name its finding
    gives an entry: the poll, the response rules' ``then_query`` and the
    commands' ``read_back``. Each set is read as it is reached, so a
    malformed one raises after the sets before it were checked. The
    start-up's entries are not among them.
    """
    yield "polling query", poll_queries(driver_def)
    yield "then_query entry", follow_up_queries(driver_def)
    yield "read_back entry", read_back_queries(driver_def)


def asked_queries(driver_def: dict) -> list:
    """The queries whose answer a response rule must read: the poll, the
    response rules' ``then_query``, the commands' ``read_back`` (one naming a
    command among them) and an ``on_connect`` entry that declares
    ``query_for``.

    ``polling.queries`` is the set of strings a driver puts on the wire for
    no reason other than to learn what comes back, which is what makes an
    unreadable answer a defect; a ``then_query`` and a ``read_back`` are too.
    An ``on_connect`` entry counts only when it declares ``query_for`` — the
    rest of that block is a bring-up sequence mixing reads with arming
    writes, and a write's acknowledgement is not something a response rule
    should match.
    """
    commands = driver_def.get("commands")
    written = read_driver(driver_def).wire.queries
    entries = poll_queries(driver_def)
    entries += follow_up_queries(driver_def)
    entries += read_back_queries(driver_def)
    entries += [
        line.written
        for line in written
        if line.origin == READ_BACK and runs_as_command(commands, line.written)
    ]
    entries += [
        line.written
        for line in written
        if line.origin == START_UP and isinstance(line.written, dict) and line.entry.query_for
    ]
    return entries


def probed_lines(driver_def: dict) -> list[str]:
    """What the framing check sends a real simulator: the driver's liveness
    probe, each query of its poll, its response rules' ``then_query`` and its
    commands' ``read_back``, then a sample of each command. A query naming a
    command is that command's own sample, so it is not probed twice.

    Normalized the same way the poll checks do it, so an each_child template
    is probed with a sample child id rather than a literal {child_id} — which
    the simulator answers "does not exist", and an example nobody recognises
    is a finding an author reads past.
    """
    config = effective_config(driver_def)
    transport = declared_transport(driver_def)
    commands = driver_def.get("commands") or {}
    probes = _liveness_probe(driver_def.get("liveness"), config, transport)
    for _label, queries in polled_queries(driver_def):
        probes += _query_probes(queries, commands, config, transport)
    probes += _command_probes(commands, driver_def, config)
    return probes


def _liveness_probe(liveness: Any, config: dict, transport: Any) -> list[str]:
    if isinstance(liveness, dict) and isinstance(liveness.get("send"), str):
        return [query_line(liveness["send"], config, transport)]
    return []


def _query_probes(queries: list, commands: dict, config: dict, transport: Any) -> list[str]:
    texts = (entry_text(query) for query in queries)
    return [
        query_line(text, config, transport)
        for text in texts
        if isinstance(text, str) and text and not runs_as_command(commands, text)
    ]


def _command_probes(commands: dict, driver_def: dict, config: dict) -> list[str]:
    """A sample of each command sent as a line (``command_form``) whose
    ``send`` is text, framed as the driver frames it
    (``send_framing.framed_send``)."""
    probes: list[str] = []
    for cmd_def in commands.values():
        send_template = framed_send(driver_def, config, cmd_def) if command_form(cmd_def) == "raw" else None
        if not isinstance(send_template, str) or not send_template:
            continue
        sample = command_sample(send_template, cmd_def.get("params", {}), driver_def)
        if sample is not None:
            probes.append(sample)
    return probes
