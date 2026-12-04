"""Variable and state REST API endpoints."""

from typing import Any

from openavc.api.host_policy import ProgrammerRoute
from fastapi import APIRouter

from openavc.api._engine import _get_engine
from openavc.api.errors import api_error as _api_error
from openavc.api.models import StateSetRequest
from openavc.core.state_store import check_state_write
from openavc.ui.overrides import override_write_note

router = APIRouter(route_class=ProgrammerRoute)


@router.get("/state")
async def get_state() -> dict[str, Any]:
    """Full state snapshot."""
    return {"state": _get_engine().state.snapshot()}


@router.get("/state/history")
async def get_state_history(count: int = 50, prefix: str | None = None) -> dict[str, Any]:
    """Recent state change history, narrowed to keys starting with ``prefix``."""
    engine = _get_engine()
    return {"history": engine.state.get_history(min(count, 10000), prefix=prefix)}


@router.get("/state/{key:path}")
async def get_state_value(key: str) -> dict[str, Any]:
    """Single state value."""
    engine = _get_engine()
    value = engine.state.get(key)
    return {"key": key, "value": value}


@router.put("/state/{key:path}")
async def set_state_value(key: str, body: StateSetRequest) -> dict[str, Any]:
    """Set a state value. ``warning``, when a ``ui.`` key changes nothing on a
    panel (``ui/overrides.override_write_note``)."""
    # Shared write policy — same verdict the WebSocket and the cloud AI tools get.
    reason = check_state_write(key, body.value)
    if reason:
        raise _api_error(422, reason)
    engine = _get_engine()
    engine.state.set(key, body.value, source="api")
    answer: dict[str, Any] = {"key": key, "value": body.value}
    # Stored either way; a ui. key that changes nothing on a panel says why.
    warning = override_write_note(key, engine.project)
    if warning:
        answer["warning"] = warning
    return answer
