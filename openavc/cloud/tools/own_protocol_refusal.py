"""The AI's device tools refuse a section of a device's own protocol (its
commands, responses, state_variables or ir_codes) that the edit brings to a
driver that does not take it (``inline_merge.sections_not_taken``).

What an edit brings is the edit's own: on ``add_device`` every section it
sends; on ``update_device`` a section it sends that differs from what the
device holds, or, when it moves the device to another driver, every section
the device keeps. A device that already holds one, saved before this rule or
brought in by an import, keeps it and runs as it did: an edit that leaves it
as it is (a new address, a rename, the same section sent back) is not
refused. A YAML driver's sections are read as its merge reads them; a
Python driver merges nothing of a device's own, so on one any section held
as written is refused; a driver this system does not have is not judged.

The refusal names the flag the driver does not set and both ways on: copy
the driver and change the copy (the model's own driver tools, or the Driver
Builder's copy button; a Python driver's commands are in its code), or,
for a device with no driver of its own, a Generic driver.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from openavc.cloud.tools import ToolEditError
from openavc.drivers.inline_merge import SECTION_FLAGS, merges_own_protocol, sections_not_taken, takes_section
from openavc.drivers.registry import get_driver_class

# The drivers a device with no driver of its own takes each flag's sections on.
_GENERIC = {
    "inline_protocol": "a Generic driver (generic_tcp, generic_serial or generic_http)",
    "ir_codes": "generic_ir",
}


def every_section(_section: str) -> bool:
    """What an added device, or one moved to another driver, brings: every
    section it holds."""
    return True


def refuse_own_protocol(
    driver_id: str, config: Mapping[str, Any], brought: Callable[[str], bool] = every_section,
    *, moved: bool = False,
) -> None:
    """Raise ToolEditError when ``config`` (a device's settings, saved on
    ``driver_id``) holds a section of its own protocol that driver does not
    take and the edit ``brought`` it; ``moved`` when the edit put the device
    on this driver, so the answer says how to leave the section behind."""
    driver_class = get_driver_class(driver_id)
    if driver_class is None:
        return
    merged = merges_own_protocol(driver_class)
    refused = [s for s in _not_taken(driver_class, merged, config) if brought(s)]
    if refused:
        raise ToolEditError({"error": _refusal(driver_id, refused, moved, merged), "refused_config": refused})


def _not_taken(driver_class: Any, merged: bool, config: Mapping[str, Any]) -> tuple[str, ...]:
    """The sections ``config`` holds that the driver does not take: as its
    merge reads them, or, for a Python driver, every one held as written."""
    if merged:
        return sections_not_taken(getattr(driver_class, "_definition", None) or {}, config)
    info = getattr(driver_class, "DRIVER_INFO", None) or {}
    return tuple(s for s in SECTION_FLAGS if config.get(s) and not takes_section(info, s))


def refuse_own_protocol_edit(existing: Any, driver_id: str, sent: Mapping[str, Any], config: Mapping[str, Any]) -> None:
    """``refuse_own_protocol`` for an ``update_device`` edit of the device
    ``existing`` that leaves it on ``driver_id`` with ``config``, ``sent``
    the config the edit sent: on its own driver, a section sent, not as
    null, that differs from what the device holds; on another, every one."""
    if driver_id != existing.driver:
        refuse_own_protocol(driver_id, config, moved=True)
        return
    held = existing.config
    refuse_own_protocol(
        driver_id, config, lambda s: sent.get(s) is not None and sent[s] != held.get(s),
    )


def _refusal(driver_id: str, refused: list[str], moved: bool, copied: bool) -> str:
    flags = list(dict.fromkeys(SECTION_FLAGS[s] for s in refused))
    lines = [
        f"Driver '{driver_id}' does not take a device's own "
        f"{_joined([s for s in refused if SECTION_FLAGS[s] == flag])} (it does not set {flag})."
        for flag in flags
    ]
    lines.append(
        "To add to what the driver does, copy it and change the copy: get_driver_definition "
        f"'{driver_id}', create_driver_definition with a new id and your change, then "
        "update_device with the copy as the device's driver. In the Programmer, the Driver "
        "Builder's copy button makes the same copy."
        if copied else "It is a Python driver: what it sends is in its code."
    )
    lines.extend(
        f"A device with no driver of its own takes {_joined([s for s in refused if SECTION_FLAGS[s] == flag])} "
        f"on {_GENERIC[flag]}."
        for flag in flags
    )
    if moved:
        lines.append(
            f"To keep the device on '{driver_id}' without them, send {_joined(refused)} as null in config."
        )
    return " ".join(lines)


def _joined(sections: list[str]) -> str:
    if len(sections) == 1:
        return sections[0]
    return f"{', '.join(sections[:-1])} and {sections[-1]}"
