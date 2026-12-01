"""The settings route's guard for the plugins that are part of the system.

The list (core/system_plugins.py) is written by whoever installs the system
and by nothing else, so ``PATCH /api/system/config`` runs ``refuse_list_change``
before it writes anything: a body that would change the list is refused, and
one that sends it back as it was read changes nothing.
"""

from __future__ import annotations

from fastapi import HTTPException, Request

from openavc.core import system_plugins


async def refuse_list_change(request: Request) -> None:
    """Refuse (409) a settings change that would alter the list. A body the
    route cannot read is the route's to answer."""
    from openavc.system_config import get_system_config

    try:
        body = await request.json()
    except ValueError:
        return
    section = body.get(system_plugins.SECTION) if isinstance(body, dict) else None
    if not isinstance(section, dict) or system_plugins.KEY not in section:
        return
    kept = get_system_config().get(system_plugins.SECTION, system_plugins.KEY)
    if section[system_plugins.KEY] != kept:
        raise HTTPException(status_code=409, detail=system_plugins.LIST_IS_THE_INSTALLERS)
