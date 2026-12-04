"""A device's own protocol over its YAML driver's file: the commands,
replies, state variables and IR codes the device authored in its project
config, merged into a per-instance definition and ``DRIVER_INFO``.

``own_protocol`` is THE merge: the running driver (``InlineMerge``, below)
and the generated simulator (``simulator/inline_device.py``) both ask it,
so a device's protocol is the same wherever it is read. The rules worth
knowing before changing anything here:

* **Config extends and overrides the file.** Commands merge by name, the
  device's winning over the file's and an IR code over a command of the
  same name; replies go after the file's, so a file driver's own rules
  still match first; poll lines the device flagged go after the file's
  queries.
* **A declared state variable keeps its declaration.** The variables are
  the file's, then one the device's own reply rules write that neither the
  file nor the device declares (a bare ``{type}``, so it is seeded before
  the first reply), then the device's explicit ones, which win by name. A
  reply rule never replaces a declaration, so a label, an enum's values and
  the type a reply is stored as survive the device adding a protocol of its
  own; a variable only the file's rules write is left as the file leaves it.
* **A device whose config holds none of the four shares the class
  definition**, untouched. A driver's shipped ``default_config.ir_codes``
  are layered into every device's config, so each device of such a driver
  gets its own. Otherwise the instance gets its own ``_definition`` and its own
  ``DRIVER_INFO`` shadow, because the class attribute is shared by every
  device of the driver: the device page, the macro command picker and the
  state seeding read the live instance, so a per-device protocol must never
  be written to the class. The state variables are seeded again so the
  device's own appear on the device card before the first reply.
* **The device's commands are framed once, here**, as ``send_framing``
  frames a command the device authored (``framed_commands``), and their
  names are kept (``OwnProtocol.authored``; the driver's
  ``_inline_command_names``, which ``send_framing`` reads) so a send does
  not frame them again. Their
  ``{placeholder}`` tokens become declared params so the Send Command card
  prompts for them; a token naming a config field is left to the config.
* **What a device's commands declare is worked out by one function**
  (``own_commands``), which the merge calls, and so ``declared_commands``
  for a project's device with no driver running, so the save and the send
  judge a command on the same declaration (``drivers/secret_params``).
* **The IR codes** are the driver's shipped ``default_config.ir_codes``
  overlaid with the device's own (already layered into the config); each
  becomes a command sent through the bound bridge (``side_sends``).
* **A driver takes a section only by its flag** (``SECTION_FLAGS``):
  ``inline_protocol: true`` for the commands, replies and state variables,
  ``ir_codes: true`` for the IR codes, the flags the device page reads to
  show its editors. A section the driver does not take is merged all the
  same, so a project that holds one runs as it did, and named
  (``OwnProtocol.not_taken``): the device page says what it replaces and
  adds (``own_protocol_notes``) and the AI's device tools refuse one an
  edit brings (``cloud/tools/own_protocol_refusal``).

``InlineMerge`` is a mixin ``ConfigurableDriver`` inherits, so every name
stays on the driver object; ``__init__`` calls ``_merge_config_protocol``
once, after the send framing is set up and before the derived config and
the reply rules' compile.
The parsers are ``inline_protocol``'s, shared with the simulator.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

from openavc.drivers.command_form import command_form
from openavc.drivers.inline_protocol import (
    declare_command_params,
    derive_state_vars_from_responses,
    normalize_config_commands,
    normalize_config_responses,
    normalize_config_state_vars,
    normalize_ir_codes,
)
from openavc.drivers.own_protocol_notes import own_protocol_notes
from openavc.drivers.own_protocol_rows import OwnRow, judged_rows, problems, read_rows
from openavc.drivers.send_framing import framed_commands
from openavc.drivers.yaml_driver_info import build_commands_meta


# The flag a driver sets to take each section of a device's own protocol:
# the commands, replies and state variables the Commands & Responses editor
# writes (the Generic drivers), and the codes the IR Codes editor writes
# (the IR driver). A flag is set only by a true value, as the device page
# reads it to show the editor.
SECTION_FLAGS: dict[str, str] = {
    "commands": "inline_protocol",
    "responses": "inline_protocol",
    "state_variables": "inline_protocol",
    "ir_codes": "ir_codes",
}


def takes_section(definition: Mapping[str, Any], section: str) -> bool:
    """Whether a device of the driver ``definition`` describes may author
    ``section`` of its own protocol (``SECTION_FLAGS``)."""
    return definition.get(SECTION_FLAGS[section]) is True


def own_commands(
    definition: Mapping[str, Any], config: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The commands a device's ``config`` authors over its driver: its own
    commands, framed once (``send_framing.framed_commands``) and given a
    param for each ``{placeholder}`` that names no config field, and its IR
    codes. Both empty for a device that authors none."""
    commands = framed_commands(
        definition, config, normalize_config_commands(config.get("commands")),
    )
    # config_keys are excluded: a {host} token resolves from config, not
    # a prompt.
    declare_command_params(commands, set(config.keys()))
    return commands, normalize_ir_codes(config.get("ir_codes"))


class Authored(NamedTuple):
    """Each section of its own protocol a device's config authors, read as
    the merge reads it: an empty one authors nothing. Keyed as
    ``SECTION_FLAGS`` is (``by_section``)."""

    commands: dict[str, Any]
    responses: list[dict[str, Any]]
    state_variables: dict[str, Any]
    ir_codes: dict[str, Any]

    def by_section(self) -> dict[str, Any]:
        return self._asdict()


def authored(definition: Mapping[str, Any], config: Mapping[str, Any]) -> Authored:
    """What ``config`` authors of each section over the driver's
    ``definition``: its commands framed and its IR codes as commands
    (``own_commands``), its replies and its state variables."""
    commands, ir_commands = own_commands(definition, config)
    return Authored(
        commands,
        normalize_config_responses(config.get("responses")),
        normalize_config_state_vars(config.get("state_variables")),
        ir_commands,
    )


def sections_not_taken(definition: Mapping[str, Any], config: Mapping[str, Any]) -> tuple[str, ...]:
    """The sections of its own protocol ``config`` authors that the driver
    ``definition`` describes does not take, in ``SECTION_FLAGS``' order. The
    sections are read (``authored``) only when one is held that the driver
    does not take, so what a Generic device sends is never parsed here."""
    if not any(config.get(s) and not takes_section(definition, s) for s in SECTION_FLAGS):
        return ()
    return _not_taken(definition, authored(definition, config))


def _not_taken(definition: Mapping[str, Any], own: Authored) -> tuple[str, ...]:
    held = own.by_section()
    return tuple(s for s in SECTION_FLAGS if held[s] and not takes_section(definition, s))


class OwnProtocol(NamedTuple):
    """A device's own protocol merged over its driver's file: the merged
    ``definition`` (a new mapping, the file's left as it was), the names of
    the commands the device authored (``authored``), already framed, so a
    send does not frame them again, whether all it authors is IR codes
    (``ir_only``), which go out through its bridge, never its own link, what
    it authors of each section (``own``) and the sections its driver does
    not take (``not_taken``), merged all the same."""

    definition: dict[str, Any]
    authored: frozenset[str]
    ir_only: bool
    own: Authored
    not_taken: tuple[str, ...]


def own_protocol(definition: Mapping[str, Any], config: Mapping[str, Any]) -> OwnProtocol | None:
    """THE merge of the protocol a device's ``config`` authors over its
    driver's ``definition`` (the module's rules), or None when it authors
    none of the four. ``config`` is the device's settings as its driver is
    handed them: the driver's ``default_config`` under the device's own. A
    section the driver does not take is merged as one it does, so a project
    that holds one runs as it did; ``not_taken`` names it."""
    own = authored(definition, config)
    commands, responses, state_vars, ir_commands = own
    if not any(own):
        return None
    merged = dict(definition)
    merged["commands"] = {**(definition.get("commands") or {}), **commands, **ir_commands}
    merged["responses"] = list(definition.get("responses") or []) + responses
    _add_poll_queries(merged, _inline_poll_queries(commands))
    merged["state_variables"] = _layered_state_variables(
        definition.get("state_variables") or {}, responses, state_vars,
    )
    ir_only = not any((commands, responses, state_vars))
    return OwnProtocol(merged, frozenset(commands), ir_only, own, _not_taken(definition, own))


def own_rows(definition: Mapping[str, Any], config: Mapping[str, Any]) -> tuple[OwnRow, ...]:
    """Each row of the protocol a device's ``config`` authors over its
    driver's ``definition``, with every reason the device cannot use it
    (``own_protocol_rows``): the rows the device page's editor edits and the
    save doors judge."""
    own = own_protocol(definition, config)
    return judged_rows(read_rows(config), definition, None if own is None else own.definition)


def _add_poll_queries(merged: dict[str, Any], poll_queries: list[str]) -> None:
    """The device's poll lines after the file's queries, in ``merged`` (a
    copy of the file's definition); its polling left as it was for none."""
    if not poll_queries:
        return
    file_polling = merged.get("polling") or {}
    merged["polling"] = {
        **file_polling,
        "queries": list(file_polling.get("queries", [])) + poll_queries,
    }


def _layered_state_variables(
    file_vars: Mapping[str, Any], responses: list[dict[str, Any]], own_vars: dict[str, Any],
) -> dict[str, Any]:
    """The file's variables, then each one the device's own reply rules
    (``responses``) write that neither declares, then the device's own,
    which win by name: a reply rule never replaces a declaration."""
    derived = derive_state_vars_from_responses(responses)
    undeclared = {
        name: var for name, var in derived.items()
        if name not in file_vars and name not in own_vars
    }
    return {**file_vars, **undeclared, **own_vars}


def declared_commands(driver_class: Any, config: dict[str, Any]) -> dict[str, Any]:
    """The ``commands`` of ``DRIVER_INFO`` a device of ``driver_class`` with
    ``config`` declares, worked out with no driver running: the class's, with
    a YAML driver's device commands and IR codes merged over them by name, as
    ``own_protocol`` merges them into the running driver. ``config``
    is the device's settings as its driver is handed them (the driver's
    defaults, the device's config, its connection row), since a placeholder
    naming any of them is not a param. A Python driver's are its class's: it
    builds any others itself once it runs."""
    info = getattr(driver_class, "DRIVER_INFO", None) or {}
    merged = _own_over_file(driver_class, config) if merges_own_protocol(driver_class) else None
    return merged if merged is not None else (info.get("commands") or {})


def merges_own_protocol(driver_class: Any) -> bool:
    """Whether a device of ``driver_class`` merges a protocol of its own in:
    a YAML driver's does."""
    return isinstance(driver_class, type) and issubclass(driver_class, InlineMerge)


def _own_over_file(driver_class: Any, config: dict[str, Any]) -> dict[str, Any] | None:
    """The file's commands with the device's own over them, as the running
    driver's ``DRIVER_INFO`` holds them; None when the device authors none."""
    own = own_protocol(getattr(driver_class, "_definition", None) or {}, config)
    return None if own is None else build_commands_meta(own.definition["commands"])


def _inline_poll_queries(commands: dict[str, Any]) -> list[str]:
    """The poll lines a device's own commands add: those the editor flagged
    "poll" are sent on the device's poll_interval to keep status values live
    (most AV gear doesn't push). A command sent as a line (``command_form``)
    is polled as its send string (line ending included); one in another form
    is polled by its name, which poll() looks up and runs; one with nothing
    to send (its Send left blank) adds no line."""
    polled = ((name, cmd, command_form(cmd)) for name, cmd in commands.items() if cmd.get("poll"))
    return [
        cmd["send"] if form == "raw" and isinstance(cmd["send"], str) else name
        for name, cmd, form in polled
        if form is not None
    ]


class InlineMerge:
    """The inline-protocol merge, for ``ConfigurableDriver``."""

    # Supplied by BaseDriver / ConfigurableDriver and its other mixins;
    # declared here for the methods.
    config: dict[str, Any]
    DRIVER_INFO: dict[str, Any]
    _definition: dict[str, Any]
    _init_state_variables: Callable[[], None]
    # What the device page says about a section of its own protocol the
    # driver does not take (own_protocol_notes), and those sections, which
    # its Remove takes out of the device's settings; none for most devices.
    own_protocol_notes: tuple[str, ...] = ()
    own_protocol_sections: tuple[str, ...] = ()
    # Each row of its own protocol the device cannot use, as a sentence
    # naming it (own_protocol_rows); none for most devices.
    own_protocol_problems: tuple[str, ...] = ()

    def _merge_config_protocol(self) -> None:
        """Merge the device-authored ``commands`` / ``responses`` /
        ``state_variables`` / ``ir_codes`` over the file definition
        (``own_protocol``), into a per-instance ``_definition`` and
        ``DRIVER_INFO``; a no-op when the device authors none of them."""
        own = own_protocol(self._definition, self.config)
        # File commands (not in this set) are the ones send_command frames.
        self._inline_command_names: set[str] = set(own.authored) if own else set()
        # The rows the device cannot use, for its page; a device whose every
        # row is one authors nothing the merge reads, and still lists them.
        self.own_protocol_problems = problems(
            judged_rows(read_rows(self.config), self._definition, None if own is None else own.definition)
        )
        if own is None:
            return

        self.own_protocol_notes = own_protocol_notes(self._definition, own)
        self.own_protocol_sections = own.not_taken
        self._definition = own.definition
        info = dict(self.DRIVER_INFO)
        info["commands"] = build_commands_meta(self._definition["commands"])
        info["state_variables"] = self._definition["state_variables"]
        self.DRIVER_INFO = info

        # super().__init__() already seeded the file vars; seeding again
        # before the first poll is harmless (same defaults).
        self._init_state_variables()
