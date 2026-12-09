"""THE checks that hand a name from outside back once it may name a file or folder.

A door that only refuses a bad name (raises) then goes on using the name it
was given, and code scanning cannot see that it was checked: every path built
from it is flagged as built from request data, and flagged again each time
the code around it moves. Each check here hands back the name its rule holds
(or None), so the door builds its path from what was checked, and the model
pack in ``.github/codeql/extensions/openavc-path-guards/`` names each one's
answer, with ``utils/paths.sanitize_id``'s, as checked.

A call is matched to that model through its import, so these are always
imported by their full name (``from openavc.core.checked_names import ...``)
and never called inside this module (``tests/test_path_guards.py`` holds
both).
"""

from __future__ import annotations

from typing import Any

from openavc.core.plugin_declarations import is_plugin_id
from openavc.drivers.driver_file_name import is_driver_file_stem


def checked_driver_file_stem(text: Any) -> str | None:
    """``text`` when it may name a driver file before its extension
    (``driver_file_name.is_driver_file_stem``), else None."""
    return text if is_driver_file_stem(text) else None


def checked_plugin_id(text: Any) -> str | None:
    """``text`` when it is a plugin id, one folder name under
    ``plugin_repo/`` (``plugin_declarations.is_plugin_id``), else None."""
    return text if is_plugin_id(text) else None


def checked_file_name(text: Any) -> str | None:
    """``text`` when it is one plain file name (no separator of either
    platform, no colon, no NUL, not empty, ``.`` or ``..``), else None.

    A caller holds the name to its own pattern first, beside the pattern: one
    pattern handed in here for every caller would leave code scanning unable
    to tell which pattern meets which name, and it flags them all."""
    if not isinstance(text, str) or text in ("", ".", ".."):
        return None
    return None if any(c in text for c in "/\\:\x00") else text
