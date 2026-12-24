"""The placeholders the checker leaves unjudged, said as advice.

A command that declares no ``params`` makes no claim about its placeholders,
so the checker does not judge them: a macro or a script may pass ``{input}``
when it calls the command (``substitution_checks``, which judges a command
only once it declares parameters, ``_commands_with_params``). A placeholder
there that names nothing the platform fills still goes to the device as
written unless the caller happens to pass it, so the Driver Builder says so,
as a warning that never blocks a save. ``POST /api/driver-definitions/validate``
serves it beside the checker's issues.

Nothing here is decided again. Which commands the checker judges is its own
rule; the names a template may fill from are the platform's
(``declared_names.substitution_names``: the driver's config fields and the
tokens the platform fills itself); the templates are the ones each send
carries (``send_shape.send_templates``) and those a command carries beside
them, its read-back and its ``udp:`` block (``send_shape.command_side_templates``),
as the checker reads them once a command declares parameters. One warning
per command and name, at the first template that names it.

Pure: the standard library and the contract modules it reads.
"""

from __future__ import annotations

from typing import Any, Iterator

from openavc.drivers.declared_names import UNEVALUATED_KEY, DeclaredSections, substitution_names
from openavc.drivers.send_shape import COMMAND, command_side_templates, sends, send_templates
from openavc.drivers.spec import placeholder_names
from openavc.drivers.substitution_checks import _commands_with_params


def unjudged_placeholder_issues(driver_def: dict[str, Any]) -> list[dict[str, str]]:
    """``{severity, message, path}`` for each placeholder in a command the
    checker leaves unjudged that names nothing the platform fills."""
    commands = DeclaredSections(driver_def).commands
    if UNEVALUATED_KEY in commands:
        return []  # a computed block: what it holds is not known here
    names = substitution_names(driver_def)
    judged = {name for name, _ in _commands_with_params(commands)}
    issues: list[dict[str, str]] = []
    for send in sends(driver_def):
        if send.origin == COMMAND and send.name not in judged:
            issues.extend(_command_issues(send, names, commands))
    return issues


def _command_issues(send: Any, names: set[str], commands: dict[Any, Any]) -> list[dict[str, str]]:
    """One warning per name the command's templates leave unfilled, at the
    first template that names it."""
    first: dict[str, str] = {}
    for place, token in _unfilled(send, names, commands):
        first.setdefault(token, place)
    return [
        {
            "severity": "warning",
            "message": f'Command "{send.name}" references {{{token}}} but no parameter '
                       "or config field of that name is declared.",
            "path": place,
        }
        for token, place in first.items()
    ]


def _unfilled(send: Any, names: set[str], commands: dict[Any, Any]) -> Iterator[tuple[str, str]]:
    """(the template's place, the name) for each placeholder of the send's
    templates, then those beside them, that names nothing in ``names``, in
    order."""
    templates = [(t.place, t.text) for t in send_templates(send)]
    templates.extend(command_side_templates(send, commands))
    for place, text in templates:
        if isinstance(text, str):
            yield from (
                (place, token)
                for token in placeholder_names(text)
                if token not in names
            )
