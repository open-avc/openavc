"""The Dashboard's notice of a settings file that could not be read at startup
(core/settings_notice.py)."""

from typing import Any

from fastapi import APIRouter

from openavc.api._engine import _get_engine
from openavc.api.host_policy import ProgrammerRoute

router = APIRouter(route_class=ProgrammerRoute)


@router.post("/system/settings-recovery/dismiss")
async def dismiss_settings_notice() -> dict[str, Any]:
    """Clear the notice of a system.json that could not be read at startup
    and was put right from the last save. One that still cannot be read keeps
    its notice."""
    from openavc.core import settings_notice
    from openavc.system_config import get_system_config

    cleared = settings_notice.dismiss(_get_engine().state, get_system_config())
    return {"status": "dismissed", "cleared": cleared}
