"""The secrets that belong to no device: the project's own, and this system's.

The secret registry masks them in every line, whichever device it is about.
The project's are handed to it each time the project is replaced
(``core/project_logins``), and this system's at the start and whenever the
cloud pairing changes (:func:`register_system_secrets`).
"""

from __future__ import annotations

import logging
from typing import Any

from openavc.utils.log_redaction import get_secret_registry, secret_values

# The project's own secrets, outside any device, as (section, field): the key
# the systems in a mesh prove themselves to each other with.
PROJECT_SECRET_FIELDS: tuple[tuple[str, str], ...] = (("isc", "auth_key"),)


def project_secret_values(project: Any) -> set[str]:
    """The values of :data:`PROJECT_SECRET_FIELDS` in ``project`` (a loaded
    project, or a project file read as JSON) that are set."""
    found = (
        _field(_field(project, section), field) for section, field in PROJECT_SECRET_FIELDS
    )
    return {value for value in found if isinstance(value, str) and value}


def _field(holder: Any, name: str) -> Any:
    """``holder``'s ``name``, whether it is a mapping or an object."""
    return holder.get(name) if isinstance(holder, dict) else getattr(holder, name, None)


# The sections of the system config that hold this system's own credentials:
# the Programmer's password and the API key (as typed when the environment
# supplies them, else as stored), and the cloud pairing's key.
SYSTEM_SECRET_SECTIONS: tuple[str, ...] = ("auth", "cloud")


def system_secret_values(system: dict[str, Any] | None, cloud_key: Any = "") -> set[str]:
    """This system's own secrets: a credential's value in
    :data:`SYSTEM_SECRET_SECTIONS` of the system config ``system`` (as
    ``SystemConfig.to_dict`` gives it), and the cloud pairing's key."""
    values: set[str] = set()
    for section in SYSTEM_SECRET_SECTIONS:
        values |= secret_values((system or {}).get(section))
    if isinstance(cloud_key, str) and cloud_key:
        values.add(cloud_key)
    return values


def register_system_secrets() -> None:
    """Hand the registry this system's own secrets
    (:func:`system_secret_values`), as they stand now: at the start, and
    whenever the cloud pairing changes. Never raises."""
    try:
        from openavc.cloud.config import held_pairing
        from openavc.system_config import get_system_config

        held = held_pairing()
        get_secret_registry().set_system_secrets(system_secret_values(
            get_system_config().to_dict(), held.system_key if held is not None else "",
        ))
    except Exception:  # never block a start or a pairing on the masking
        logging.getLogger(__name__).debug("Could not register this system's secrets", exc_info=True)
