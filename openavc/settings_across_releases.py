"""system.json fields whose saved form changed between releases.

FORMER_DEFAULTS: a value an earlier release held as a field's default, read as
today's default. Every save writes the whole persisted layer, defaults
included (system_config.SystemConfig.save), so a former default in a
system.json says nothing about anyone choosing it. The Pi's screen launcher
(installer/host-files/pi/panel-kiosk.sh) reads system.json itself and names
the same values; tests/test_panel_kiosk.py holds the two together.

UNWRITTEN_AT_DEFAULT: fields save() leaves out of system.json while they hold
their default, because an earlier release reads a missing field differently
from that default written down: 0.41.0's screen launcher opens its own panel
for a missing Target URL and no page at all for an empty one, and a rollback
keeps this release's system.json.
"""

from __future__ import annotations

import copy
from typing import Any

FORMER_DEFAULTS: dict[tuple[str, str], tuple[Any, ...]] = {
    ("kiosk", "target_url"): ("http://localhost:8080/panel",),
}

UNWRITTEN_AT_DEFAULT: tuple[tuple[str, str], ...] = (("kiosk", "target_url"),)


def read_former_defaults(data: dict[str, Any], defaults: dict[str, Any]) -> None:
    """Replace each FORMER_DEFAULTS value in ``data`` (the merged layers) with
    today's default from ``defaults``, in place."""
    for (section, key), former in FORMER_DEFAULTS.items():
        values = data.get(section)
        if isinstance(values, dict) and values.get(key) in former:
            values[key] = copy.deepcopy(defaults[section][key])


def written_form(file_data: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """The persisted layer as save() writes it: without each
    UNWRITTEN_AT_DEFAULT field while it holds its default."""
    written = dict(file_data)
    for section, key in UNWRITTEN_AT_DEFAULT:
        values = written.get(section)
        if isinstance(values, dict) and values.get(key, defaults[section][key]) == defaults[section][key]:
            written[section] = {k: v for k, v in values.items() if k != key}
    return written
