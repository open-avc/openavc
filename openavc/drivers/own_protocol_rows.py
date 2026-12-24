"""A device's own protocol row by row: each command, reply rule, state
variable and IR code a device's config authors, read once
(``inline_protocol``'s readers), and THE verdict on which of them the device
cannot use.

Three readers ask it:

* **The device page's editors** edit the rows it returns
  (``POST /api/devices/{id}/own-protocol``; Commands & Responses its
  commands and replies, IR Codes its codes): a row's ``fields`` are what the
  form shows, ``kept`` every other key, which the editor writes back
  untouched, and ``written`` the row as the config holds it, which a row the
  editor cannot show (a reply in the engine's own form, a row the device
  cannot use) is saved as. So opening and saving a device loses nothing.
* **The device's page** lists the rows the device cannot use
  (``own_protocol_problems`` on the device's details, worked out by the
  running driver's merge, ``inline_merge.InlineMerge``).
* **The save doors** refuse a row the device cannot use that an edit adds
  (``core/own_protocol_edits``): the project save, the device's PATCH and the
  AI's tools. A project that already holds one, saved or imported, keeps it
  and runs as it did.

A row the device cannot use is one the readers cannot read (a reply with no
variable to set, a command that is neither text nor settings), a command
with nothing to send, one with a placeholder no name can carry (``VOL {1}``,
which is sent as typed: ``spec.misnamed_placeholders``), a polled command that needs a value a poll cannot
give, or one the driver checker refuses once the row is merged over its
driver (an invalid pattern, a capture its pattern does not have): the
checker judges the merged definition (``inline_merge.own_protocol``), and
each message it places on a row the device wrote is that row's. A state
variable a device writes needs no label: the checker asks one of a driver
file, not of a device's row, so the merged variables are judged with their
names as labels. An IR code the device cannot use is one with no code to
send; one whose repeat the rule does not take as written (``ir_code``) is
sent as the rule reads it, and listed and refused here all the same, as a
row that does not say what the device sends. The checker places nothing on
an IR code: the merge has already read it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from openavc.drivers.avcdriver_semantic import check_driver_definition
from openavc.drivers.command_form import command_form
from openavc.drivers.inline_protocol import (
    STATE_VARIABLE_UNREAD,
    own_section,
    read_command,
    read_ir_code,
    read_response,
    read_state_variable,
)
from openavc.drivers.spec import PLACEHOLDER_NAME_RULE, misnamed_placeholders, placeholder_names

#: The sections of a device's own protocol read row by row, in the order the
#: rows are listed.
ROW_SECTIONS = ("commands", "responses", "state_variables", "ir_codes")

# How a sentence names a row of each section keyed by name.
_ROW_WORDS = {"commands": "Command", "state_variables": "State variable", "ir_codes": "IR code"}

# The fields of a command a placeholder can sit in.
_TEMPLATED = ("send", "path", "body")


@dataclass(frozen=True)
class OwnRow:
    """One row of a device's own protocol as read: its ``section``, its
    ``key`` (a command's, variable's or IR code's name, a reply's place in
    the list from 0), the row as ``written``, its ``form`` (``command``, a
    reply's friendly mode, ``variable``, ``ir_code``; None for a row the
    editor keeps whole: a reply in the engine's own form, or a row the
    readers cannot read), the ``fields`` the
    editor edits and every other key it keeps, and ``problems``: each reason
    the device cannot use it, as a sentence naming the row."""

    section: str
    key: str | int
    written: Any
    form: str | None
    fields: dict[str, Any]
    kept: dict[str, Any]
    problems: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        """How a sentence names the row: a reply by its place counting from 1."""
        if self.section == "responses":
            return f"Response {int(self.key) + 1}"
        return f"{_ROW_WORDS[self.section]} '{self.key}'"

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key, "written": self.written, "form": self.form,
            "fields": self.fields, "kept": self.kept, "problems": list(self.problems),
        }


def read_rows(config: Mapping[str, Any]) -> tuple[OwnRow, ...]:
    """Every row of the protocol ``config`` authors (a device's settings as
    its driver is handed them), each with the readers' own problems."""
    return (
        *(_command_row(name, value, config) for name, value in own_section(config, "commands").items()),
        *(_reply_row(place, entry) for place, entry in enumerate(own_section(config, "responses"))),
        *(_variable_row(name, value) for name, value in own_section(config, "state_variables").items()),
        *(_ir_row(name, value) for name, value in own_section(config, "ir_codes").items()),
    )


def _command_row(name: Any, value: Any, config: Mapping[str, Any]) -> OwnRow:
    reading = read_command(value)
    row = OwnRow("commands", str(name), value, "command" if reading.command else None, reading.fields, reading.kept)
    problem = (
        reading.problem
        or _send_problem(reading.command)
        or _name_problem(reading.command)
        or _poll_problem(reading.command, config)
    )
    return _with(row, [f"{row.name} {problem}."] if problem else [])


def _send_problem(command: dict[str, Any] | None) -> str | None:
    """Why a command sends nothing: none of the fields that say what to send
    is filled in (a line's ``send``, an HTTP request's ``method``/``path``)."""
    if command is None or command_form(command) is not None:
        return None
    return "has nothing to send; fill in what it sends or remove it"


def _name_problem(command: dict[str, Any] | None) -> str | None:
    """Why a placeholder is never filled in: its name is one no placeholder
    can carry, so the device is sent the braces."""
    misnamed = misnamed_placeholders(_templates(command))
    if command is None or not misnamed:
        return None
    problem = (
        f"sends {' and '.join(misnamed)} as typed, so no value is filled in; "
        f"to name the value, {PLACEHOLDER_NAME_RULE}"
    )
    if misnamed_placeholders(str(command.get("send", ""))):
        problem += ". To send the braces themselves, type \\x7B for {"
    return problem


def _templates(command: dict[str, Any] | None) -> str:
    """The text of a command a placeholder can sit in, as one string."""
    return " ".join(str(command[f]) for f in _TEMPLATED if isinstance(command.get(f), str)) if command else ""


def _poll_problem(command: dict[str, Any] | None, config: Mapping[str, Any]) -> str | None:
    """Why a polled command cannot be polled: a ``{placeholder}`` no setting
    fills, which a poll has no value for."""
    if not command or not command.get("poll"):
        return None
    unfilled = list(dict.fromkeys(n for n in placeholder_names(_templates(command)) if n not in config))
    if not unfilled:
        return None
    values = " and ".join(f"{{{n}}}" for n in unfilled)
    return f"is polled, but a poll has no value for {values}; turn off Poll or send it from a macro"


def _reply_row(place: int, entry: Any) -> OwnRow:
    reading = read_response(entry)
    row = OwnRow("responses", place, entry, reading.mode, reading.fields, reading.kept)
    return _with(row, [f"{row.name} {reading.problem}."] if reading.problem else [])


def _variable_row(name: Any, value: Any) -> OwnRow:
    declared = read_state_variable(value)
    row = OwnRow("state_variables", str(name), value, "variable" if declared is not None else None, {}, {})
    return _with(row, [] if declared is not None else [f"{row.name} {STATE_VARIABLE_UNREAD}."])


def _ir_row(name: Any, value: Any) -> OwnRow:
    reading = read_ir_code(str(name), value)
    form = "ir_code" if isinstance(value, dict) else None
    row = OwnRow("ir_codes", str(name), value, form, reading.fields, reading.kept)
    return _with(row, [f"{row.name} {reading.problem}."] if reading.problem else [])


def _with(row: OwnRow, problems: list[str]) -> OwnRow:
    if not problems:
        return row
    return OwnRow(row.section, row.key, row.written, row.form, row.fields, row.kept, (*row.problems, *problems))


def judged_rows(
    rows: tuple[OwnRow, ...], file_definition: Mapping[str, Any], merged: Mapping[str, Any] | None,
) -> tuple[OwnRow, ...]:
    """``rows`` with what the driver checker says of each added: ``merged``
    is the device's protocol over ``file_definition`` (``own_protocol``'s
    definition, None when it authors none), whose messages placed on a row
    the device wrote become that row's. The rows the readers could not read
    are not in the merge, so the checker says nothing more of them."""
    if merged is None:
        return rows
    found = _placed_messages(rows, file_definition, merged)
    return tuple(_with(row, found.get((row.section, row.key), [])) for row in rows)


def _placed_messages(
    rows: tuple[OwnRow, ...], file_definition: Mapping[str, Any], merged: Mapping[str, Any],
) -> dict[tuple[str, Any], list[str]]:
    """The checker's load-door messages on ``merged`` (its variables given
    their names as labels), keyed by the row each is placed on."""
    checked = dict(merged)
    checked["state_variables"] = {
        name: _labelled(name, var) for name, var in (merged.get("state_variables") or {}).items()
    }
    verdict = check_driver_definition(checked)
    place = _Placer(rows, len(file_definition.get("responses") or []))
    found: dict[tuple[str, Any], list[str]] = {}
    for messages in (verdict.errors, verdict.notices):
        for message, tag in zip(messages, messages.tags):
            row = place(tag)
            if row is not None:
                found.setdefault((row.section, row.key), []).append(_sentence(row, message))
    return found


def _labelled(name: str, var: Any) -> Any:
    if isinstance(var, dict) and not var.get("label"):
        return {**var, "label": name}
    return var


class _Placer:
    """The row of ``rows`` a checker message's tag is placed on: a command
    or variable by its name, a reply by its place among the replies the
    merge read (after the file's), or None for a place of the driver's own."""

    _REPLY = re.compile(r"^responses\[(\d+)\]")

    def __init__(self, rows: tuple[OwnRow, ...], file_replies: int) -> None:
        readable = [row for row in rows if not row.problems]
        self._replies = [row for row in readable if row.section == "responses"]
        self._named = {
            section: sorted((row for row in readable if row.section == section), key=lambda r: -len(str(r.key)))
            for section in ("commands", "state_variables")
        }
        self._file_replies = file_replies

    def __call__(self, tag: str) -> OwnRow | None:
        reply = self._REPLY.match(tag)
        if reply:
            index = int(reply.group(1)) - self._file_replies
            return self._replies[index] if 0 <= index < len(self._replies) else None
        section, _, rest = tag.partition(".")
        return next((row for row in self._named.get(section, ()) if _within(rest, str(row.key))), None)


def _within(place: str, name: str) -> bool:
    """Whether ``place`` (a tag past its section) is the row ``name`` or a
    place inside it."""
    return place == name or place.startswith((f"{name}.", f"{name}["))


# How the checker opens a message about a reply: by its place among the
# merged replies, counted from 1 (``reply_rule.rule_name``), or as the path to
# it, counted from 0.
_REPLY_OPENING = re.compile(r"^(Response Rule \d+: |responses\[\d+\]\.?)")


def _sentence(row: OwnRow, message: str) -> str:
    """The checker's ``message`` about ``row``, opening with the row's name
    in place of the checker's own."""
    message = _REPLY_OPENING.sub("", message, count=1) if row.section == "responses" else _past_name(row, message)
    message = message.strip()
    return f"{row.name}: {message}{'' if message.endswith(('.', '!', '?')) else '.'}"


def _past_name(row: OwnRow, message: str) -> str:
    """``message`` past the checker's own naming of a command or variable."""
    word = "Command" if row.section == "commands" else "State variable"
    opening = next(
        (o for o in (f"{word} '{row.key}': ", f"{row.section}.{row.key}.") if message.startswith(o)), "",
    )
    return message[len(opening):]


def problems(rows: tuple[OwnRow, ...]) -> tuple[str, ...]:
    """Every reason ``rows`` names that the device cannot use one, in order."""
    return tuple(p for row in rows for p in row.problems)



def rows_by_section(rows: tuple[OwnRow, ...]) -> dict[str, Any]:
    """``rows`` as the device page's editor reads them: each section's rows
    in order (``OwnRow.as_json``), and every reason the device cannot use
    one (``problems``)."""
    answer: dict[str, Any] = {section: [] for section in ROW_SECTIONS}
    for row in rows:
        answer[row.section].append(row.as_json())
    answer["problems"] = list(problems(rows))
    return answer
