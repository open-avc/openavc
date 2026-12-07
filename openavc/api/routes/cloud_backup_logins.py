"""Device logins in this system's cloud backups, and a restored backup's logins.

``/api/cloud/backup-logins``: whether OpenAVC Cloud's backups of this system
include its logins, sealed with a passphrase entered here
(``core/cloud_backup_logins``). The passphrase is never stored or sent to the
cloud. A change is told to the cloud (``backup_logins_changed``) so it takes
a fresh backup at once.

``/api/cloud/restored-logins``: a backup restored from the cloud brought its
logins sealed; entering the passphrase here opens them, files each one this
system does not have, and brings up what waited for them.

The passphrase routes are POSTs under ``/api/cloud/``, so each sits on the
strict rate tier: every guess costs a slow key derivation.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException

from openavc.api._engine import _get_engine
from openavc.api.errors import api_error as _api_error
from openavc.api.host_policy import ProgrammerRoute
from openavc.api.models import LoginsPassphraseRequest
from openavc.utils.logger import get_logger

router = APIRouter(route_class=ProgrammerRoute)
log = get_logger(__name__)

_NOT_SAVED = "The setting could not be saved on this system. Check the server log."


def _cloud_takes_them(engine) -> bool:
    """Whether the cloud this system is paired with takes sealed logins in
    its backups (it granted the capability in the latest session)."""
    agent = getattr(engine, "cloud_agent", None)
    return agent is not None and agent.has_capability("sealed_backup_logins")


def _status(engine) -> dict[str, Any]:
    """The setting, whether the cloud takes sealed logins, whether the project
    holds a login it would include, and a restored backup's logins waiting
    for their passphrase."""
    backup_logins = engine.backup_logins
    project = engine.project
    return {
        **backup_logins.status(),
        "cloud_takes_them": _cloud_takes_them(engine),
        "project_holds_logins": project is not None and backup_logins.holds_logins(project),
        "restored_sealed_at": backup_logins.restored_sealed_at(),
    }


async def _tell_the_cloud(engine, included: bool) -> None:
    """Tell OpenAVC Cloud the setting changed, so it backs this system up
    again now; only a cloud that granted the capability is told, and a
    failure is only logged: the next daily backup carries the change."""
    from openavc.cloud.protocol import BACKUP_LOGINS_CHANGED, UPSTREAM_PAYLOAD_BUILDERS

    if not _cloud_takes_them(engine):
        return
    try:
        payload = UPSTREAM_PAYLOAD_BUILDERS[BACKUP_LOGINS_CHANGED](included)
        await engine.cloud_agent.send_message(BACKUP_LOGINS_CHANGED, payload)
    except Exception:
        log.warning("OpenAVC Cloud could not be told that backup logins changed", exc_info=True)


@router.get("/cloud/backup-logins")
async def backup_logins() -> dict[str, Any]:
    """Whether cloud backups include this system's logins, since when, whether
    the project holds one, and when a restored backup's waiting logins were
    sealed (``restored_sealed_at``, null when none wait)."""
    return _status(_get_engine())


@router.post("/cloud/backup-logins")
async def include_backup_logins(data: LoginsPassphraseRequest) -> dict[str, Any]:
    """Include this system's logins in its cloud backups from now on, sealed
    with ``passphrase`` (at least 8 characters). A new passphrase replaces
    the one before for the copies taken from now on."""
    from openavc.core.device_logins import LoginFileUnreadable
    from openavc.core.login_bundle import PassphraseTooShort

    engine = _get_engine()
    try:
        await asyncio.to_thread(engine.backup_logins.turn_on, data.passphrase)
    except PassphraseTooShort as e:
        raise HTTPException(status_code=422, detail=str(e))
    except (LoginFileUnreadable, OSError) as e:
        raise _api_error(500, _NOT_SAVED, e)
    await _tell_the_cloud(engine, True)
    return _status(engine)


@router.delete("/cloud/backup-logins")
async def leave_out_backup_logins() -> dict[str, Any]:
    """Stop including logins in cloud backups. Copies already stored keep the
    sealed logins they were taken with until they age out."""
    engine = _get_engine()
    try:
        engine.backup_logins.turn_off()
    except OSError as e:
        raise _api_error(500, _NOT_SAVED, e)
    await _tell_the_cloud(engine, False)
    return _status(engine)


@router.post("/cloud/restored-logins")
async def open_restored_logins(data: LoginsPassphraseRequest) -> dict[str, Any]:
    """Open a restored backup's sealed logins with their passphrase, file each
    one this system does not have, bring up what waited for them, and include
    logins in cloud backups from now on with the same passphrase. Answers
    what still waits for a login, as a restore does."""
    from openavc.core.device_logins import LoginFileUnreadable
    from openavc.core.login_bundle import BundleUnreadable, WrongPassphrase

    engine = _get_engine()
    try:
        waiting = await engine.open_restored_logins(data.passphrase)
    except WrongPassphrase as e:
        raise HTTPException(status_code=422, detail=str(e))
    except BundleUnreadable:
        raise HTTPException(status_code=404, detail="No logins from a restored backup are waiting.")
    except (LoginFileUnreadable, OSError) as e:
        raise _api_error(500, "The logins could not be saved on this system. Check the server log.", e)
    await _tell_the_cloud(engine, True)
    return {"status": "restored", **waiting}


@router.delete("/cloud/restored-logins")
async def skip_restored_logins() -> dict[str, Any]:
    """Leave a restored backup's logins out: they are forgotten, and what
    waited for them still asks for its login."""
    _get_engine().backup_logins.drop_restored()
    return {"status": "skipped"}
