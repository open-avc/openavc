"""THE edit rule for a device's own protocol: a row an edit adds to a
device's own commands, replies, state variables or IR codes that the device
cannot use (``drivers/own_protocol_rows``) is refused, naming the device and
the row; and the rows of one device, as the device page's editors read
them.

The take-in (``core/project_changes._take_in``) asks it of every edit
(``refuse_rows_an_edit_makes``, raising ``OwnProtocolRowError``), so the
Programmer's save, the device's PATCH and every AI tool are refused alike.
A row is the edit's when the running project's device of that id does not
hold it as written: a command or variable under the same name, a reply
anywhere in its list. So a project that already holds a row its device
cannot use, saved by an earlier release or brought in by an import (a load,
which never refuses), takes every other edit: the device runs as it did,
and the device page lists the row.

Only a device on a driver that merges a protocol of its own in (a YAML
driver, ``inline_merge.merges_own_protocol``) is judged here: a Python
driver's device sends none of these rows, which the AI's device tools refuse
by section (``cloud/tools/own_protocol_refusal``), and a driver this system
does not have cannot say what its device can use.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from openavc.core.required_config import merged_device_config
from openavc.drivers.inline_merge import merges_own_protocol, own_rows
from openavc.drivers.inline_protocol import own_section
from openavc.drivers.own_protocol_rows import ROW_SECTIONS, OwnRow, problems, read_rows
from openavc.drivers.registry import get_driver_class


class OwnProtocolRowError(ValueError):
    """An edit that adds to a device's own protocol a row the device cannot
    use, in a sentence naming the device and each row."""


def device_rows(
    driver_id: str, device_config: Mapping[str, Any], connection: Mapping[str, Any] | None = None,
) -> tuple[OwnRow, ...]:
    """The rows of the protocol ``device_config`` authors on ``driver_id``,
    each with every reason the device cannot use it; read but not judged on
    a driver that merges none in or that this system does not have. Judged
    as the running driver reads them, over the codes its driver ships, but
    only the device's own: a code the driver ships is never the device's
    to edit or the edit's."""
    own = dict(device_config or {})
    settings = merged_device_config(driver_id, own, dict(connection or {}))
    driver_class = get_driver_class(driver_id)
    if driver_class is None or not merges_own_protocol(driver_class):
        return _authored_by(read_rows(settings), own)
    return _authored_by(own_rows(getattr(driver_class, "_definition", None) or {}, settings), own)


def _authored_by(rows: tuple[OwnRow, ...], device_config: Mapping[str, Any]) -> tuple[OwnRow, ...]:
    """``rows`` less those the device's own ``device_config`` does not
    author: a row of a section it does not hold, or an IR code only its
    driver ships."""
    return tuple(row for row in rows if _authors(device_config, row))


def _authors(device_config: Mapping[str, Any], row: OwnRow) -> bool:
    held = own_section(device_config, row.section)
    return bool(held) and (row.section == "responses" or row.key in held)


def rows_an_edit_makes(running: Any, proposed: Any) -> list[tuple[Any, list[OwnRow]]]:
    """Each device of ``proposed`` with the rows it cannot use that the edit
    from ``running`` added (``running`` None when nothing runs); a device the
    edit left as it was is not read."""
    before = {d.id: d for d in _devices(running)}
    made = []
    for device in _devices(proposed):
        added = _added_rows(device, before.get(device.id), proposed)
        if added:
            made.append((device, added))
    return made


def _added_rows(device: Any, held: Any, proposed: Any) -> list[OwnRow]:
    """The rows ``device`` cannot use that ``held`` (the running device of
    its id, or None) does not hold; none for a device left as it was or one
    not on a YAML driver."""
    if not _authors_rows(device.config) or _unchanged(held, device) or not _judged(device.driver):
        return []
    bad = [row for row in device_rows(device.driver, device.config, _connection(proposed, device.id)) if row.problems]
    return _not_held(bad, held.config if held is not None else {})


def _judged(driver_id: str) -> bool:
    driver_class = get_driver_class(driver_id)
    return driver_class is not None and merges_own_protocol(driver_class)


def refuse_rows_an_edit_makes(running: Any, proposed: Any) -> None:
    """Raise ``OwnProtocolRowError`` when the edit from ``running`` to
    ``proposed`` adds a row a device cannot use (``rows_an_edit_makes``)."""
    made = rows_an_edit_makes(running, proposed)
    if made:
        raise OwnProtocolRowError(" ".join(_refusal(device, rows) for device, rows in made))


def _refusal(device: Any, rows: list[OwnRow]) -> str:
    one = len(rows) == 1
    reasons = " ".join(problems(tuple(rows)))
    return (
        f"Device '{device.name or device.id}' cannot use {'this row' if one else 'these rows'} of its own "
        f"protocol: {reasons} Correct or remove {'it' if one else 'them'}, then save again."
    )


def _devices(project: Any) -> list[Any]:
    return list(getattr(project, "devices", None) or []) if project is not None else []


def _connection(project: Any, device_id: str) -> dict[str, Any]:
    return dict((getattr(project, "connections", None) or {}).get(device_id) or {})


def _authors_rows(config: Mapping[str, Any] | None) -> bool:
    return bool(config) and any(config.get(section) for section in ROW_SECTIONS)


def _unchanged(held: Any, device: Any) -> bool:
    return held is not None and held.driver == device.driver and held.config == device.config


def _not_held(rows: Iterable[OwnRow], held_config: Mapping[str, Any]) -> list[OwnRow]:
    """``rows`` less those ``held_config`` holds as written: a command or
    variable under the same name, a reply anywhere in its list (each held
    reply matched once)."""
    held = Counter(_identity(row) for row in read_rows(held_config))
    added = []
    for row in rows:
        identity = _identity(row)
        if held[identity] > 0:
            held[identity] -= 1
        else:
            added.append(row)
    return added


def _identity(row: OwnRow) -> tuple[str, Any, str]:
    written = json.dumps(row.written, sort_keys=True, default=str)
    return (row.section, None if row.section == "responses" else row.key, written)
