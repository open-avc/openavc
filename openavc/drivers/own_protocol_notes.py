"""What a device's page says about a protocol of its own that its driver
does not take (``inline_merge.OwnProtocol.not_taken``): which of the
driver's commands and state values the device's own replace, which it
adds, and that the page has no editor for them.

The merge runs such a section as it runs one the driver takes, so a project
that holds one keeps working; these sentences are how the person sees that
it overrides the driver. The running driver keeps them
(``InlineMerge.own_protocol_notes``) and the device's details carry them
(``core/device_info``), for the device page and the AI alike, with the
sections themselves (``InlineMerge.own_protocol_sections``), which the
page's Remove takes out of the device's settings. A command or
a state value is named by its label in the driver's file when it replaces
one there, else by the device's own label, else its name.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from openavc.drivers.inline_merge import OwnProtocol

# The most names a sentence lists before it counts the rest.
_NAMES_SHOWN = 5

# What the device page calls each section a device can author.
_OWN = {
    "commands": "commands",
    "responses": "responses",
    "state_variables": "state values",
    "ir_codes": "IR codes",
}


def own_protocol_notes(file_definition: Mapping[str, Any], own: OwnProtocol) -> tuple[str, ...]:
    """The device page's sentences for each section ``own`` authors that its
    driver's ``file_definition`` does not take, then the one naming those
    sections as the ones the page can only remove; none when the driver
    takes all it authors."""
    if not own.not_taken:
        return ()
    held = own.own.by_section()
    file_commands = file_definition.get("commands") or {}
    file_vars = file_definition.get("state_variables") or {}
    notes = [
        _section_note(section, held[section], file_vars if section == "state_variables" else file_commands)
        for section in own.not_taken
    ]
    not_taken = _listed([_OWN[section] for section in own.not_taken])
    notes.append(f"Its driver does not take a device's own {not_taken}, so this page can only remove them.")
    return tuple(notes)


def _section_note(section: str, own: Any, in_file: Mapping[str, Any]) -> str:
    if section == "responses":
        return "This device also has responses of its own, read after its driver's."
    replaced = [_label(name, in_file.get(name)) for name in own if name in in_file]
    added = [_label(name, own[name]) for name in own if name not in in_file]
    parts = []
    if replaced:
        parts.append(f"replace its driver's {_listed(replaced)}")
    if added:
        parts.append(f"add {_listed(added)}")
    return f"This device's own {_OWN[section]} {', and '.join(parts)}."


def _label(name: str, declared: Any) -> str:
    label = declared.get("label") if isinstance(declared, Mapping) else None
    return label if isinstance(label, str) and label.strip() else name


def _listed(names: list[str]) -> str:
    """``names`` as a sentence lists them, past ``_NAMES_SHOWN`` counted."""
    shown, rest = names[:_NAMES_SHOWN], len(names) - _NAMES_SHOWN
    if rest > 0:
        return f"{', '.join(shown)} and {rest} more"
    if len(shown) == 1:
        return shown[0]
    return f"{', '.join(shown[:-1])} and {shown[-1]}"
