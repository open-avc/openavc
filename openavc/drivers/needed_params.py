"""THE rule for which of a YAML command's parameters its own templates cannot
go without: a parameter a template names, with no ``default``, that nothing
outside the command fills.

A command's templates are filled from ``{**config, **platform values,
**params}`` by ``safe_substitute``, which leaves a placeholder that names
nothing as it is. So a parameter its send names, left out by the caller,
went to the device as the placeholder itself (``VOL {level}``, answered as a
success), or raised a bare ``ValueError`` from the OSC encoder. Nothing asked
the person for it, because a parameter counted as needed only when it
declared ``required: true``, and nothing made an author write that.

Such a parameter is needed whatever it declares: a placeholder sent as
written is never what the author meant, so ``required: false`` does not
make it optional. It is not needed when:

* it declares a ``default`` that is not null: the runtime gate fills it
  (``param_validation``'s ``_takes_default``, the same test);
* a config field or a value the platform supplies has its name
  (``declared_names.substitution_names``): that fills it when the caller
  leaves it out;
* no template of the command names it: it is the driver's own business.

The templates are every one the command carries: its send fields
(``send_shape.send_templates``: the line, an HTTP request's parts, an OSC
address and args) and those beside them (``send_shape.command_side_templates``:
its read-back queries and ``udp:`` block), the same set the checker judges
against the parameters (``substitution_checks``).

``params_as_sent`` is what a YAML driver's ``DRIVER_INFO`` carries for each
command (``yaml_driver_info.build_commands_meta``): the declared parameters,
each needed one marked ``required: true`` in a copy. So every reader of
``required`` asks the same answer without reading a template: the runtime
gate (``param_validation.missing_required_params``), the macro lint, the
page review and the Builder's Validate (``core/command_params``), the
audit's "sendable without asking" (``command_model``) and every form in the
Programmer. The file is never changed; ``needed_unmarked`` is the checker's
warning that asks its author to say so (``driver_warnings``).

A poll, start-up or follow-up line that runs a command by name passes it no
values, so a command with a required parameter is refused every time such a
line sends it; ``unsendable_query_lines`` names each one for the checker. A
read-back that names a command passes the caller's values on, so it is not
one of them, and an OSC start-up line is sent as an address, never a
command.

A Python driver writes its own ``DRIVER_INFO`` and fills no template, so
none of this applies to one.

Pure: the standard library and the contract modules it reads. Vendored with
the driver contract.
"""

from __future__ import annotations

from typing import Any

from openavc.drivers.declared_names import UNEVALUATED_KEY, substitution_names
from openavc.drivers.driver_model import (
    POLL,
    START_UP,
    THEN_QUERY,
    read_driver,
    runs_as_command,
    sent_text,
)
from openavc.drivers.send_shape import COMMAND, Send, command_side_templates, send_templates
from openavc.drivers.spec import placeholder_names
from openavc.drivers.transport_choice import declared_transport

# The query lines that run a command by name with no values of their own.
_PASSES_NO_VALUES = (POLL, START_UP, THEN_QUERY)


def needed_params(
    name: Any, cmd_def: dict[str, Any], commands: Any, outside: set[str],
) -> list[str]:
    """The parameters command ``name`` cannot go without, in declared order.
    ``commands`` is the definition's section, as written; ``outside`` the
    names filled from outside the command (``substitution_names``)."""
    params = cmd_def.get("params")
    if not isinstance(params, dict) or UNEVALUATED_KEY in params:
        return []
    named = _template_names(name, cmd_def, commands) - outside
    return [key for key, pdef in params.items() if key in named and _no_default(pdef)]


def params_as_sent(
    name: Any, cmd_def: dict[str, Any], commands: Any, outside: set[str],
) -> Any:
    """The command's ``params`` with each needed one marked ``required:
    true`` in a copy; the declared mapping itself when none needs marking,
    and ``{}`` when it declares none."""
    params = cmd_def.get("params", {})
    unmarked = [
        key for key in needed_params(name, cmd_def, commands, outside)
        if not _declared_required(params[key])
    ]
    if not unmarked:
        return params
    out = dict(params)
    for key in unmarked:
        out[key] = {**params[key], "required": True}
    return out


def needed_unmarked(driver_def: dict[str, Any]) -> list[tuple[Any, str]]:
    """(command, parameter) for each needed parameter whose declaration does
    not say ``required: true``, in the order the file lists them."""
    commands = _judged_commands(driver_def)
    outside = substitution_names(driver_def)
    return [
        (name, key)
        for name, cmd_def in commands.items()
        for key in needed_params(name, cmd_def, commands, outside)
        if not _declared_required(cmd_def["params"][key])
    ]


def unsendable_query_lines(driver_def: dict[str, Any]) -> list[tuple[str, str, list[str]]]:
    """(place, command, its required parameters) for each poll, start-up or
    follow-up line that runs a command with a required parameter, required
    as ``params_as_sent`` reads it, in the order the lines are listed."""
    commands = _judged_commands(driver_def)
    required = _required_by_command(commands, substitution_names(driver_def))
    if not required:
        return []  # no line can name one: the queries are not read
    osc = declared_transport(driver_def) == "osc"
    lines = (line for line in read_driver(driver_def).wire.queries if _passes_no_values(line, osc))
    return [
        (line.place, text, required[text])
        for line in lines
        if (text := sent_text(line)) in required and runs_as_command(commands, text)
    ]


def _judged_commands(driver_def: dict[str, Any]) -> dict[Any, dict[str, Any]]:
    """The definition's commands that are mappings; none for a computed
    block, whose contents are not known here."""
    commands = driver_def.get("commands")
    if not isinstance(commands, dict) or UNEVALUATED_KEY in commands:
        return {}
    return {name: cmd_def for name, cmd_def in commands.items() if isinstance(cmd_def, dict)}


def _passes_no_values(line: Any, osc: bool) -> bool:
    """Whether a query line that names a command runs it with no values: a
    poll's, a start-up's or a follow-up's, but not an OSC start-up line,
    which is sent as an address."""
    if osc and line.origin == START_UP:
        return False
    return line.origin in _PASSES_NO_VALUES


def _required_by_command(commands: dict[Any, dict[str, Any]], outside: set[str]) -> dict[Any, list[str]]:
    """Each command with a required parameter, required as ``params_as_sent``
    reads it, and those parameters."""
    found: dict[Any, list[str]] = {}
    for name, cmd_def in commands.items():
        keys = _required_keys(params_as_sent(name, cmd_def, commands, outside))
        if keys:
            found[name] = keys
    return found


def _required_keys(params: Any) -> list[str]:
    """The keys of a params mapping that say they are required."""
    if not isinstance(params, dict):
        return []
    return [key for key, pdef in params.items() if isinstance(pdef, dict) and _declared_required(pdef)]


def _template_names(name: Any, cmd_def: dict[str, Any], commands: Any) -> set[str]:
    """Every placeholder name the command's templates carry."""
    send = Send(COMMAND, f"commands.{name}", cmd_def, name)
    texts = [template.text for template in send_templates(send)]
    texts.extend(text for _, text in command_side_templates(send, commands))
    return {
        token for text in texts if isinstance(text, str)
        for token in placeholder_names(text)
    }


def _no_default(pdef: Any) -> bool:
    """A parameter declaration with no default the runtime gate would fill:
    none written, or null (``param_validation._takes_default``)."""
    return isinstance(pdef, dict) and pdef.get("default") is None


def _declared_required(pdef: dict[str, Any]) -> bool:
    """Whether a parameter already says it is required, read as the runtime
    gate reads it (``param_validation._required``)."""
    return bool(pdef.get("required"))
