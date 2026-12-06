"""Update system REST endpoints: check, apply, rollback, status, history.

Thin HTTP surface over ``openavc/updater/manager.py`` — the state machine,
backup, download, apply and rollback logic all live there. Every route asks
the engine's one update manager (core/runtime_services.py builds it, and
tries again while its build fails); none builds one of its own, so the
cloud agent and this page always share it. While there is none, each answers
503 with ``UPDATES_DID_NOT_START``.
"""

import asyncio
from typing import Any

from openavc.api.host_policy import ProgrammerRoute
from fastapi import APIRouter, HTTPException

from openavc.api._engine import _get_engine
from openavc.core.runtime_services import UPDATES_DID_NOT_START

router = APIRouter(route_class=ProgrammerRoute)


def _get_update_manager():
    """The engine's update manager; 503 while it has none."""
    manager = _get_engine().update_manager
    if manager is None:
        raise HTTPException(status_code=503, detail=UPDATES_DID_NOT_START)
    return manager


@router.get("/system/updates/check")
async def check_for_updates() -> dict[str, Any]:
    """Check GitHub for available updates."""
    mgr = _get_update_manager()
    return await mgr.check_for_updates()


@router.post("/system/updates/apply")
async def apply_update() -> dict[str, Any]:
    """Download and apply an available update."""
    mgr = _get_update_manager()
    return await mgr.apply_update()


@router.post("/system/updates/rollback")
async def rollback_update() -> dict[str, Any]:
    """Rollback to the previous version."""
    mgr = _get_update_manager()
    return await mgr.rollback()


@router.get("/system/updates/status")
async def get_update_status() -> dict[str, Any]:
    """Get current update status and progress. Read off the event loop:
    whether a rollback is offered runs the kept copy's interpreter
    (updater/rollback_target.py ``helper_accepts``)."""
    mgr = _get_update_manager()
    return await asyncio.to_thread(mgr.get_status)


@router.get("/system/updates/history")
async def get_update_history() -> dict[str, Any]:
    """List past updates with timestamps."""
    mgr = _get_update_manager()
    return {"history": mgr.get_history()}
