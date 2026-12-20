"""Project files in this system's cloud backups.

``/api/cloud/backup-files``: whether OpenAVC Cloud's backups of this system
include its project files (scripts, images, audio, custom controls, themes and
the drivers and plugins the project uses) beside the project file. On unless
someone turns it off here (``cloud/whole_copy.files_included``). A change is
told to the cloud (``backup_files_changed``) so it takes a fresh backup at
once.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from openavc.api._engine import _get_engine
from openavc.api.errors import api_error as _api_error
from openavc.api.host_policy import ProgrammerRoute
from openavc.api.models import BackupFilesRequest
from openavc.cloud.whole_copy import SETTING, files_included
from openavc.system_config import get_system_config
from openavc.utils.logger import get_logger

router = APIRouter(route_class=ProgrammerRoute)
log = get_logger(__name__)

_CAPABILITY = "whole_project_backups"


def _cloud_takes_them(engine) -> bool:
    """Whether the cloud this system is paired with takes project files in
    its backups (it granted the capability in the latest session)."""
    agent = getattr(engine, "cloud_agent", None)
    return agent is not None and agent.has_capability(_CAPABILITY)


def _status(engine) -> dict[str, Any]:
    return {"included": files_included(), "cloud_takes_them": _cloud_takes_them(engine)}


async def _tell_the_cloud(engine, included: bool) -> None:
    """Tell OpenAVC Cloud the setting changed, so it backs this system up
    again now; only a cloud that granted the capability is told, and a
    failure is only logged: the next daily backup carries the change."""
    from openavc.cloud.protocol import BACKUP_FILES_CHANGED, UPSTREAM_PAYLOAD_BUILDERS

    if not _cloud_takes_them(engine):
        return
    try:
        payload = UPSTREAM_PAYLOAD_BUILDERS[BACKUP_FILES_CHANGED](included)
        await engine.cloud_agent.send_message(BACKUP_FILES_CHANGED, payload)
    except Exception:
        log.warning("OpenAVC Cloud could not be told that backup files changed", exc_info=True)


@router.get("/cloud/backup-files")
async def backup_files() -> dict[str, Any]:
    """Whether cloud backups include this system's project files, and whether
    the cloud it is paired with takes them."""
    return _status(_get_engine())


@router.put("/cloud/backup-files")
async def set_backup_files(data: BackupFilesRequest) -> dict[str, Any]:
    """Include this system's project files in its cloud backups, or leave
    them out, from the next backup on. Copies already stored keep what they
    hold until they age out."""
    engine = _get_engine()
    config = get_system_config()
    before = files_included()
    config.set(*SETTING, bool(data.included))
    try:
        config.save(raise_errors=True)
    except OSError as e:
        config.set(*SETTING, before)
        raise _api_error(500, "The setting could not be saved on this system. Check the server log.", e)
    if before != data.included:
        await _tell_the_cloud(engine, data.included)
    return _status(engine)
